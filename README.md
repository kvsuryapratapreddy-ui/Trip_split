<div align="center">

# TripSplit

### Collaborative Group Trip Planner with Multi-Stop Routes & Smart Expense Settlement

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Render-4f46e5?style=for-the-badge&logo=render&logoColor=white)](https://trip-split-pf0y.onrender.com)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![SQLite WAL](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Tests](https://img.shields.io/badge/Edge--Case%20Tests-10%2F10%20Passing-10b981?style=for-the-badge)](#running-the-test-suite)

**Built for GDG IIT Patna × Hack2Skill**

### [🚀 Open Live Deployed App → `https://trip-split-pf0y.onrender.com`](https://trip-split-pf0y.onrender.com)

</div>

---

## Overview

Group trips are fun to plan and painful to settle. **TripSplit** replaces scattered chat threads and messy spreadsheets with a real-time collaborative web app where groups can plan multi-stop routes with different travel modes, welcome friends who join mid-trip or leave early without unfair charges, track shared and upfront fixed expenses with penny-exact math, and close the trip with visual analytics and a minimised settlement plan.

> **1-Click Evaluator Demo:** Open [https://trip-split-pf0y.onrender.com](https://trip-split-pf0y.onrender.com) and click **"Explore Live Demo: Rajasthan Trip"** (Join Code: `RAJ2026`). Use the **"Acting as"** dropdown in the top bar to switch between **Aman (Admin)**, **Riya**, **Karan**, and **Neha** (Day 4 late joiner), or open two browser tabs side-by-side to see real-time sync in action.

---

## Screenshots

### 1. Trip Lobby & Instant Join by Code
![TripSplit Lobby](screenshots/01_lobby.png)

### 2. Trip Workspace & Interactive Multi-Stop Route Map
![Interactive Route Map](screenshots/02_route_map.png)

### 3. Multi-Stop Itinerary, Per-Leg Travel Modes & Mid-Route Insertion
![Multi-Stop Itinerary](screenshots/03_itinerary.png)

### 4. End-of-Trip Report & Minimised Settlement Plan
![Minimised Settlement Plan](screenshots/04_settlement.png)

### 5. Spending Analytics — Category, Daily Trend & Paid vs. Consumed Charts
![Analytics Dashboard](screenshots/05_analytics.png)

---

## Pre-Filled Demo Scenario (`RAJ2026` — Rajasthan Trip)

The live site ships pre-seeded with the complete illustrative scenario so evaluators can immediately verify every calculation:

| Detail | Demo Data |
| :--- | :--- |
| **Route (5 Stops)** | `Delhi` → `Jaipur` *(Train)* → `Ajmer` *(Car, inserted mid-trip)* → `Pushkar` *(Car)* → `Udaipur` *(Bus)* |
| **Members** | **Aman** *(Admin, Day 1)*, **Riya** *(Day 1)*, **Karan** *(Day 1)*, **Neha** *(Joined mid-trip on Day 4)* |
| **Expenses** | Jaipur Hotel ₹9,000 *(Fixed Upfront, Day 1, 3 people)* • Dinner in Jaipur ₹2,400 *(Day 2, 3 people)* • Scooter Rental ₹1,200 *(Day 4, all 4 people)* |
| **Verified Balances** | Aman **+₹4,900** • Riya **-₹1,700** • Karan **-₹2,900** • Neha **-₹300** *(never charged for Day 1–2 expenses)* |
| **Minimised Settlement** | `Karan → Aman: ₹2,900` • `Riya → Aman: ₹1,700` • `Neha → Aman: ₹300` *(3 transfers, exact match)* |

---

## Core Features

- **Trip & Group Management**: Create trips with origin, destination, dates, and base currency (`INR`, `USD`, `EUR`, `GBP`, `JPY`, `AUD`, `SGD`). Invite via shareable link (`/join/<CODE>`) or join code. Supports **Trip Admin** and **Member** roles, mid-trip joining (`joined_at`), and early-exit tracking (`left_at`).
- **Multi-Stop Route Planning**: Support for unlimited intermediate stops, one-click **"+ Insert Stop Here"** between any two stops, drag/button reordering, arrival/departure timestamps, duration of stay, notes, and per-leg travel modes (**Car/Cab**, **Train**, **Bus**, **Flight**, **Bike/Scooter**, **Walking**).
- **Smart Expense Tracking**: Six categories (`stay`, `food`, `transport`, `activities`, `shopping`, `other`), **Equal** and **Exact** split modes, **Fixed / Upfront Cost** tagging, live split previews, and running net balances.
- **End-of-Trip Analysis & Settlement**: Closing the trip locks expenses and generates total spend, per-person average, Category-wise doughnut chart, Day-wise spending bar chart, Paid vs. Consumed grouped bar chart, and a minimised settlement plan.

---

## Extra Features Implemented

| Feature | How It Works on the Live Site |
| :--- | :--- |
| **Real-Time Multi-User Sync (SSE)** | Server-Sent Events stream (`/api/trips/{id}/events`) broadcasts stop, travel-mode, member, and expense updates instantaneously across all open browsers. |
| **Interactive Route Map** | Leaflet + OpenStreetMap plots numbered stop markers, color-coded travel-mode polylines, and automatic haversine distance & mode-based travel-time estimates. |
| **Built-In Local Travel Guide** | Click **Local Guide** on any stop for curated places to visit, local food picks, and travel tips — works with zero external API keys. |
| **Optimistic Concurrency Control** | Versioned records (`version` columns) + SQLite WAL mode prevent silent overwrites when two members edit the same stop or expense simultaneously. |
| **Settlement Tracker & Exports** | Mark individual transfers as **Paid**, copy a WhatsApp-ready settlement summary, **Export CSV**, or **Print / Save PDF**. |
| **Live Activity Audit Feed** | Chronological log of joins, route edits, travel-mode changes, expenses, and trip status updates. |
| **One-Click Role Switcher & Demo Reset** | Switch acting member from the header to test Admin vs. Member permissions, or reset the Rajasthan Trip demo anytime. |

---

## How the Late-Joiner, Rounding & Settlement Logic Works

All monetary math is **100% deterministic Python code** (`app/finance.py`) using **integer minor units** (paise/cents: `round(amount * 100)`), never floating-point arithmetic or LLM estimates:

1. **Late-Joiner & Early-Leaver Rule**:
   - Each member stores `joined_at` and optional `left_at`.
   - For an expense on `expense_date`, a member is eligible by default only when `joined_at[:10] <= expense_date` and (`left_at is None` or `expense_date <= left_at[:10]`).
   - Joining mid-trip never alters past expenses; leaving early automatically excludes the member from subsequent expenses.
   - A **Trip Admin** can explicitly check **Admin Override** to include an out-of-window member (e.g., an advance booking), clearly labeled `(Admin override)` on the split.

2. **Exact Minor-Unit Rounding**:
   - Equal splits compute `base, remainder = divmod(total_minor, n)` and distribute `+1` minor unit (`0.01`) deterministically to the first `remainder` sorted participants.
   - Example: `₹100.00 ÷ 3` → `₹33.34`, `₹33.33`, `₹33.33` (always sums to `₹100.00` strictly).
   - Exact splits strictly validate `sum(shares_minor) == total_minor` and reject mismatches with the exact discrepancy.

3. **Debt Simplification & Circular Debt Elimination**:
   - Each member's net balance is `net_minor = paid_minor - consumed_minor`.
   - When the payer is part of the split, their own share is deducted automatically so they are never owed money by themselves.
   - Circular debts (`A → B → C → A`) cancel automatically in net balances.
   - Settlement runs a two-pass solver: **Pass 1** matches exact equal-amount debtor/creditor pairs in 1 transfer; **Pass 2** greedily matches the largest remaining debtor to the largest remaining creditor, guaranteeing `≤ N - 1` transfers and exact conservation of money.

---

## Edge Cases Handled & Verified

| Edge Case Scenario | Handled Behaviour |
| :--- | :--- |
| **Person joins mid-trip** | Excluded from earlier expenses by default; only a Trip Admin can explicitly override. |
| **Person leaves early** | Marked inactive with `left_at` date; excluded from all expenses after exit. |
| **Expense split among subset** | Only selected participants' `consumed` and `net` balances are affected. |
| **Payer is part of the split** | Own share is subtracted (`net = paid - consumed`); never owed to themselves. |
| **Uneven division (`₹100 ÷ 3`)** | Integer minor-unit `divmod` guarantees split sums always equal the exact total. |
| **Circular debts (`A→B→C→A`)** | Net-balance consolidation + min-cash-flow eliminates circular transfers completely. |
| **Simultaneous edits** | SQLite WAL + `BEGIN IMMEDIATE` + Optimistic Concurrency Control (`409 Conflict` auto-sync). |
| **Stop inserted mid-route** | Atomically shifts subsequent stop positions and broadcasts updated order via SSE. |
| **Travel mode changed** | Updates the specific leg atomically, persists to DB, and syncs live to all members. |

---

## Tech Stack

- **Backend**: Python 3.11, FastAPI, Uvicorn, Pydantic
- **Database**: SQLite (WAL mode + foreign keys + immediate write transactions)
- **Frontend**: Mobile-First Responsive SPA — HTML5, Tailwind CSS, Vanilla JS, Chart.js, Leaflet.js
- **Deployment**: Render (`render.yaml`, `Procfile`, `Dockerfile`)

---

## Local Setup

```bash
# 1. Clone the repository
git clone <your-repo-url>
cd tripsplit

# 2. Install dependencies
pip install -r requirements.txt

# 3. (Optional) Copy environment template
cp .env.example .env

# 4. Run the app locally
python -m uvicorn app.main:app --reload --port 8000
```

Open `http://127.0.0.1:8000` in your browser.

### Running the Test Suite

```bash
python -m unittest discover -s tests -v
```

Verifies all 10 unit and integration tests covering every financial calculation, all 9 edge cases, multi-threaded concurrent writes, and CSV export.

### Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DATABASE_PATH` | `./data/tripsplit.db` | Path to the SQLite database file |
| `PORT` | `8000` | Port for Uvicorn (automatically set by Render/Railway) |

No third-party API keys are required—all features work out of the box.
