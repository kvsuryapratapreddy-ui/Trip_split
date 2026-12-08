# TripSplit — Collaborative Group Trip Planner & Smart Expense Settlement

Built for **GDG IIT Patna × Hack2Skill**. TripSplit lets groups collaboratively plan multi-stop routes with per-leg travel modes, handle mid-trip joiners and early leavers fairly, track shared and upfront fixed expenses with penny-exact math, and close the trip with visual analytics and a minimised debt settlement plan.

---

## Live Demo & Pre-Filled Scenario

The app ships with the **Rajasthan Trip** demo pre-loaded (Join Code: `RAJ2026`), matching the hackathon scenario:
- **Route**: `Delhi → Jaipur (Train) → Ajmer (Car, inserted mid-trip) → Pushkar (Car) → Udaipur (Bus)`
- **Members**: Aman (Admin, Day 1), Riya (Day 1), Karan (Day 1), and **Neha** (joined mid-trip on Day 4)
- **Expenses**:
  - Jaipur Hotel Booking — ₹9,000 *(Fixed upfront cost, Day 1, Aman, Riya, Karan)*
  - Dinner at Chokhi Dhani — ₹2,400 *(Day 2, paid by Riya, Aman, Riya, Karan)*
  - Scooter Rental in Pushkar — ₹1,200 *(Day 4, paid by Karan, all 4 members)*
- **Verified Balances**: Aman `+₹4,900`, Riya `-₹1,700`, Karan `-₹2,900`, Neha `-₹300` (Neha is never charged for Day 1–2 expenses).

Use the **"Acting as"** switcher in the top bar to test Trip Admin vs. Member permissions in one click, or open two browser tabs side-by-side to see **live real-time SSE sync** in action.

---

## Core Features

1. **Trip & Group Management**
   - Create trips with name, origin, destination, dates, and base currency (`INR`, `USD`, `EUR`, `GBP`, `JPY`, `AUD`, `SGD`).
   - Shareable invite links (`/join/<CODE>`) and join codes.
   - Mid-trip join timestamps (`joined_at`) and early-exit tracking (`left_at`).
   - Role-based access: **Trip Admin** (manage members/roles, override late-joiner/early-leaver inclusion, close/reopen trip) and **Member**.
   - **Real-time multi-user sync** via Server-Sent Events (SSE) with automatic fallback refresh.

2. **Multi-Stop Route Planner**
   - Unlimited intermediate stops between origin and destination.
   - Insert a stop directly between any two existing stops, edit arrival/departure times, duration of stay, notes, delete, or reorder stops.
   - Per-leg travel modes: **Car/Cab**, **Train**, **Bus**, **Flight**, **Bike/Scooter**, and **Walking**.

3. **Smart Expense Tracking & Live Balances**
   - Categories: Stay, Food, Transport, Activities, Shopping, Other.
   - Split types: **Equal** (with deterministic minor-unit rounding) and **Exact amounts per person**.
   - Upfront **Fixed Costs** flag (hotels, tickets, rentals).
   - Live running net balances (Paid vs. Consumed vs. Net) updated after every entry.

4. **End-of-Trip Analytics & Minimised Settlement**
   - Total spend, per-person average, and fixed vs. variable split.
   - Interactive **Chart.js** charts: Category-wise doughnut, Day-wise spending trend, and Paid vs. Consumed grouped bar chart.
   - Deterministic **minimised debt settlement plan** cancelling circular debts (`A → B → C → A`).

---

## Extra Features Implemented

- **Real-Time Live Sync (SSE)**: Changes to stops, travel modes, members, or expenses stream instantaneously to all connected browsers without manual refresh.
- **Interactive Route Map (Leaflet + OpenStreetMap)**: Plots numbered stop markers and color-coded travel-mode polylines with automatic haversine distance and mode-based travel time estimates.
- **Built-in Local Travel Guide**: Curated places to visit, local food recommendations, and travel tips for stops (works offline with zero external API keys).
- **Optimistic Concurrency Control (OCC) + SQLite WAL**: Versioned edits prevent silent overwrites when two users edit the same stop or expense simultaneously.
- **Settlement Payment Tracker & Exports**: Mark individual transfers as paid, copy WhatsApp-ready settlement summaries, export full trip data to **CSV**, or **Print / Save PDF**.
- **Live Activity Audit Feed**: Chronological log of joins, route edits, and expenses.

---

## How Late-Joiner, Rounding & Settlement Logic Works

All financial math is **100% deterministic Python code** (`app/finance.py`) using **integer minor units** (paise/cents, `round(amount * 100)`), eliminating floating-point drift:

1. **Late-Joiner & Early-Leaver Rule**:
   - Every member has `joined_at` and optional `left_at` timestamps.
   - For any expense dated `expense_date`, a member is eligible by default only if `joined_at[:10] <= expense_date <= left_at[:10]` (when `left_at` is set).
   - Joining mid-trip never mutates earlier expenses. Leaving early automatically excludes the member from future expenses.
   - A **Trip Admin** can explicitly toggle **Admin Override** to include an out-of-window member (e.g., for an advance group booking), which is tagged clearly on the split.

2. **Exact Minor-Unit Rounding**:
   - Equal splits compute `base, remainder = divmod(total_minor, n)` and assign `+1` minor unit (`0.01`) deterministically to the first `remainder` sorted participants.
   - Example: `₹100.00 ÷ 3` → `₹33.34`, `₹33.33`, `₹33.33` (sums to `₹100.00` strictly).
   - Exact splits reject any submission whose minor-unit sum does not equal `total_minor`.

3. **Debt Simplification & Circular Debt Elimination**:
   - For each member: `net_minor = paid_minor - consumed_minor`.
   - If a member pays for an expense and is also in the split, their own share is subtracted from `paid_minor`, so they are never owed their own share.
   - Circular debts (`A → B → C → A`) cancel out automatically in net balances.
   - The settlement algorithm first matches exact equal-amount debtor/creditor pairs in 1 transfer, then greedily matches the largest remaining debtor with the largest remaining creditor, guaranteeing `≤ N - 1` transfers and exact conservation of funds.

---

## Tech Stack

- **Backend**: Python 3.11, FastAPI, Uvicorn, Pydantic
- **Database**: SQLite with WAL mode (`PRAGMA journal_mode=WAL`) & atomic `BEGIN IMMEDIATE` transactions
- **Frontend**: Responsive Mobile-First SPA (HTML5, Tailwind CSS, Vanilla JS, Chart.js, Leaflet.js)
- **Testing**: Python `unittest` + FastAPI `TestClient` covering all 9 edge cases and multi-threaded concurrent writes

---

## Local Setup & Running Tests

```bash
# 1. Clone or unzip the project
cd tripsplit

# 2. Create a virtual environment and install dependencies
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Copy environment template (optional)
cp .env.example .env

# 4. Run the automated test suite (verifies all 9 edge cases)
python3 -m unittest discover -s tests -v

# 5. Start the app locally
uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000` in your browser!

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DATABASE_PATH` | `./data/tripsplit.db` | Path to the SQLite database file |
| `PORT` | `8000` | Port used by Uvicorn in production (set automatically by Render/Railway) |

No API keys are required—the entire app (including the map and travel guide) works out of the box.

---

## Deploying to Production (Free Tier)

### Option A: Render (Recommended — 2 Minutes)
1. Push this folder to a public GitHub repository.
2. Go to [render.com](https://render.com) → **New +** → **Blueprint** (or **Web Service**) and connect your repo.
3. Render auto-detects `render.yaml` (`pip install -r requirements.txt` and `uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
4. Click **Deploy** — your public URL will be live in ~1–2 minutes!

### Option B: Railway / Fly.io
- Both auto-detect `Procfile` or `Dockerfile`. Connect your GitHub repo and deploy directly.
