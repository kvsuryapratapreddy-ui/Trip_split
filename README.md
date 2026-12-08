# TripSplit — Collaborative Group Trip Planner & Smart Expense Settlement

**Live Demo:** [https://trip-split-pf0y.onrender.com](https://trip-split-pf0y.onrender.com)  
**Event:** GDG IIT Patna × Hack2Skill (1-Day Hackathon)

TripSplit is a real-time collaborative web application for planning multi-stop group trips, tracking shared and fixed upfront expenses, handling mid-trip joiners and early leavers fairly, and closing the trip with visual analytics and a minimised debt settlement plan.

## Quick Start for Evaluators

1. Open [https://trip-split-pf0y.onrender.com](https://trip-split-pf0y.onrender.com).
2. Click **Explore Live Demo: Rajasthan Trip** (Join Code: `RAJ2026`).
3. Use the **Acting as** switcher in the top bar to switch between **Aman (Admin)**, **Riya**, **Karan**, and **Neha** (Day 4 late joiner).
4. Open the same URL in a second browser tab to test **real-time sync** when adding stops, changing travel modes, or logging expenses.

## Screenshots

### Trip Lobby & Instant Join


### Interactive Multi-Stop Route Map


### Multi-Stop Itinerary & Per-Leg Travel Modes


### End-of-Trip Report & Minimised Settlement Plan


### Spending Analytics (Category, Daily Trend & Paid vs. Consumed)


## Pre-Filled Demo Scenario (`RAJ2026`)

- **Trip:** Rajasthan Trip (`2026-12-10` to `2026-12-15`, Base Currency: `INR ₹`)
- **Route:** `Delhi` → `Jaipur` (Train) → `Ajmer` (Car, inserted mid-trip) → `Pushkar` (Car) → `Udaipur` (Bus)
- **Members:** Aman (Admin, Day 1), Riya (Day 1), Karan (Day 1), and Neha (joined mid-trip on Day 4)
- **Expenses:**
  - Jaipur Hotel Booking — `₹9,000.00` *(Fixed upfront cost, Day 1, Aman, Riya, Karan)*
  - Dinner at Chokhi Dhani, Jaipur — `₹2,400.00` *(Day 2, paid by Riya, Aman, Riya, Karan)*
  - Scooter Rental in Pushkar — `₹1,200.00` *(Day 4, paid by Karan, all 4 members)*
- **Verified Balances:** Aman `+₹4,900.00`, Riya `-₹1,700.00`, Karan `-₹2,900.00`, Neha `-₹300.00` (Neha is not charged for Day 1–2 expenses).
- **Minimised Settlement:** Karan pays Aman `₹2,900.00`, Riya pays Aman `₹1,700.00`, Neha pays Aman `₹300.00`.

## Core Features

### 1. Trip & Group Management
- Create trips with name, origin, destination, dates, and base currency (`INR`, `USD`, `EUR`, `GBP`, `JPY`, `AUD`, `SGD`).
- Shareable invite link (`/join/<CODE>`) and join code.
- Records exact join date/time (`joined_at`) for mid-trip joiners and exit date/time (`left_at`) for early leavers.
- Role-based permissions: **Trip Admin** (manages members/roles, overrides late-joiner/early-leaver inclusion, closes/reopens trip) and **Member**.

### 2. Multi-Stop Route Planning
- Supports origin, destination, and any number of intermediate stops.
- Insert a stop directly between any two existing stops, edit arrival/departure times, duration of stay, and notes, delete, or reorder stops at any time.
- Per-leg travel mode selector: **Car/Cab**, **Train**, **Bus**, **Flight**, **Bike/Scooter**, and **Walking**.

### 3. Expense Tracking & Live Balances
- Categories: Stay, Food, Transport, Activities, Shopping, and Other.
- Split modes: **Equal split** (with exact minor-unit rounding) and **Exact amounts per person**.
- Dedicated **Fixed / Upfront Cost** flag for pre-booked hotels, cabs, rentals, and tickets.
- Live running net balances showing Paid, Consumed, and Net Balance for each member.

### 4. End-of-Trip Analysis & Settlement
- Closing the trip locks expenses and displays total spend, per-person spend, Category-wise breakdown chart, Day-wise spending trend chart, Paid vs. Consumed comparison chart, and a minimised settlement plan.

## Extra Features Implemented

- **Real-Time Multi-User Sync (SSE):** Server-Sent Events (`/api/trips/{id}/events`) push stop, travel-mode, member, and expense updates live to all connected browsers.
- **Interactive Route Map (Leaflet + OpenStreetMap):** Displays numbered stops, color-coded travel-mode polylines, and estimated distances and travel times per leg.
- **Local Travel Guide:** Built-in places to visit, local food picks, and travel tips for stops — works with zero external API keys.
- **Optimistic Concurrency Control (OCC):** Versioned updates plus SQLite WAL mode prevent data loss or silent overwrites during simultaneous edits.
- **Settlement Tracker & Exports:** Mark transfers as Paid, copy a WhatsApp-ready settlement summary, export full trip data as **CSV**, or **Print / Save PDF**.
- **Activity Audit Feed:** Chronological log of joins, route changes, expenses, and trip status updates.

## Late-Joiner, Rounding & Settlement Logic

All financial calculations are deterministic Python code in `app/finance.py` using **integer minor units** (paise/cents: `round(amount * 100)`) so floating-point errors never occur:

1. **Late-Joiner & Early-Leaver Rule:** For any expense on `expense_date`, a member is eligible by default only if `joined_at[:10] <= expense_date` and (`left_at is None` or `expense_date <= left_at[:10]`). Joining mid-trip never modifies earlier expenses, and leaving early excludes the member from later expenses. Only a **Trip Admin** can explicitly toggle **Admin Override** to include an out-of-window member.
2. **Exact Rounding:** Equal splits compute `base, remainder = divmod(total_minor, n)` and assign `+1` minor unit (`0.01`) deterministically to the first `remainder` sorted participants (e.g., `₹100.00 ÷ 3` → `₹33.34`, `₹33.33`, `₹33.33`). Exact splits strictly require `sum(shares) == total_minor`.
3. **Debt Simplification:** Each member's net balance is `paid_minor - consumed_minor`, so a payer's own share is never counted as owed to themselves and circular debts (`A → B → C → A`) cancel automatically. Settlement matches exact equal-amount pairs first, then greedily settles the largest debtor against the largest creditor, guaranteeing at most `N - 1` transfers.

## Edge Cases Handled

| Scenario | Behaviour |
| :--- | :--- |
| Person joins mid-trip | Excluded from earlier expenses by default; Admin override required to include |
| Person leaves early | Marked inactive with `left_at`; excluded from expenses after exit |
| Expense split among subset | Only selected participants are affected |
| Same person pays & is in split | Own share is deducted (`net = paid - consumed`); never owed to self |
| Amounts don't divide evenly | Integer minor-unit rounding guarantees exact total match |
| Circular debts (`A → B → C → A`) | Net-balance consolidation cancels cycles completely |
| Two people editing at once | SQLite WAL + `BEGIN IMMEDIATE` + Optimistic Concurrency Control (`409` auto-sync) |
| New stop inserted mid-route | Shifts subsequent stop positions atomically and syncs via SSE |
| Travel mode changed on a leg | Saved atomically and broadcast live to all connected users |

## Tech Stack

- **Backend:** Python 3.11, FastAPI, Uvicorn, Pydantic
- **Database:** SQLite (WAL mode, foreign keys, immediate write transactions)
- **Frontend:** Responsive SPA — HTML5, Tailwind CSS, Vanilla JavaScript, Chart.js, Leaflet.js
- **Deployment:** Render (`render.yaml`, `Procfile`, `Dockerfile`)

## Local Setup & Testing

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. (Optional) Copy environment template
cp .env.example .env

# 3. Run automated tests (verifies all 9 edge cases + concurrency)
python -m unittest discover -s tests -v

# 4. Start the development server
python -m uvicorn app.main:app --reload --port 8000
```

Open `http://127.0.0.1:8000` in your browser.

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DATABASE_PATH` | `./data/tripsplit.db` | Path to the SQLite database file |
| `PORT` | `8000` | Server port (set automatically by Render/Railway) |

No API keys are required.
