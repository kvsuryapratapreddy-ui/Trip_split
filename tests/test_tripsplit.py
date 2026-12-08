"""
Comprehensive Automated Test Suite for TripSplit.

Verifies ALL 9 Edge Cases from Section 5 of the Problem Statement + Section 9 Demo Scenario:
  1. Person joins mid-trip (not charged for earlier expenses unless Admin overrides)
  2. Person leaves early (not charged for expenses after exit)
  3. Expense split among only some people (only those people affected)
  4. Same person pays and is part of the split (own share not owed to themselves)
  5. Amounts that don't divide evenly (exact minor-unit rounding sum match)
  6. Circular debts (A -> B -> C -> A simplified to 0 / minimal transfers)
  7. Two people editing at the same time (WAL + OCC: no data loss or corruption)
  8. New stop added between two existing stops (route order updates atomically)
  9. Travel mode changed between two stops (persisted and returned)
"""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import init_db
from app.finance import (
    MemberBalance,
    compute_balances,
    simplify_debts,
    split_equal_minor,
    to_minor_units,
    validate_exact_minor,
)
from app.main import app
from app.seed import ensure_demo_trip


class TestFinanceEngine(unittest.TestCase):
    """Pure deterministic financial engine tests."""

    def test_uneven_rounding_exact_match(self):
        # Edge Case #5: ₹100.00 split among 3 people -> 33.34 + 33.33 + 33.33 = 100.00 exactly
        total_minor = to_minor_units(100.00)
        shares = split_equal_minor(total_minor, [1, 2, 3])
        self.assertEqual(sum(shares.values()), total_minor)
        self.assertEqual(sorted(shares.values()), [3333, 3333, 3334])

        # ₹1.00 split among 7 people -> 15, 15, 14, 14, 14, 14, 14 = 100 paise
        shares_7 = split_equal_minor(100, [10, 20, 30, 40, 50, 60, 70])
        self.assertEqual(sum(shares_7.values()), 100)
        self.assertEqual(max(shares_7.values()) - min(shares_7.values()), 1)

    def test_exact_split_validation(self):
        total = to_minor_units(250.50)
        ok = validate_exact_minor(total, {1: 10050, 2: 15000})
        self.assertEqual(sum(ok.values()), total)
        with self.assertRaises(ValueError):
            validate_exact_minor(total, {1: 10000, 2: 15000})  # Off by 0.50

    def test_circular_debt_elimination(self):
        # Edge Case #6: A -> B (500), B -> C (500), C -> A (500) => 0 transfers!
        members = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}, {"id": 3, "name": "C"}]
        expenses = [
            {"id": 1, "paid_by": 2, "amount_minor": 50000},  # B pays for A
            {"id": 2, "paid_by": 3, "amount_minor": 50000},  # C pays for B
            {"id": 3, "paid_by": 1, "amount_minor": 50000},  # A pays for C
        ]
        splits = [
            {"expense_id": 1, "member_id": 1, "share_minor": 50000},
            {"expense_id": 2, "member_id": 2, "share_minor": 50000},
            {"expense_id": 3, "member_id": 3, "share_minor": 50000},
        ]
        balances = compute_balances(members, expenses, splits)
        self.assertTrue(all(b.net_minor == 0 for b in balances.values()))
        self.assertEqual(simplify_debts(balances), [])

    def test_partial_circular_debt_simplification(self):
        # A owes B 600, B owes C 400, C owes A 400 => net: A owes B 200 (1 transfer!)
        balances = {
            1: MemberBalance(1, "A", paid_minor=40000, consumed_minor=60000),  # -200
            2: MemberBalance(2, "B", paid_minor=60000, consumed_minor=40000),  # +200
            3: MemberBalance(3, "C", paid_minor=40000, consumed_minor=40000),  # 0
        }
        transfers = simplify_debts(balances)
        self.assertEqual(len(transfers), 1)
        self.assertEqual(transfers[0].from_name, "A")
        self.assertEqual(transfers[0].to_name, "B")
        self.assertEqual(transfers[0].amount_minor, 20000)


class TestTripSplitAPI(unittest.TestCase):
    """End-to-end API tests covering all requirements & edge cases."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test.db"
        os.environ["DATABASE_PATH"] = str(self.db_path)
        init_db(self.db_path)
        ensure_demo_trip(self.db_path)
        self.client = TestClient(app)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_section9_rajasthan_demo_scenario(self):
        res = self.client.get("/api/trips/by-code/RAJ2026")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["trip"]["name"], "Rajasthan Trip")
        self.assertEqual([s["name"] for s in data["stops"]], ["Delhi", "Jaipur", "Ajmer", "Pushkar", "Udaipur"])
        self.assertEqual(data["analytics"]["total"], 12600.0)

        bal = {b["name"]: b for b in data["balances"]}
        # Neha joined Day 4 -> ONLY charged ₹300 for Day 4 scooter rental!
        self.assertEqual(bal["Neha"]["consumed"], 300.0)
        self.assertEqual(bal["Neha"]["net"], -300.0)
        # Aman paid 9000, consumed 4100 -> net +4900 (own 3000 share not owed to self!)
        self.assertEqual(bal["Aman"]["paid"], 9000.0)
        self.assertEqual(bal["Aman"]["consumed"], 4100.0)
        self.assertEqual(bal["Aman"]["net"], 4900.0)
        self.assertEqual(bal["Riya"]["net"], -1700.0)
        self.assertEqual(bal["Karan"]["net"], -2900.0)
        # Minimised settlement: 3 transfers summing to 4900
        self.assertEqual(len(data["settlement"]), 3)
        self.assertEqual(sum(t["amount"] for t in data["settlement"]), 4900.0)

    def test_late_joiner_early_leaver_and_admin_override(self):
        # Create a fresh trip (Day 1 = Dec 1, Day 5 = Dec 5)
        r = self.client.post("/api/trips", json={
            "name": "Himachal Loop",
            "origin": "Delhi",
            "destination": "Manali",
            "start_date": "2026-12-01",
            "end_date": "2026-12-05",
            "base_currency": "INR",
            "creator_name": "Aman",
        })
        self.assertEqual(r.status_code, 201)
        trip_id = r.json()["trip"]["id"]
        code = r.json()["trip"]["join_code"]
        aman_id = r.json()["current_member_id"]

        # Riya joins Day 1, Neha joins Day 3 (late joiner!)
        riya_id = self.client.post(f"/api/trips/join/{code}", json={"name": "Riya", "joined_at": "2026-12-01T08:00:00"}).json()["current_member_id"]
        neha_id = self.client.post(f"/api/trips/join/{code}", json={"name": "Neha", "joined_at": "2026-12-03T09:00:00"}).json()["current_member_id"]

        # Edge Case #1: Day 2 expense with default participants MUST exclude Neha
        r_exp = self.client.post(f"/api/trips/{trip_id}/expenses", json={
            "title": "Day 2 Breakfast",
            "amount": 1000,
            "category": "food",
            "expense_date": "2026-12-02",
            "paid_by": aman_id,
            "split_type": "equal",
            "participant_ids": [],  # auto-select eligible
            "actor_member_id": riya_id,
        })
        self.assertEqual(r_exp.status_code, 201)
        split_ids = [s["member_id"] for s in r_exp.json()["expenses"][0]["splits"]]
        self.assertNotIn(neha_id, split_ids)
        self.assertEqual(set(split_ids), {aman_id, riya_id})

        # Non-admin trying to include Neha on Day 2 MUST be rejected (400)
        r_fail = self.client.post(f"/api/trips/{trip_id}/expenses", json={
            "title": "Day 2 Cab",
            "amount": 900,
            "category": "transport",
            "expense_date": "2026-12-02",
            "paid_by": riya_id,
            "split_type": "equal",
            "participant_ids": [aman_id, riya_id, neha_id],
            "allow_admin_override": True,
            "actor_member_id": riya_id,  # Riya is NOT admin
        })
        self.assertEqual(r_fail.status_code, 400)

        # Admin explicitly overriding to include Neha on Day 2 SUCCEEDS with admin_override=True
        r_override = self.client.post(f"/api/trips/{trip_id}/expenses", json={
            "title": "Advance Bus Tickets",
            "amount": 900,
            "category": "transport",
            "expense_date": "2026-12-02",
            "paid_by": aman_id,
            "split_type": "equal",
            "participant_ids": [aman_id, riya_id, neha_id],
            "allow_admin_override": True,
            "actor_member_id": aman_id,  # Aman IS admin
        })
        self.assertEqual(r_override.status_code, 201)
        neha_sp = next(s for s in r_override.json()["expenses"][0]["splits"] if s["member_id"] == neha_id)
        self.assertTrue(neha_sp["admin_override"])

        # Edge Case #2: Mark Riya as left on Day 3 -> Day 4 expense MUST exclude Riya
        r_left = self.client.patch(f"/api/trips/{trip_id}/members/{riya_id}", json={
            "actor_member_id": aman_id,
            "is_active": False,
            "left_at": "2026-12-03T18:00:00",
        })
        self.assertEqual(r_left.status_code, 200)

        r_day4 = self.client.post(f"/api/trips/{trip_id}/expenses", json={
            "title": "Day 4 Rafting",
            "amount": 2000,
            "category": "activities",
            "expense_date": "2026-12-04",
            "paid_by": neha_id,
            "split_type": "equal",
            "participant_ids": [],
            "actor_member_id": neha_id,
        })
        self.assertEqual(r_day4.status_code, 201)
        day4_splits = [s["member_id"] for s in r_day4.json()["expenses"][0]["splits"]]
        self.assertNotIn(riya_id, day4_splits)
        self.assertEqual(set(day4_splits), {aman_id, neha_id})

    def test_partial_split_and_self_payer(self):
        # Edge Cases #3 & #4: Expense split among only some people + payer is in split
        res = self.client.get("/api/trips/by-code/RAJ2026").json()
        trip_id = res["trip"]["id"]
        members = {m["name"]: m["id"] for m in res["members"]}

        before = {b["name"]: b["net_minor"] for b in res["balances"]}

        # Riya pays ₹100.00 split among Riya, Karan, Neha (NOT Aman!) -> 33.34 + 33.33 + 33.33
        r = self.client.post(f"/api/trips/{trip_id}/expenses", json={
            "title": "Coffee & Snacks",
            "amount": 100.00,
            "category": "food",
            "expense_date": "2026-12-14",
            "paid_by": members["Riya"],
            "split_type": "equal",
            "participant_ids": [members["Riya"], members["Karan"], members["Neha"]],
            "actor_member_id": members["Riya"],
        })
        self.assertEqual(r.status_code, 201)
        after = {b["name"]: b["net_minor"] for b in r.json()["balances"]}

        # Aman was NOT in the split -> completely unaffected
        self.assertEqual(after["Aman"], before["Aman"])
        # Sum of all net balances MUST remain strictly 0
        self.assertEqual(sum(after.values()), 0)
        # Riya paid 10000 paise, her own share is 3334 paise -> net increases by 6666 paise (not 10000!)
        self.assertEqual(after["Riya"] - before["Riya"], 10000 - 3334)

    def test_mid_route_stop_insertion_and_mode_change(self):
        # Edge Cases #8 & #9: Insert stop between two existing stops & change travel mode
        r = self.client.post("/api/trips", json={
            "name": "Golden Triangle",
            "origin": "Delhi",
            "destination": "Jaipur",
            "start_date": "2026-12-10",
            "end_date": "2026-12-13",
            "base_currency": "INR",
            "creator_name": "Aman",
            "initial_travel_mode": "train",
        })
        trip_id = r.json()["trip"]["id"]
        aman_id = r.json()["current_member_id"]

        # Insert Agra at position 1 (between Delhi [0] and Jaipur [1])
        r_ins = self.client.post(f"/api/trips/{trip_id}/stops", json={
            "name": "Agra",
            "insert_at_position": 1,
            "travel_mode_from_prev": "car",
            "actor_member_id": aman_id,
        })
        self.assertEqual(r_ins.status_code, 201)
        stops = r_ins.json()["stops"]
        self.assertEqual([s["name"] for s in stops], ["Delhi", "Agra", "Jaipur"])
        self.assertEqual([s["position"] for s in stops], [0, 1, 2])
        self.assertEqual(stops[1]["travel_mode_from_prev"], "car")

        # Change travel mode for Agra -> Jaipur leg (stored on Jaipur stop) to bus
        jaipur = stops[2]
        r_mode = self.client.patch(f"/api/trips/{trip_id}/stops/{jaipur['id']}", json={
            "travel_mode_from_prev": "bus",
            "expected_version": jaipur["version"],
            "actor_member_id": aman_id,
        })
        self.assertEqual(r_mode.status_code, 200)
        self.assertEqual(r_mode.json()["stops"][2]["travel_mode_from_prev"], "bus")

    def test_concurrent_edits_no_corruption_and_occ(self):
        # Edge Case #7: Two users editing at the same time -> OCC detects stale edit & parallel adds don't lose data
        res = self.client.get("/api/trips/by-code/RAJ2026").json()
        trip_id = res["trip"]["id"]
        jaipur = res["stops"][1]
        aman_id = res["members"][0]["id"]

        # Simulate User A & User B reading the same stop version
        stale_version = jaipur["version"]
        r1 = self.client.patch(f"/api/trips/{trip_id}/stops/{jaipur['id']}", json={
            "notes": "Updated by Aman",
            "expected_version": stale_version,
            "actor_member_id": aman_id,
        })
        self.assertEqual(r1.status_code, 200)

        # User B tries to overwrite with stale version -> 409 Conflict (prevents silent overwrite!)
        r2 = self.client.patch(f"/api/trips/{trip_id}/stops/{jaipur['id']}", json={
            "notes": "Stale edit by Riya",
            "expected_version": stale_version,
            "actor_member_id": aman_id,
        })
        self.assertEqual(r2.status_code, 409)

        # Concurrent multi-threaded expense additions -> zero lost writes
        errors = []

        def add_exp(i: int):
            resp = self.client.post(f"/api/trips/{trip_id}/expenses", json={
                "title": f"Concurrent Tea #{i}",
                "amount": 50.0,
                "category": "food",
                "expense_date": "2026-12-14",
                "paid_by": aman_id,
                "split_type": "equal",
                "participant_ids": [aman_id],
                "actor_member_id": aman_id,
            })
            if resp.status_code != 201:
                errors.append(resp.text)

        threads = [threading.Thread(target=add_exp, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        final = self.client.get(f"/api/trips/{trip_id}").json()
        # 3 seeded + 6 concurrent = 9 expenses
        self.assertEqual(len(final["expenses"]), 9)

    def test_close_trip_and_csv_export(self):
        res = self.client.get("/api/trips/by-code/RAJ2026").json()
        trip_id = res["trip"]["id"]
        aman_id = res["members"][0]["id"]

        # Close trip as Admin
        r_close = self.client.patch(f"/api/trips/{trip_id}", json={
            "status": "closed",
            "actor_member_id": aman_id,
        })
        self.assertEqual(r_close.status_code, 200)
        self.assertEqual(r_close.json()["trip"]["status"], "closed")

        # CSV export works
        r_csv = self.client.get(f"/api/trips/{trip_id}/export.csv")
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("Jaipur Hotel Booking", r_csv.text)
        self.assertIn("Minimised Settlement Plan", r_csv.text)


if __name__ == "__main__":
    unittest.main()
