"""
Deterministic Financial Engine for TripSplit.

All monetary calculations strictly use integer minor units (e.g., paise / cents)
to eliminate IEEE-754 floating-point drift. Every expense split is guaranteed to
sum to the exact expense total, and debt simplification minimizes transaction count
while eliminating circular debts (A -> B -> C -> A).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple


CURRENCY_SYMBOLS: Dict[str, str] = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "AUD": "A$",
    "CAD": "C$",
    "SGD": "S$",
}


def to_minor_units(amount: float | int | str | Decimal) -> int:
    """Convert a major-unit currency amount (e.g. 100.50) to exact integer minor units (10050)."""
    dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(dec * 100)


def from_minor_units(minor: int) -> float:
    """Convert integer minor units back to a 2-decimal float for JSON display."""
    return round(minor / 100.0, 2)


def split_equal_minor(total_minor: int, member_ids: List[int]) -> Dict[int, int]:
    """
    Split `total_minor` equally among `member_ids` with deterministic penny/paisa rounding.

    Guarantees:
      - sum(result.values()) == total_minor
      - Max difference between any two shares is at most 1 minor unit (0.01)
      - Deterministic ordering by sorted member_id so results are reproducible
    """
    if total_minor < 0:
        raise ValueError("Expense amount cannot be negative.")
    unique_ids = sorted(set(member_ids))
    if not unique_ids:
        raise ValueError("At least one participant is required for a split.")

    n = len(unique_ids)
    base, remainder = divmod(total_minor, n)
    shares: Dict[int, int] = {}
    for idx, mid in enumerate(unique_ids):
        shares[mid] = base + (1 if idx < remainder else 0)
    return shares


def validate_exact_minor(total_minor: int, exact_shares_minor: Dict[int, int]) -> Dict[int, int]:
    """
    Validate an exact-amount split in integer minor units.

    Guarantees:
      - No negative shares
      - At least one participant
      - sum(exact_shares_minor.values()) == total_minor
    """
    if total_minor < 0:
        raise ValueError("Expense amount cannot be negative.")
    if not exact_shares_minor:
        raise ValueError("At least one participant is required for an exact split.")

    cleaned: Dict[int, int] = {}
    for mid, share in exact_shares_minor.items():
        if share < 0:
            raise ValueError("Individual split amounts cannot be negative.")
        cleaned[int(mid)] = int(share)

    total_allocated = sum(cleaned.values())
    if total_allocated != total_minor:
        diff = from_minor_units(total_minor - total_allocated)
        raise ValueError(
            f"Exact split amounts ({from_minor_units(total_allocated):.2f}) must equal "
            f"the expense total ({from_minor_units(total_minor):.2f}). Difference: {diff:+.2f}."
        )
    return cleaned


def is_member_eligible_for_date(
    expense_date: str,
    joined_at: str,
    left_at: Optional[str] = None,
) -> bool:
    """
    Determine whether a member is eligible by default for an expense on `expense_date`.

    Compares YYYY-MM-DD date prefixes so a member who joins on Day 3 (any time on Day 3)
    is included in Day 3 expenses but excluded from Day 1 and Day 2 expenses.
    Similarly, a member who leaves on Day 4 is included through Day 4 and excluded from Day 5+.
    """
    exp_day = expense_date[:10]
    join_day = joined_at[:10]
    if exp_day < join_day:
        return False
    if left_at:
        left_day = left_at[:10]
        if exp_day > left_day:
            return False
    return True


@dataclass
class MemberBalance:
    member_id: int
    name: str
    paid_minor: int = 0
    consumed_minor: int = 0

    @property
    def net_minor(self) -> int:
        """Positive = owed money, Negative = owes money."""
        return self.paid_minor - self.consumed_minor


@dataclass
class SettlementTransfer:
    from_member_id: int
    from_name: str
    to_member_id: int
    to_name: str
    amount_minor: int


def compute_balances(
    members: List[Dict],
    expenses: List[Dict],
    splits: List[Dict],
) -> Dict[int, MemberBalance]:
    """
    Compute exact paid, consumed, and net balance for every member.

    Note: When a member pays for an expense and is also part of its split,
    their paid_minor increases by the full expense and their consumed_minor
    increases by their own share, so their net_minor reflects ONLY what others
    owe them (never their own share).
    """
    balances: Dict[int, MemberBalance] = {
        m["id"]: MemberBalance(member_id=m["id"], name=m["name"])
        for m in members
    }

    for exp in expenses:
        payer_id = exp["paid_by"]
        if payer_id in balances:
            balances[payer_id].paid_minor += int(exp["amount_minor"])

    for sp in splits:
        mid = sp["member_id"]
        if mid in balances:
            balances[mid].consumed_minor += int(sp["share_minor"])

    return balances


def simplify_debts(balances: Dict[int, MemberBalance]) -> List[SettlementTransfer]:
    """
    Produce a minimized settlement plan from member net balances.

    Algorithm:
      1. Build lists of net debtors (net < 0) and net creditors (net > 0).
         Circular debts (e.g. A -> B -> C -> A) are already cancelled at the
         net-balance stage because each member's inflows and outflows net out.
      2. Pass 1 (Exact-pair matching): If any debtor owes the exact amount a
         creditor is owed, settle them in 1 direct transfer (often beats pure greedy).
      3. Pass 2 (Greedy largest-to-largest matching): Repeatedly settle the largest
         debtor against the largest creditor for min(debt, credit) until all
         balances reach 0.

    Guarantees:
      - Zero self-transfers
      - Strictly <= N - 1 transfers for N non-zero participants
      - Exact conservation of money in minor units
    """
    debtors: List[Tuple[int, str, int]] = []   # (member_id, name, owed_amount_positive)
    creditors: List[Tuple[int, str, int]] = [] # (member_id, name, credit_amount_positive)

    for b in balances.values():
        if b.net_minor < 0:
            debtors.append((b.member_id, b.name, -b.net_minor))
        elif b.net_minor > 0:
            creditors.append((b.member_id, b.name, b.net_minor))

    transfers: List[SettlementTransfer] = []

    # Pass 1: Exact amount pair matching to further minimize transaction count
    rem_debtors: List[List] = [[mid, name, amt] for mid, name, amt in debtors]
    rem_creditors: List[List] = [[mid, name, amt] for mid, name, amt in creditors]

    for d in rem_debtors:
        if d[2] == 0:
            continue
        for c in rem_creditors:
            if c[2] == d[2] and c[2] > 0:
                transfers.append(
                    SettlementTransfer(
                        from_member_id=d[0],
                        from_name=d[1],
                        to_member_id=c[0],
                        to_name=c[1],
                        amount_minor=d[2],
                    )
                )
                d[2] = 0
                c[2] = 0
                break

    # Filter remaining non-zero balances
    active_debtors = [d for d in rem_debtors if d[2] > 0]
    active_creditors = [c for c in rem_creditors if c[2] > 0]

    # Pass 2: Greedy largest-debtor to largest-creditor matching
    while active_debtors and active_creditors:
        active_debtors.sort(key=lambda x: (-x[2], x[0]))
        active_creditors.sort(key=lambda x: (-x[2], x[0]))

        debtor = active_debtors[0]
        creditor = active_creditors[0]

        settled = min(debtor[2], creditor[2])
        transfers.append(
            SettlementTransfer(
                from_member_id=debtor[0],
                from_name=debtor[1],
                to_member_id=creditor[0],
                to_name=creditor[1],
                amount_minor=settled,
            )
        )

        debtor[2] -= settled
        creditor[2] -= settled

        if debtor[2] == 0:
            active_debtors.pop(0)
        if creditor[2] == 0:
            active_creditors.pop(0)

    # Sort transfers cleanly by largest amount descending
    transfers.sort(key=lambda t: (-t.amount_minor, t.from_name, t.to_name))
    return transfers
