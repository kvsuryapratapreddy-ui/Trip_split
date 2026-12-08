"""
Pre-filled Demo Trip Seeder ("Rajasthan Trip" from Section 9 of the Problem Statement).

Creates a realistic multi-stop collaborative trip with a late joiner (Neha joining Day 4),
fixed upfront hotel cost, mid-route inserted stop (Ajmer), and verifiable balances.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.database import db_transaction
from app.finance import split_equal_minor, to_minor_units
from app.suggestions import lookup_city_coords


DEMO_JOIN_CODE = "RAJ2026"


def ensure_demo_trip(db_path: Path | None = None, force_reset: bool = False) -> int:
    """Create the Rajasthan Trip demo if it doesn't exist (or reset it if requested)."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with db_transaction(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM trips WHERE join_code = ?", (DEMO_JOIN_CODE,)
        ).fetchone()

        if existing and not force_reset:
            return int(existing["id"])

        if existing and force_reset:
            conn.execute("DELETE FROM trips WHERE id = ?", (existing["id"],))

        # 1. Create Rajasthan Trip (Day 1 to Day 6)
        cur = conn.execute(
            """
            INSERT INTO trips (name, origin, destination, start_date, end_date, base_currency, join_code, status, version, is_demo, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', 1, 1, ?)
            """,
            (
                "Rajasthan Trip",
                "Delhi",
                "Udaipur",
                "2026-12-10",
                "2026-12-15",
                "INR",
                DEMO_JOIN_CODE,
                now,
            ),
        )
        trip_id = int(cur.lastrowid)

        # 2. Add Members (Aman = Admin, Riya & Karan = Day 1 Members, Neha = Day 4 Late Joiner)
        members_data = [
            ("Aman", "admin", "2026-12-10T07:00:00", None, 1, "#4f46e5"),
            ("Riya", "member", "2026-12-10T07:15:00", None, 1, "#ec4899"),
            ("Karan", "member", "2026-12-10T07:20:00", None, 1, "#0ea5e9"),
            ("Neha", "member", "2026-12-13T09:00:00", None, 1, "#10b981"),
        ]
        member_ids = {}
        for name, role, joined_at, left_at, is_active, color in members_data:
            mcur = conn.execute(
                """
                INSERT INTO members (trip_id, name, role, joined_at, left_at, is_active, avatar_color, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (trip_id, name, role, joined_at, left_at, is_active, color, now),
            )
            member_ids[name] = int(mcur.lastrowid)

        # 3. Multi-Stop Route: Delhi -> Jaipur -> Ajmer (inserted mid-trip) -> Pushkar -> Udaipur
        stops_data = [
            ("Delhi", 0, None, "2026-12-10T06:00", "2026-12-10T06:30", 0.5, "Meet at New Delhi Railway Station (Platform 1)"),
            ("Jaipur", 1, "train", "2026-12-10T11:15", "2026-12-12T09:00", 45.5, "Amer Fort, Hawa Mahal & Bapu Bazaar"),
            ("Ajmer", 2, "car", "2026-12-12T11:30", "2026-12-12T15:30", 4.0, "Added mid-trip: Ajmer Sharif & Ana Sagar Lake"),
            ("Pushkar", 3, "car", "2026-12-12T16:15", "2026-12-14T08:30", 40.0, "Sunset at Pushkar Ghats; Neha joins on Day 4"),
            ("Udaipur", 4, "bus", "2026-12-14T14:30", "2026-12-15T20:00", 29.5, "City Palace, Lake Pichola sunset boat ride"),
        ]
        for name, pos, mode, arr, dep, dur, notes in stops_data:
            coords = lookup_city_coords(name)
            lat, lng = coords if coords else (None, None)
            conn.execute(
                """
                INSERT INTO stops (trip_id, name, position, travel_mode_from_prev, arrival_at, departure_at, duration_hours, notes, lat, lng, version, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (trip_id, name, pos, mode, arr, dep, dur, notes, lat, lng, now),
            )

        # 4. Expenses matching Section 9 Sample Scenario
        expenses_data = [
            (
                "Jaipur Hotel Booking (2 Nights)",
                9000.00,
                "stay",
                "2026-12-10",
                member_ids["Aman"],
                "equal",
                1,
                "Fixed upfront booking for the original 3 travellers",
                [member_ids["Aman"], member_ids["Riya"], member_ids["Karan"]],
            ),
            (
                "Dinner at Chokhi Dhani, Jaipur",
                2400.00,
                "food",
                "2026-12-11",
                member_ids["Riya"],
                "equal",
                0,
                "Day 2 group dinner — before Neha joined",
                [member_ids["Aman"], member_ids["Riya"], member_ids["Karan"]],
            ),
            (
                "Scooter Rental in Pushkar",
                1200.00,
                "transport",
                "2026-12-13",
                member_ids["Karan"],
                "equal",
                0,
                "Day 4 local exploration — split among all 4",
                [member_ids["Aman"], member_ids["Riya"], member_ids["Karan"], member_ids["Neha"]],
            ),
        ]

        for title, amt, cat, exp_date, paid_by, stype, is_fixed, notes, participants in expenses_data:
            amt_minor = to_minor_units(amt)
            ecur = conn.execute(
                """
                INSERT INTO expenses (trip_id, title, amount_minor, category, expense_date, paid_by, split_type, is_fixed_cost, notes, version, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (trip_id, title, amt_minor, cat, exp_date, paid_by, stype, is_fixed, notes, paid_by, now),
            )
            expense_id = int(ecur.lastrowid)
            shares = split_equal_minor(amt_minor, participants)
            for mid, share_minor in shares.items():
                conn.execute(
                    """
                    INSERT INTO expense_splits (expense_id, member_id, share_minor, admin_override)
                    VALUES (?, ?, ?, 0)
                    """,
                    (expense_id, mid, share_minor),
                )

        # 5. Activity Log
        logs = [
            ("Aman", "Created Rajasthan Trip (Delhi → Udaipur) with code RAJ2026"),
            ("Aman", "Added fixed upfront cost: Jaipur Hotel Booking (₹9,000)"),
            ("Riya", "Logged Day 2 expense: Dinner at Chokhi Dhani, Jaipur (₹2,400)"),
            ("Aman", "Inserted new stop Ajmer between Jaipur and Pushkar"),
            ("Neha", "Joined the trip on Day 4 via shareable link"),
            ("Karan", "Logged Day 4 expense: Scooter Rental in Pushkar (₹1,200) split among all 4"),
        ]
        for actor, action in logs:
            conn.execute(
                "INSERT INTO activity_logs (trip_id, actor_name, action, created_at) VALUES (?, ?, ?, ?)",
                (trip_id, actor, action, now),
            )

        return trip_id
