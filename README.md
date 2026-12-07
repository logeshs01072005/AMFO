# AMFO — Agentic Maritime Freight Quotation & Operations Platform

AMFO is an AI-powered maritime logistics platform providing intelligent ocean freight route intelligence, quotation workflows, live route tracking with ETAs, and role-based access for both **Administrators** and **Customers**.

---

## 🔑 Default Sign-in Credentials

The platform features a unified, secure login page at `http://127.0.0.1:5173`. Access is automatically routed according to your account role:

| Account Type | Work Email | Password | Access Level |
| :--- | :--- | :--- | :--- |
| 🛡️ **Administrator** | `admin@port.com` | `Admin@12345678` | **Full Admin Panel** (all users, verification, route tracking, metrics) |
| 👤 **Customer / User** | `admin@port1.com` | `User@12345678` | **Customer Portal** (browse routes, search, request quotes, track ETAs) |

*(You can also click **"Create account"** on the login page anytime to register new customer accounts and optionally choose pronouns such as He/Him or She/Her).*

---

## 🚀 Quick Start

### Option 1: One-Click Startup (Windows)
Double-click the **`start_servers.bat`** file in the project root:
- Automatically boots the FastAPI backend on port `8000`
- Automatically boots the Vite React frontend on port `5173`
- Opens your browser to [http://127.0.0.1:5173](http://127.0.0.1:5173)
- Backend startup reuses the saved admin and Supabase settings. Password recovery is handled in the browser with a Gmail email code.
- For self-service password recovery, configure Gmail once in `backend\.env` using the `backend\.env.example` template. Reset requests then happen entirely in the browser.

### Option 2: Manual PowerShell Launch

**Terminal 1 — Backend:**
```powershell
cd D:\AMFO\backend
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_backend.ps1
.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — Frontend:**
```powershell
cd D:\AMFO\frontend
npm run dev
```

---

## 🌟 Key Features

### 1. 🛡️ Administrator Panel
Log in with `admin@port.com` / `Admin@12345678` to access:
- **Date & Operations Overview:**
  - Top bar displays the current day and date without a clock.
  - Dashboard greeting and freight metrics summarize current operations.
- **Quotation Status Verification:**
  - Dedicated **"Verify"** button on each quote row.
  - Download a quotation PDF after creating a new quotation, from the **Customer quotations** table, or from a customer's account row.
  - Verification dialog with 1-click status updating:
    - 🟢 **Approve**
    - 🔵 **Verify**
    - 🟡 **In Review**
    - ⚪ **Pending**
    - 🔴 **Reject**
  - Instant synchronization with SQLite database and customer portal.
- **Maritime Route Tracking & ETA Calculator:**
  - Visual timeline covering booking confirmation, origin port departure, ocean corridor navigation, transshipments, and destination arrival.
  - Interactive departure date simulator showing exact arrival day & date.
- **Full User Account Management:**
  - Admin view of all registered user accounts with full names, emails, roles, join dates, and total quotation count.
  - **Filter Quotes by User:** 1-click to filter all platform quotations down to a specific customer.
  - Download that customer's latest quotation as a PDF from the account row.
  - **Account Provisioning:** Create new customer accounts with temporary passwords.
  - **Account Deletion:** Safely remove customer accounts.
- **Search & Filters:**
  - Search quotations by Quote ID, customer name, email, cargo, or route.
  - Filter by customer and filter by status.

---

### 2. 👤 Customer Portal
Log in with `admin@port1.com` / `User@12345678` to access:
- **Customer Dashboard:**
  - Summary of submitted quotations, requests awaiting review, approved requests, and available routes.
- **Searchable Route Catalog:**
  - Real-time search across global shipping lanes by port, city (Chennai, Rotterdam, Singapore, Shanghai), carrier, or route ID.
  - Transit days, distance in nautical miles, transshipment counts, and indicative rate per 40ft container.
  - 1-click **"Request this route"** button.
- **Quotation Requests & Tracking:**
  - Search customer quotation requests by Quote ID, cargo type, route, day, or date.
  - Filter quotations by status.
  - Download a quotation PDF after submitting a request or from any quotation in the request list.
  - **Track Route & ETA:** See the shipment milestone last reported by AMFO, estimated transit duration, and arrival ETA. Shipment milestones are manually updated by an administrator; carrier tracking is not connected yet.

### 3. 💵 View Pricing and Margin Breakdown

Open **View pricing and margin breakdown** on a route card or quotation detail to see how the estimate is built. Prices are in USD per 40ft container unless marked as a total.

#### How route charges are assigned

AMFO matches the selected route's `route_id` across two datasets:

- `backend\app\agents\data\routes.csv` supplies the route's `base_freight_usd`.
- `backend\app\agents\data\pricing.csv` supplies that route's `fuel_surcharge_usd`, `port_charge_usd`, `risk_surcharge_usd`, `demand_factor`, and `target_margin_percent`.

The surcharge amounts and margin percentage are configured per route in `pricing.csv`. Each pricing row must use the same `route_id` as a route row; routes without a matching pricing row cannot be quoted.

#### Calculation

1. **Operating cost per container** = base freight + fuel surcharge + port charge + risk surcharge.
2. **Demand-adjusted cost per container** = operating cost × demand factor. A factor above `1.00` increases the cost; a factor below `1.00` decreases it.
3. **Selling price per container** = demand-adjusted cost ÷ (1 − target margin as a decimal).
4. **Profit per container** = selling price − demand-adjusted cost.
5. **Actual margin** = profit per container ÷ selling price per container × 100.
6. **Totals** = the corresponding per-container cost or selling price × number of containers. Total profit is total quotation − total cost.

The target margin is a share of the selling price, not a markup percentage on cost. For example, a 15% target margin uses `cost / 0.85` to calculate the selling price. Values are rounded to two decimal places for display and quotation totals.

#### Example: route R001, one container

The route data has base freight of **$1,850.00**. Its pricing row assigns fuel **$100.00**, port **$75.00**, risk **$50.00**, demand factor **1.00**, and target margin **15%**:

| Breakdown item | Calculation | Amount |
| :--- | :--- | ---: |
| Base freight | Route data | $1,850.00 |
| Fuel surcharge | Pricing data | $100.00 |
| Port charge | Pricing data | $75.00 |
| Risk surcharge | Pricing data | $50.00 |
| Operating cost | $1,850 + $100 + $75 + $50 | $2,075.00 |
| Demand-adjusted cost | $2,075 × 1.00 | $2,075.00 |
| Selling price | $2,075 ÷ (1 − 0.15) | $2,441.18 |
| Profit | $2,441.18 − $2,075.00 | $366.18 |
| Final quotation | One container × $2,441.18 | $2,441.18 |
  
The breakdown shows cost, target and actual margin, selling price, and final quotation to customers. Per-container and total profit are shown only to administrators.

--- 

## 🛠️ API Endpoints Summary

### Authentication (`/api/auth`)
- `POST /api/auth/login` — Sign in (session cookie based).
- `POST /api/auth/register` — Public customer registration.
- `GET /api/auth/me` — Retrieve signed-in user profile & role.
- `POST /api/auth/logout` — End active session.
- `POST /api/auth/forgot-password` — Reset a password with the account email, current password, and a CAPTCHA.

### Routes & Quotations
- `GET /api/routes` — List all maritime trade lanes.
- `POST /api/routes/analyze` — AI agent route analysis.
- `GET /api/quotations` — List current customer's quotation requests.
- `POST /api/quotations` — Submit a new freight quotation request.

### Administrator Controls (`/api/admin`)
- `GET /api/admin/quotations` — View all quotations across the entire platform.
- `PATCH /api/admin/quotations/{id}/status` — Verify and update quote status (*Approved, Verified, In Review, Pending, Rejected*).
- `PATCH /api/admin/quotations/{id}/shipment-status` — Manually update shipment progress (*Not booked, Booked, Departed origin, In transit, Arrived at destination port, Delivered*).
- `GET /api/admin/users` — List all user accounts with quotation statistics.
- `POST /api/admin/users` — Provision a new customer account.
- `GET /api/admin/users/{user_id}/quotations` — Get all quotations for a specific customer.
- `DELETE /api/admin/users/{user_id}` — Remove a customer account.

---

## 📂 Project Directory Structure

```
D:\AMFO\
├── backend\
│   ├── app\
│   │   ├── agents\             # Maritime routing and intelligence dataset
│   │   ├── auth.py             # SQLite user management, sessions, password hashing
│   │   └── models.py           # Pydantic schemas
│   ├── data\
│   │   └── users.sqlite3       # Persistent SQLite database (users & quotations)
│   ├── tests\                  # Backend automated unit tests
│   ├── main.py                 # FastAPI application
│   └── requirements.txt        # Python dependencies
├── frontend\
│   ├── src\
│   │   ├── App.jsx             # React application (Login, Admin Panel, Customer Portal)
│   │   ├── App.css             # Unified styling and animations
│   │   └── main.jsx
│   └── package.json
├── start_servers.bat           # 1-Click launcher for Windows
└── README.md                   # Complete system documentation
```
