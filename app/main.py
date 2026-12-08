"""
TripSplit FastAPI Backend — Collaborative Group Trip Planner & Smart Expense Settlement.

Features:
- Multi-user trip management with Admin / Member roles & shareable join links/codes
- Multi-stop route planner with mid-route insertion, reordering & per-leg travel modes
- Deterministic minor-unit expense splitting (Equal & Exact), late-joiner & early-leaver rules,
  Admin override support, and upfront fixed costs
- Live running balances + End-of-trip analytics & minimized debt settlement
- Real-time Server-Sent Events (SSE) broadcast + Optimistic Concurrency Control (OCC)
- CSV export, smart stop suggestions, and pre-filled Rajasthan Trip demo
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import secrets
import string
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.database import db_readonly, db_transaction, init_db
from app.finance import (
    CURRENCY_SYMBOLS,
    compute_balances,
    from_minor_units,
    is_member_eligible_for_date,
    simplify_debts,
    split_equal_minor,
    to_minor_units,
    validate_exact_minor,
)
from app.models import (
    CreateExpenseRequest,
    CreateStopRequest,
    CreateTripRequest,
    JoinTripRequest,
    MarkSettlementPaidRequest,
    ReorderStopsRequest,
    UpdateExpenseRequest,
    UpdateMemberRequest,
    UpdateStopRequest,
    UpdateTripRequest,
)
from app.seed import DEMO_JOIN_CODE, ensure_demo_trip
from app.suggestions import estimate_leg_duration, get_stop_suggestions, lookup_city_coords


AVATAR_COLORS = [
    "#4f46e5", "#ec4899", "#0ea5e9", "#10b981",
    "#f59e0b", "#8b5cf6", "#ef4444", "#14b8a6",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def generate_join_code(length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


# ---------------------------------------------------------------------------
# Real-time SSE Broadcaster (per-trip event queues)
# ---------------------------------------------------------------------------
class TripEventBroker:
    def __init__(self) -> None:
        self._subscribers: Dict[int, Set[asyncio.Queue]] = defaultdict(set)

    def subscribe(self, trip_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=50)
        self._subscribers[trip_id].add(q)
        return q

    def unsubscribe(self, trip_id: int, q: asyncio.Queue) -> None:
        self._subscribers[trip_id].discard(q)
        if not self._subscribers[trip_id]:
            self._subscribers.pop(trip_id, None)

    def publish(self, trip_id: int, event_type: str, payload: Dict[str, Any]) -> None:
        queues = list(self._subscribers.get(trip_id, ()))
        if not queues:
            return
        message = json.dumps({"type": event_type, **payload})
        for q in queues:
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                pass


broker = TripEventBroker()


# ---------------------------------------------------------------------------
# FastAPI App Setup
# ---------------------------------------------------------------------------
app = FastAPI(
    title="TripSplit API",
    description="Collaborative Group Trip Planner with Multi-Stop Routes & Smart Expense Settlement",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.on_event("startup")
def startup_event() -> None:
    init_db()
    ensure_demo_trip()


# ---------------------------------------------------------------------------
# Helper Functions for Full Trip State & Analytics
# ---------------------------------------------------------------------------
def _log_activity(conn, trip_id: int, actor_name: str, action: str) -> None:
    conn.execute(
        "INSERT INTO activity_logs (trip_id, actor_name, action, created_at) VALUES (?, ?, ?, ?)",
        (trip_id, actor_name, action, utc_now_iso()),
    )


def _bump_trip_version(conn, trip_id: int) -> int:
    conn.execute("UPDATE trips SET version = version + 1 WHERE id = ?", (trip_id,))
    row = conn.execute("SELECT version FROM trips WHERE id = ?", (trip_id,)).fetchone()
    return int(row["version"])


def _get_actor(conn, trip_id: int, actor_member_id: Optional[int]) -> Optional[Dict]:
    if actor_member_id is None:
        return None
    row = conn.execute(
        "SELECT * FROM members WHERE id = ? AND trip_id = ?",
        (actor_member_id, trip_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=403, detail="Actor is not a member of this trip.")
    return dict(row)


def _require_admin(conn, trip_id: int, actor_member_id: int) -> Dict:
    actor = _get_actor(conn, trip_id, actor_member_id)
    if not actor or actor["role"] != "admin":
        raise HTTPException(status_code=403, detail="Only a Trip Admin can perform this action.")
    return actor


def build_trip_payload(trip_id: int, db_path: Path | None = None) -> Dict[str, Any]:
    """Build the complete synchronized state of a trip including balances, analytics & settlement."""
    with db_readonly(db_path) as conn:
        trip_row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip_row:
            raise HTTPException(status_code=404, detail="Trip not found.")
        trip = dict(trip_row)
        trip["currency_symbol"] = CURRENCY_SYMBOLS.get(trip["base_currency"], trip["base_currency"] + " ")

        members = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM members WHERE trip_id = ? ORDER BY id ASC", (trip_id,)
            ).fetchall()
        ]
        members_by_id = {m["id"]: m for m in members}

        stops = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM stops WHERE trip_id = ? ORDER BY position ASC, id ASC", (trip_id,)
            ).fetchall()
        ]
        # Enrich each stop leg with estimated distance & travel time
        for idx, stop in enumerate(stops):
            stop["leg_estimate"] = None
            if idx > 0 and stop.get("travel_mode_from_prev"):
                stop["leg_estimate"] = estimate_leg_duration(
                    stops[idx - 1], stop, stop["travel_mode_from_prev"]
                )

        expense_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM expenses WHERE trip_id = ? ORDER BY expense_date DESC, id DESC",
                (trip_id,),
            ).fetchall()
        ]

        split_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT es.*, m.name AS member_name
                FROM expense_splits es
                JOIN members m ON m.id = es.member_id
                JOIN expenses e ON e.id = es.expense_id
                WHERE e.trip_id = ?
                ORDER BY es.member_id ASC
                """,
                (trip_id,),
            ).fetchall()
        ]

        splits_by_expense: Dict[int, List[Dict]] = defaultdict(list)
        for sp in split_rows:
            splits_by_expense[sp["expense_id"]].append(
                {
                    "member_id": sp["member_id"],
                    "member_name": sp["member_name"],
                    "share_minor": sp["share_minor"],
                    "share": from_minor_units(sp["share_minor"]),
                    "admin_override": bool(sp["admin_override"]),
                }
            )

        expenses = []
        for e in expense_rows:
            payer = members_by_id.get(e["paid_by"])
            expenses.append(
                {
                    "id": e["id"],
                    "trip_id": e["trip_id"],
                    "title": e["title"],
                    "amount_minor": e["amount_minor"],
                    "amount": from_minor_units(e["amount_minor"]),
                    "category": e["category"],
                    "expense_date": e["expense_date"],
                    "paid_by": e["paid_by"],
                    "paid_by_name": payer["name"] if payer else "Unknown",
                    "split_type": e["split_type"],
                    "is_fixed_cost": bool(e["is_fixed_cost"]),
                    "notes": e["notes"] or "",
                    "version": e["version"],
                    "created_at": e["created_at"],
                    "splits": splits_by_expense.get(e["id"], []),
                }
            )

        # Deterministic Balances & Minimized Settlement
        balance_map = compute_balances(members, expense_rows, split_rows)
        balances_list = []
        for m in members:
            b = balance_map[m["id"]]
            balances_list.append(
                {
                    "member_id": m["id"],
                    "name": m["name"],
                    "role": m["role"],
                    "is_active": bool(m["is_active"]),
                    "joined_at": m["joined_at"],
                    "left_at": m["left_at"],
                    "avatar_color": m["avatar_color"],
                    "paid_minor": b.paid_minor,
                    "paid": from_minor_units(b.paid_minor),
                    "consumed_minor": b.consumed_minor,
                    "consumed": from_minor_units(b.consumed_minor),
                    "net_minor": b.net_minor,
                    "net": from_minor_units(b.net_minor),
                }
            )

        transfers = simplify_debts(balance_map)

        recorded_payments = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM settlement_payments WHERE trip_id = ? ORDER BY id DESC",
                (trip_id,),
            ).fetchall()
        ]
        paid_keys = {
            (p["from_member_id"], p["to_member_id"], p["amount_minor"])
            for p in recorded_payments
        }

        settlement_plan = [
            {
                "from_member_id": t.from_member_id,
                "from_name": t.from_name,
                "to_member_id": t.to_member_id,
                "to_name": t.to_name,
                "amount_minor": t.amount_minor,
                "amount": from_minor_units(t.amount_minor),
                "is_paid": (t.from_member_id, t.to_member_id, t.amount_minor) in paid_keys,
            }
            for t in transfers
        ]

        # Analytics: Total, Per-person, Category breakdown, Day-wise trend
        total_minor = sum(e["amount_minor"] for e in expense_rows)
        member_count = max(len(members), 1)
        avg_per_person_minor = total_minor // member_count

        category_totals: Dict[str, int] = defaultdict(int)
        day_totals: Dict[str, int] = defaultdict(int)
        fixed_total_minor = 0

        for e in expense_rows:
            category_totals[e["category"]] += e["amount_minor"]
            day_totals[e["expense_date"]] += e["amount_minor"]
            if e["is_fixed_cost"]:
                fixed_total_minor += e["amount_minor"]

        category_breakdown = [
            {
                "category": cat,
                "amount_minor": amt,
                "amount": from_minor_units(amt),
                "percentage": round((amt / total_minor) * 100, 1) if total_minor else 0.0,
            }
            for cat, amt in sorted(category_totals.items(), key=lambda kv: -kv[1])
        ]

        day_trend = [
            {
                "date": d,
                "amount_minor": amt,
                "amount": from_minor_units(amt),
            }
            for d, amt in sorted(day_totals.items())
        ]

        activity = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM activity_logs WHERE trip_id = ? ORDER BY id DESC LIMIT 30",
                (trip_id,),
            ).fetchall()
        ]

        return {
            "trip": trip,
            "members": members,
            "stops": stops,
            "expenses": expenses,
            "balances": balances_list,
            "settlement": settlement_plan,
            "analytics": {
                "total_minor": total_minor,
                "total": from_minor_units(total_minor),
                "fixed_total": from_minor_units(fixed_total_minor),
                "variable_total": from_minor_units(total_minor - fixed_total_minor),
                "avg_per_person": from_minor_units(avg_per_person_minor),
                "expense_count": len(expense_rows),
                "category_breakdown": category_breakdown,
                "day_trend": day_trend,
            },
            "activity": activity,
        }


# ---------------------------------------------------------------------------
# API Routes — Health & Trips
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health_check() -> Dict[str, str]:
    return {"status": "ok", "service": "TripSplit"}


@app.get("/api/trips")
def list_trips() -> List[Dict[str, Any]]:
    with db_readonly() as conn:
        rows = conn.execute(
            """
            SELECT t.*,
                   (SELECT COUNT(*) FROM members m WHERE m.trip_id = t.id) AS member_count,
                   (SELECT COUNT(*) FROM stops s WHERE s.trip_id = t.id) AS stop_count,
                   (SELECT COALESCE(SUM(e.amount_minor), 0) FROM expenses e WHERE e.trip_id = t.id) AS total_minor
            FROM trips t
            ORDER BY t.is_demo DESC, t.id DESC
            """
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["currency_symbol"] = CURRENCY_SYMBOLS.get(d["base_currency"], d["base_currency"] + " ")
            d["total_spend"] = from_minor_units(d["total_minor"])
            result.append(d)
        return result


@app.post("/api/trips", status_code=201)
def create_trip(req: CreateTripRequest) -> Dict[str, Any]:
    if req.end_date < req.start_date:
        raise HTTPException(status_code=400, detail="End date cannot be earlier than start date.")

    now = utc_now_iso()
    with db_transaction() as conn:
        # Generate unique join code
        join_code = generate_join_code()
        while conn.execute("SELECT 1 FROM trips WHERE join_code = ?", (join_code,)).fetchone():
            join_code = generate_join_code()

        cur = conn.execute(
            """
            INSERT INTO trips (name, origin, destination, start_date, end_date, base_currency, join_code, status, version, is_demo, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', 1, 0, ?)
            """,
            (
                req.name.strip(),
                req.origin.strip(),
                req.destination.strip(),
                req.start_date,
                req.end_date,
                req.base_currency.upper(),
                join_code,
                now,
            ),
        )
        trip_id = int(cur.lastrowid)

        # Creator becomes Trip Admin joined on trip start_date
        mcur = conn.execute(
            """
            INSERT INTO members (trip_id, name, role, joined_at, left_at, is_active, avatar_color, created_at)
            VALUES (?, ?, 'admin', ?, NULL, 1, ?, ?)
            """,
            (trip_id, req.creator_name.strip(), f"{req.start_date}T00:00:00", AVATAR_COLORS[0], now),
        )
        creator_id = int(mcur.lastrowid)

        # Create initial Origin (pos 0) and Destination (pos 1) stops
        origin_coords = lookup_city_coords(req.origin) or (None, None)
        dest_coords = lookup_city_coords(req.destination) or (None, None)

        conn.execute(
            """
            INSERT INTO stops (trip_id, name, position, travel_mode_from_prev, arrival_at, departure_at, notes, lat, lng, version, created_at)
            VALUES (?, ?, 0, NULL, ?, NULL, 'Trip Origin', ?, ?, 1, ?)
            """,
            (trip_id, req.origin.strip(), f"{req.start_date}T08:00", origin_coords[0], origin_coords[1], now),
        )
        conn.execute(
            """
            INSERT INTO stops (trip_id, name, position, travel_mode_from_prev, arrival_at, departure_at, notes, lat, lng, version, created_at)
            VALUES (?, ?, 1, ?, ?, NULL, 'Trip Destination', ?, ?, 1, ?)
            """,
            (trip_id, req.destination.strip(), req.initial_travel_mode, f"{req.end_date}T12:00", dest_coords[0], dest_coords[1], now),
        )

        _log_activity(conn, trip_id, req.creator_name.strip(), f"Created trip '{req.name.strip()}' ({req.origin.strip()} → {req.destination.strip()})")

    payload = build_trip_payload(trip_id)
    payload["current_member_id"] = creator_id
    return payload


@app.post("/api/demo/reset")
def reset_demo_trip() -> Dict[str, Any]:
    trip_id = ensure_demo_trip(force_reset=True)
    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "demo_reset"})
    return build_trip_payload(trip_id)


@app.get("/api/trips/by-code/{join_code}")
def get_trip_by_code(join_code: str) -> Dict[str, Any]:
    with db_readonly() as conn:
        row = conn.execute(
            "SELECT id FROM trips WHERE UPPER(join_code) = UPPER(?)",
            (join_code.strip(),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Invalid join code. Please check and try again.")
        trip_id = int(row["id"])
    return build_trip_payload(trip_id)


@app.get("/api/trips/{trip_id}")
def get_trip(trip_id: int) -> Dict[str, Any]:
    return build_trip_payload(trip_id)


@app.patch("/api/trips/{trip_id}")
def update_trip(trip_id: int, req: UpdateTripRequest) -> Dict[str, Any]:
    with db_transaction() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found.")

        actor = _require_admin(conn, trip_id, req.actor_member_id)

        if req.expected_version is not None and trip["version"] != req.expected_version:
            raise HTTPException(
                status_code=409,
                detail="Trip was updated by another member. Refreshing latest data.",
            )

        new_name = req.name.strip() if req.name else trip["name"]
        new_start = req.start_date or trip["start_date"]
        new_end = req.end_date or trip["end_date"]
        if new_end < new_start:
            raise HTTPException(status_code=400, detail="End date cannot be earlier than start date.")
        new_currency = req.base_currency.upper() if req.base_currency else trip["base_currency"]
        new_status = req.status or trip["status"]

        conn.execute(
            """
            UPDATE trips
            SET name = ?, start_date = ?, end_date = ?, base_currency = ?, status = ?, version = version + 1
            WHERE id = ?
            """,
            (new_name, new_start, new_end, new_currency, new_status, trip_id),
        )

        if req.status and req.status != trip["status"]:
            action = "Closed the trip and generated final settlement" if new_status == "closed" else "Reopened the trip for editing"
            _log_activity(conn, trip_id, actor["name"], action)
        else:
            _log_activity(conn, trip_id, actor["name"], "Updated trip settings")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "trip_settings"})
    return build_trip_payload(trip_id)


# ---------------------------------------------------------------------------
# API Routes — Real-time Server-Sent Events (SSE)
# ---------------------------------------------------------------------------
@app.get("/api/trips/{trip_id}/events")
async def trip_events_stream(trip_id: int):
    """Real-time SSE endpoint so all connected members see live updates immediately."""
    q = broker.subscribe(trip_id)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'type': 'connected', 'trip_id': trip_id})}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=20.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            broker.unsubscribe(trip_id, q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# API Routes — Members (Join Mid-Trip, Leave Early, Roles)
# ---------------------------------------------------------------------------
@app.post("/api/trips/join/{join_code}", status_code=201)
def join_trip(join_code: str, req: JoinTripRequest) -> Dict[str, Any]:
    now = utc_now_iso()
    joined_at = req.joined_at or now
    clean_name = req.name.strip()

    with db_transaction() as conn:
        trip = conn.execute(
            "SELECT * FROM trips WHERE UPPER(join_code) = UPPER(?)",
            (join_code.strip(),),
        ).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found for that join code.")
        trip_id = int(trip["id"])

        # If a member with the same name already exists, let them re-enter as that member
        existing = conn.execute(
            "SELECT * FROM members WHERE trip_id = ? AND LOWER(name) = LOWER(?)",
            (trip_id, clean_name),
        ).fetchone()
        if existing:
            member_id = int(existing["id"])
        else:
            count = conn.execute("SELECT COUNT(*) AS c FROM members WHERE trip_id = ?", (trip_id,)).fetchone()["c"]
            color = AVATAR_COLORS[count % len(AVATAR_COLORS)]
            mcur = conn.execute(
                """
                INSERT INTO members (trip_id, name, role, joined_at, left_at, is_active, avatar_color, created_at)
                VALUES (?, ?, ?, ?, NULL, 1, ?, ?)
                """,
                (trip_id, clean_name, req.role, joined_at, color, now),
            )
            member_id = int(mcur.lastrowid)
            _bump_trip_version(conn, trip_id)
            _log_activity(conn, trip_id, clean_name, f"Joined the trip (effective {joined_at[:10]})")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "member_joined"})
    payload = build_trip_payload(trip_id)
    payload["current_member_id"] = member_id
    return payload


@app.patch("/api/trips/{trip_id}/members/{member_id}")
def update_member(trip_id: int, member_id: int, req: UpdateMemberRequest) -> Dict[str, Any]:
    with db_transaction() as conn:
        actor = _require_admin(conn, trip_id, req.actor_member_id)
        member = conn.execute(
            "SELECT * FROM members WHERE id = ? AND trip_id = ?",
            (member_id, trip_id),
        ).fetchone()
        if not member:
            raise HTTPException(status_code=404, detail="Member not found in this trip.")

        new_role = req.role or member["role"]
        # Prevent demoting the last admin
        if member["role"] == "admin" and new_role != "admin":
            admin_count = conn.execute(
                "SELECT COUNT(*) AS c FROM members WHERE trip_id = ? AND role = 'admin'",
                (trip_id,),
            ).fetchone()["c"]
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Trip must have at least one Admin.")

        new_joined = req.joined_at if req.joined_at is not None else member["joined_at"]

        if req.is_active is False:
            new_active = 0
            new_left = req.left_at or utc_now_iso()
            action = f"Marked {member['name']} as left/inactive (from {new_left[:10]})"
        elif req.is_active is True:
            new_active = 1
            new_left = None
            action = f"Reactivated {member['name']} as an active member"
        else:
            new_active = member["is_active"]
            new_left = req.left_at if req.left_at is not None else member["left_at"]
            action = f"Updated {member['name']} (role: {new_role})"

        conn.execute(
            """
            UPDATE members
            SET role = ?, is_active = ?, joined_at = ?, left_at = ?
            WHERE id = ? AND trip_id = ?
            """,
            (new_role, new_active, new_joined, new_left, member_id, trip_id),
        )
        _bump_trip_version(conn, trip_id)
        _log_activity(conn, trip_id, actor["name"], action)

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "member_updated"})
    return build_trip_payload(trip_id)


# ---------------------------------------------------------------------------
# API Routes — Multi-Stop Route Planner
# ---------------------------------------------------------------------------
@app.post("/api/trips/{trip_id}/stops", status_code=201)
def add_stop(trip_id: int, req: CreateStopRequest) -> Dict[str, Any]:
    now = utc_now_iso()
    with db_transaction() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found.")
        actor = _get_actor(conn, trip_id, req.actor_member_id)

        existing_stops = conn.execute(
            "SELECT id, position FROM stops WHERE trip_id = ? ORDER BY position ASC, id ASC",
            (trip_id,),
        ).fetchall()
        total = len(existing_stops)

        if req.insert_at_position is None:
            pos = total
        else:
            pos = max(0, min(req.insert_at_position, total))

        # Shift stops at or after `pos` atomically so route order stays contiguous
        if pos < total:
            conn.execute(
                "UPDATE stops SET position = position + 1 WHERE trip_id = ? AND position >= ?",
                (trip_id, pos),
            )

        lat, lng = req.lat, req.lng
        if lat is None or lng is None:
            coords = lookup_city_coords(req.name)
            if coords:
                lat, lng = coords

        mode_from_prev = None if pos == 0 else (req.travel_mode_from_prev or "car")

        conn.execute(
            """
            INSERT INTO stops (trip_id, name, position, travel_mode_from_prev, arrival_at, departure_at, duration_hours, notes, lat, lng, version, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                trip_id,
                req.name.strip(),
                pos,
                mode_from_prev,
                req.arrival_at,
                req.departure_at,
                req.duration_hours,
                req.notes.strip(),
                lat,
                lng,
                now,
            ),
        )

        # If inserted at position 0, ensure old position 0 (now 1) gets a travel mode
        if pos == 0 and total > 0:
            conn.execute(
                "UPDATE stops SET travel_mode_from_prev = COALESCE(travel_mode_from_prev, ?) WHERE trip_id = ? AND position = 1",
                (req.travel_mode_to_next or "car", trip_id),
            )
        elif req.travel_mode_to_next and pos + 1 <= total:
            conn.execute(
                "UPDATE stops SET travel_mode_from_prev = ? WHERE trip_id = ? AND position = ?",
                (req.travel_mode_to_next, trip_id, pos + 1),
            )

        # Sync trip origin/destination names with first/last stops
        ordered = conn.execute(
            "SELECT name FROM stops WHERE trip_id = ? ORDER BY position ASC", (trip_id,)
        ).fetchall()
        if ordered:
            conn.execute(
                "UPDATE trips SET origin = ?, destination = ?, version = version + 1 WHERE id = ?",
                (ordered[0]["name"], ordered[-1]["name"], trip_id),
            )

        actor_name = actor["name"] if actor else "Member"
        _log_activity(conn, trip_id, actor_name, f"Added stop '{req.name.strip()}' at position #{pos + 1}")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "stop_added"})
    return build_trip_payload(trip_id)


@app.patch("/api/trips/{trip_id}/stops/{stop_id}")
def update_stop(trip_id: int, stop_id: int, req: UpdateStopRequest) -> Dict[str, Any]:
    with db_transaction() as conn:
        stop = conn.execute(
            "SELECT * FROM stops WHERE id = ? AND trip_id = ?",
            (stop_id, trip_id),
        ).fetchone()
        if not stop:
            raise HTTPException(status_code=404, detail="Stop not found.")

        actor = _get_actor(conn, trip_id, req.actor_member_id)

        if req.expected_version is not None and stop["version"] != req.expected_version:
            raise HTTPException(
                status_code=409,
                detail="This stop was edited by another member. Syncing latest changes.",
            )

        new_name = req.name.strip() if req.name is not None else stop["name"]
        new_mode = (
            None
            if stop["position"] == 0
            else (req.travel_mode_from_prev if req.travel_mode_from_prev is not None else stop["travel_mode_from_prev"])
        )
        new_arr = req.arrival_at if req.arrival_at is not None else stop["arrival_at"]
        new_dep = req.departure_at if req.departure_at is not None else stop["departure_at"]
        new_dur = req.duration_hours if req.duration_hours is not None else stop["duration_hours"]
        new_notes = req.notes.strip() if req.notes is not None else stop["notes"]

        lat = req.lat if req.lat is not None else stop["lat"]
        lng = req.lng if req.lng is not None else stop["lng"]
        if req.name is not None and req.name.strip().lower() != stop["name"].lower() and req.lat is None:
            coords = lookup_city_coords(new_name)
            if coords:
                lat, lng = coords

        conn.execute(
            """
            UPDATE stops
            SET name = ?, travel_mode_from_prev = ?, arrival_at = ?, departure_at = ?,
                duration_hours = ?, notes = ?, lat = ?, lng = ?, version = version + 1
            WHERE id = ? AND trip_id = ?
            """,
            (new_name, new_mode, new_arr, new_dep, new_dur, new_notes, lat, lng, stop_id, trip_id),
        )

        ordered = conn.execute(
            "SELECT name FROM stops WHERE trip_id = ? ORDER BY position ASC", (trip_id,)
        ).fetchall()
        if ordered:
            conn.execute(
                "UPDATE trips SET origin = ?, destination = ?, version = version + 1 WHERE id = ?",
                (ordered[0]["name"], ordered[-1]["name"], trip_id),
            )

        actor_name = actor["name"] if actor else "Member"
        if req.travel_mode_from_prev and req.travel_mode_from_prev != stop["travel_mode_from_prev"]:
            _log_activity(conn, trip_id, actor_name, f"Changed travel mode to {new_name} → {req.travel_mode_from_prev}")
        else:
            _log_activity(conn, trip_id, actor_name, f"Updated stop '{new_name}'")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "stop_updated"})
    return build_trip_payload(trip_id)


@app.delete("/api/trips/{trip_id}/stops/{stop_id}")
def delete_stop(trip_id: int, stop_id: int, actor_member_id: Optional[int] = Query(None)) -> Dict[str, Any]:
    with db_transaction() as conn:
        stops = conn.execute(
            "SELECT * FROM stops WHERE trip_id = ? ORDER BY position ASC", (trip_id,)
        ).fetchall()
        if len(stops) <= 2:
            raise HTTPException(status_code=400, detail="A trip route must have at least an origin and a destination.")

        target = next((s for s in stops if s["id"] == stop_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Stop not found.")

        actor = _get_actor(conn, trip_id, actor_member_id)

        conn.execute("DELETE FROM stops WHERE id = ? AND trip_id = ?", (stop_id, trip_id))

        # Re-normalize remaining stop positions contiguously
        remaining = conn.execute(
            "SELECT id, travel_mode_from_prev FROM stops WHERE trip_id = ? ORDER BY position ASC, id ASC",
            (trip_id,),
        ).fetchall()
        for idx, s in enumerate(remaining):
            mode = None if idx == 0 else (s["travel_mode_from_prev"] or "car")
            conn.execute(
                "UPDATE stops SET position = ?, travel_mode_from_prev = ? WHERE id = ?",
                (idx, mode, s["id"]),
            )

        ordered = conn.execute(
            "SELECT name FROM stops WHERE trip_id = ? ORDER BY position ASC", (trip_id,)
        ).fetchall()
        conn.execute(
            "UPDATE trips SET origin = ?, destination = ?, version = version + 1 WHERE id = ?",
            (ordered[0]["name"], ordered[-1]["name"], trip_id),
        )

        actor_name = actor["name"] if actor else "Member"
        _log_activity(conn, trip_id, actor_name, f"Removed stop '{target['name']}' from route")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "stop_deleted"})
    return build_trip_payload(trip_id)


@app.post("/api/trips/{trip_id}/stops/reorder")
def reorder_stops(trip_id: int, req: ReorderStopsRequest) -> Dict[str, Any]:
    with db_transaction() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found.")
        if req.expected_trip_version is not None and trip["version"] != req.expected_trip_version:
            raise HTTPException(status_code=409, detail="Route was updated by someone else. Syncing latest order.")

        actor = _get_actor(conn, trip_id, req.actor_member_id)
        existing = conn.execute("SELECT id, travel_mode_from_prev FROM stops WHERE trip_id = ?", (trip_id,)).fetchall()
        existing_map = {r["id"]: r["travel_mode_from_prev"] for r in existing}

        if set(req.stop_ids) != set(existing_map.keys()) or len(req.stop_ids) != len(existing_map):
            raise HTTPException(status_code=400, detail="stop_ids must contain every stop in the trip exactly once.")

        for idx, sid in enumerate(req.stop_ids):
            mode = None if idx == 0 else (existing_map[sid] or "car")
            conn.execute(
                "UPDATE stops SET position = ?, travel_mode_from_prev = ?, version = version + 1 WHERE id = ?",
                (idx, mode, sid),
            )

        ordered = conn.execute(
            "SELECT name FROM stops WHERE trip_id = ? ORDER BY position ASC", (trip_id,)
        ).fetchall()
        conn.execute(
            "UPDATE trips SET origin = ?, destination = ?, version = version + 1 WHERE id = ?",
            (ordered[0]["name"], ordered[-1]["name"], trip_id),
        )

        actor_name = actor["name"] if actor else "Member"
        _log_activity(conn, trip_id, actor_name, "Reordered trip route stops")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "stops_reordered"})
    return build_trip_payload(trip_id)


@app.get("/api/stops/suggestions")
def stop_suggestions(name: str = Query(..., min_length=1)) -> Dict[str, Any]:
    return get_stop_suggestions(name)


# ---------------------------------------------------------------------------
# API Routes — Expense Tracking (Late Joiner, Early Leaver, Exact Rounding)
# ---------------------------------------------------------------------------
def _resolve_and_validate_splits(
    conn,
    trip_id: int,
    actor: Dict,
    amount_minor: int,
    expense_date: str,
    split_type: str,
    participant_ids: List[int],
    exact_amounts: Optional[Dict[str, float]],
    allow_admin_override: bool,
) -> Dict[int, tuple[int, int]]:
    """
    Validate participants against late-joiner/early-leaver rules and compute
    exact integer minor-unit splits.

    Returns: {member_id: (share_minor, admin_override_flag)}
    """
    members = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT * FROM members WHERE trip_id = ?", (trip_id,)).fetchall()
    }

    if split_type == "exact":
        if not exact_amounts:
            raise HTTPException(status_code=400, detail="Exact split requires per-person amounts.")
        raw_minor: Dict[int, int] = {}
        for k, v in exact_amounts.items():
            mid = int(k)
            if mid not in members:
                raise HTTPException(status_code=400, detail=f"Member ID {mid} does not belong to this trip.")
            m_val = to_minor_units(v)
            if m_val > 0:
                raw_minor[mid] = m_val
        try:
            validated_minor = validate_exact_minor(amount_minor, raw_minor)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        selected_ids = list(validated_minor.keys())
    else:
        # Equal split: if no participants specified, auto-select all eligible members for expense_date
        if not participant_ids:
            selected_ids = [
                mid
                for mid, m in members.items()
                if is_member_eligible_for_date(expense_date, m["joined_at"], m["left_at"])
            ]
        else:
            selected_ids = list(dict.fromkeys(participant_ids))
            for mid in selected_ids:
                if mid not in members:
                    raise HTTPException(status_code=400, detail=f"Member ID {mid} does not belong to this trip.")
        try:
            validated_minor = split_equal_minor(amount_minor, selected_ids)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Enforce Late-Joiner & Early-Leaver Rules
    result: Dict[int, tuple[int, int]] = {}
    ineligible_names: List[str] = []

    for mid in selected_ids:
        m = members[mid]
        eligible = is_member_eligible_for_date(expense_date, m["joined_at"], m["left_at"])
        if not eligible:
            if allow_admin_override and actor["role"] == "admin":
                result[mid] = (validated_minor[mid], 1)
            else:
                ineligible_names.append(m["name"])
        else:
            result[mid] = (validated_minor[mid], 0)

    if ineligible_names:
        names_str = ", ".join(ineligible_names)
        raise HTTPException(
            status_code=400,
            detail=(
                f"{names_str} was not active on {expense_date} (joined later or left earlier). "
                "Only a Trip Admin can explicitly override and include them."
            ),
        )

    return result


@app.post("/api/trips/{trip_id}/expenses", status_code=201)
def create_expense(trip_id: int, req: CreateExpenseRequest) -> Dict[str, Any]:
    now = utc_now_iso()
    amount_minor = to_minor_units(req.amount)

    with db_transaction() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found.")
        if trip["status"] == "closed":
            raise HTTPException(status_code=400, detail="Trip is closed. Reopen the trip to add new expenses.")

        actor = _get_actor(conn, trip_id, req.actor_member_id)
        payer = conn.execute(
            "SELECT * FROM members WHERE id = ? AND trip_id = ?",
            (req.paid_by, trip_id),
        ).fetchone()
        if not payer:
            raise HTTPException(status_code=400, detail="Selected payer is not a member of this trip.")

        splits_map = _resolve_and_validate_splits(
            conn=conn,
            trip_id=trip_id,
            actor=actor,
            amount_minor=amount_minor,
            expense_date=req.expense_date,
            split_type=req.split_type,
            participant_ids=req.participant_ids,
            exact_amounts=req.exact_amounts,
            allow_admin_override=req.allow_admin_override,
        )

        ecur = conn.execute(
            """
            INSERT INTO expenses (trip_id, title, amount_minor, category, expense_date, paid_by, split_type, is_fixed_cost, notes, version, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                trip_id,
                req.title.strip(),
                amount_minor,
                req.category,
                req.expense_date,
                req.paid_by,
                req.split_type,
                1 if req.is_fixed_cost else 0,
                req.notes.strip(),
                actor["id"],
                now,
            ),
        )
        expense_id = int(ecur.lastrowid)

        for mid, (share_minor, override_flag) in splits_map.items():
            conn.execute(
                """
                INSERT INTO expense_splits (expense_id, member_id, share_minor, admin_override)
                VALUES (?, ?, ?, ?)
                """,
                (expense_id, mid, share_minor, override_flag),
            )

        _bump_trip_version(conn, trip_id)
        sym = CURRENCY_SYMBOLS.get(trip["base_currency"], trip["base_currency"] + " ")
        fixed_tag = " [Fixed]" if req.is_fixed_cost else ""
        _log_activity(
            conn,
            trip_id,
            actor["name"],
            f"Added expense '{req.title.strip()}' ({sym}{from_minor_units(amount_minor):,.2f}){fixed_tag}",
        )

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "expense_added"})
    return build_trip_payload(trip_id)


@app.patch("/api/trips/{trip_id}/expenses/{expense_id}")
def update_expense(trip_id: int, expense_id: int, req: UpdateExpenseRequest) -> Dict[str, Any]:
    with db_transaction() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found.")
        if trip["status"] == "closed":
            raise HTTPException(status_code=400, detail="Trip is closed. Reopen it to edit expenses.")

        existing = conn.execute(
            "SELECT * FROM expenses WHERE id = ? AND trip_id = ?",
            (expense_id, trip_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Expense not found.")

        actor = _get_actor(conn, trip_id, req.actor_member_id)

        if req.expected_version is not None and existing["version"] != req.expected_version:
            raise HTTPException(
                status_code=409,
                detail="This expense was modified by another member. Syncing latest version.",
            )

        new_title = req.title.strip() if req.title is not None else existing["title"]
        new_amount_minor = to_minor_units(req.amount) if req.amount is not None else existing["amount_minor"]
        new_cat = req.category or existing["category"]
        new_date = req.expense_date or existing["expense_date"]
        new_paid_by = req.paid_by if req.paid_by is not None else existing["paid_by"]
        new_split_type = req.split_type or existing["split_type"]
        new_fixed = (1 if req.is_fixed_cost else 0) if req.is_fixed_cost is not None else existing["is_fixed_cost"]
        new_notes = req.notes.strip() if req.notes is not None else existing["notes"]

        current_splits = conn.execute(
            "SELECT member_id, share_minor FROM expense_splits WHERE expense_id = ?",
            (expense_id,),
        ).fetchall()

        p_ids = (
            req.participant_ids
            if req.participant_ids is not None
            else [r["member_id"] for r in current_splits]
        )
        exact_map = req.exact_amounts
        if new_split_type == "exact" and exact_map is None:
            exact_map = {str(r["member_id"]): from_minor_units(r["share_minor"]) for r in current_splits}

        splits_map = _resolve_and_validate_splits(
            conn=conn,
            trip_id=trip_id,
            actor=actor,
            amount_minor=new_amount_minor,
            expense_date=new_date,
            split_type=new_split_type,
            participant_ids=p_ids,
            exact_amounts=exact_map,
            allow_admin_override=req.allow_admin_override,
        )

        conn.execute(
            """
            UPDATE expenses
            SET title = ?, amount_minor = ?, category = ?, expense_date = ?, paid_by = ?,
                split_type = ?, is_fixed_cost = ?, notes = ?, version = version + 1
            WHERE id = ? AND trip_id = ?
            """,
            (new_title, new_amount_minor, new_cat, new_date, new_paid_by, new_split_type, new_fixed, new_notes, expense_id, trip_id),
        )
        conn.execute("DELETE FROM expense_splits WHERE expense_id = ?", (expense_id,))
        for mid, (share_minor, override_flag) in splits_map.items():
            conn.execute(
                "INSERT INTO expense_splits (expense_id, member_id, share_minor, admin_override) VALUES (?, ?, ?, ?)",
                (expense_id, mid, share_minor, override_flag),
            )

        _bump_trip_version(conn, trip_id)
        _log_activity(conn, trip_id, actor["name"], f"Updated expense '{new_title}'")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "expense_updated"})
    return build_trip_payload(trip_id)


@app.delete("/api/trips/{trip_id}/expenses/{expense_id}")
def delete_expense(trip_id: int, expense_id: int, actor_member_id: int = Query(...)) -> Dict[str, Any]:
    with db_transaction() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found.")
        if trip["status"] == "closed":
            raise HTTPException(status_code=400, detail="Trip is closed. Reopen it to delete expenses.")

        actor = _get_actor(conn, trip_id, actor_member_id)
        existing = conn.execute(
            "SELECT * FROM expenses WHERE id = ? AND trip_id = ?",
            (expense_id, trip_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Expense not found.")

        conn.execute("DELETE FROM expenses WHERE id = ? AND trip_id = ?", (expense_id, trip_id))
        _bump_trip_version(conn, trip_id)
        _log_activity(conn, trip_id, actor["name"], f"Deleted expense '{existing['title']}'")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "expense_deleted"})
    return build_trip_payload(trip_id)


# ---------------------------------------------------------------------------
# API Routes — Settlement Tracking & CSV Export (Extra Features)
# ---------------------------------------------------------------------------
@app.post("/api/trips/{trip_id}/settlement/mark-paid")
def mark_settlement_paid(trip_id: int, req: MarkSettlementPaidRequest) -> Dict[str, Any]:
    amount_minor = to_minor_units(req.amount)
    with db_transaction() as conn:
        actor = _get_actor(conn, trip_id, req.actor_member_id)
        existing = conn.execute(
            """
            SELECT id FROM settlement_payments
            WHERE trip_id = ? AND from_member_id = ? AND to_member_id = ? AND amount_minor = ?
            """,
            (trip_id, req.from_member_id, req.to_member_id, amount_minor),
        ).fetchone()
        if existing:
            conn.execute("DELETE FROM settlement_payments WHERE id = ?", (existing["id"],))
            _log_activity(conn, trip_id, actor["name"], "Unmarked a settlement transfer")
        else:
            conn.execute(
                """
                INSERT INTO settlement_payments (trip_id, from_member_id, to_member_id, amount_minor, paid_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (trip_id, req.from_member_id, req.to_member_id, amount_minor, utc_now_iso()),
            )
            _log_activity(conn, trip_id, actor["name"], "Marked a settlement transfer as paid")

    broker.publish(trip_id, "trip_updated", {"trip_id": trip_id, "reason": "settlement_updated"})
    return build_trip_payload(trip_id)


@app.get("/api/trips/{trip_id}/export.csv")
def export_trip_csv(trip_id: int):
    data = build_trip_payload(trip_id)
    buf = io.StringIO()
    writer = csv.writer(buf)
    trip = data["trip"]

    writer.writerow(["TripSplit Expense & Settlement Export", trip["name"], f"{trip['start_date']} to {trip['end_date']}", trip["base_currency"]])
    writer.writerow([])
    writer.writerow(["Date", "Title", "Category", "Type", "Paid By", f"Amount ({trip['base_currency']})", "Split Type", "Split Details"])
    for e in data["expenses"]:
        split_str = "; ".join(f"{s['member_name']}: {s['share']:.2f}" for s in e["splits"])
        writer.writerow([
            e["expense_date"],
            e["title"],
            e["category"],
            "Fixed" if e["is_fixed_cost"] else "Shared",
            e["paid_by_name"],
            f"{e['amount']:.2f}",
            e["split_type"],
            split_str,
        ])

    writer.writerow([])
    writer.writerow(["Member Balances"])
    writer.writerow(["Member", "Role", "Status", "Paid", "Consumed", "Net Balance"])
    for b in data["balances"]:
        writer.writerow([
            b["name"],
            b["role"],
            "Active" if b["is_active"] else f"Left ({b['left_at'][:10]})",
            f"{b['paid']:.2f}",
            f"{b['consumed']:.2f}",
            f"{b['net']:+.2f}",
        ])

    writer.writerow([])
    writer.writerow(["Minimised Settlement Plan"])
    writer.writerow(["From", "To", f"Amount ({trip['base_currency']})", "Paid Status"])
    for s in data["settlement"]:
        writer.writerow([s["from_name"], s["to_name"], f"{s['amount']:.2f}", "Paid" if s["is_paid"] else "Pending"])

    buf.seek(0)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in trip["name"])
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="TripSplit_{safe_name}.csv"'},
    )


# ---------------------------------------------------------------------------
# Frontend Static Files & SPA Catch-all
# ---------------------------------------------------------------------------
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
@app.get("/trip/{trip_id}")
@app.get("/join/{join_code}")
def serve_spa(trip_id: Optional[int] = None, join_code: Optional[str] = None):
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend assets not found.")
    return FileResponse(str(index_path))
