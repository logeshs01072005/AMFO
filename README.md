# AMFO

AMFO is a maritime freight quotation and operations platform. It provides customer and administrator portals for route search, freight quotations, pricing management, account management, and shipment milestone tracking.

## Contents

- [Requirements](#requirements)
- [First-time setup](#first-time-setup)
- [Start AMFO](#start-amfo)
- [Gmail password recovery setup](#gmail-password-recovery-setup)
- [Using the application](#using-the-application)
- [Pricing calculation](#pricing-calculation)
- [API overview](#api-overview)
- [Data and security](#data-and-security)
- [Troubleshooting](#troubleshooting)
- [Tests](#tests)
- [Project structure](#project-structure)

## Requirements

- Windows 10 or later
- Python 3.10 or later
- Node.js and npm compatible with the Vite version in `frontend/package.json`
- A Supabase project for authentication
- A Gmail account and Google App Password if password recovery is required

## First-time setup

### 1. Install the project dependencies

Open PowerShell in the project folder and run:

```powershell
cd D:\AMFO\backend
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt

cd ..\frontend
npm install
```

### 2. Configure the administrator and Supabase

Start AMFO using [Start AMFO](#start-amfo). On the first backend launch, the setup script prompts for:

- An administrator password of at least 12 characters. The administrator email is `admin@port.com`.
- Your Supabase project URL, publishable key, and secret key.

The script saves these settings encrypted for the current Windows account in `%LOCALAPPDATA%\AMFO\startup-credentials.json`. Later launches reuse the saved values. Do not share or commit this file. To enter a different Supabase project or administrator password, remove that file and start AMFO again; the setup prompts will appear again.

### 3. Configure Gmail (optional)

Gmail is only needed for email-based password recovery. Follow [Gmail password recovery setup](#gmail-password-recovery-setup).

## Start AMFO

After installing dependencies, double-click `start_servers.bat` in the project folder. Two console windows start the backend and frontend.

Open the website in a browser:

- Frontend: [http://127.0.0.1:5173](http://127.0.0.1:5173)
- Backend: [http://127.0.0.1:8000](http://127.0.0.1:8000)

Keep both server windows open while using the application. Close them to stop the servers. The backend listens on the local computer; this launcher is intended for local development, not direct public deployment.

### Run the backend and frontend separately

Open two PowerShell windows from the project folder. In the first window, run the backend launcher. On first run, it prompts you to configure the administrator and Supabase settings; later it reuses the saved settings. The launcher then runs Uvicorn for you.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File D:\AMFO\backend\start_backend.ps1
```

The Uvicorn command used by the launcher is:

```powershell
.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

To run that command directly, first open PowerShell in `D:\AMFO\backend` and make sure the required administrator and Supabase environment variables are already set. Otherwise, use `start_backend.ps1` above so it loads the saved settings.

In the second window, start the frontend:

```powershell
cd D:\AMFO\frontend
npm run dev
```

Keep both windows open while using AMFO. Then open [http://127.0.0.1:5173](http://127.0.0.1:5173) in your browser. Alternatively, double-click `start_servers.bat` to start both services together.

## Gmail password recovery setup

The recovery flow lets an account holder request an email code and set a new password in the website. Password resets do not require terminal commands.

### Create the local environment file

1. In File Explorer, open the `backend` folder.
2. Copy `.env.example` and rename the copy to `.env`.
3. If Windows hides file extensions, make sure the filename is `.env`, not `.env.txt`.
4. Open `.env` and replace the example values:

   ```dotenv
   GMAIL_USER=your-gmail-address@gmail.com
   GMAIL_APP_PASSWORD=your-google-app-password
   ```

Use the Gmail address that will send recovery messages. `GMAIL_APP_PASSWORD` must be a Google App Password for that account, not its normal Gmail password. Google requires 2-Step Verification to create an App Password. Recipients can use any email provider.

Keep `backend\.env` private. It is ignored by Git; never paste its contents into chat or commit it. The checked-in `.env.example` contains placeholders only.

### Run a password reset

1. Start AMFO and open the login page.
2. Select **Forgot password** and enter the email address on the account.
3. Enter the six-digit code sent to that email, choose a new password, and confirm it.
4. Return to sign in with the new password.

The code expires after five minutes. A new code can be requested once per minute, and three incorrect code attempts invalidate the code. Codes are kept in backend memory, so restarting the backend invalidates any outstanding code. The app returns a generic response for unknown addresses to avoid revealing which emails have accounts.

The new password must be at least eight characters and no more than 72 UTF-8 bytes. Successful resets update the existing local account and, when Supabase is configured, its Supabase password. Existing users and quotation data are not recreated or removed.

## Using the application

### Customer portal

Customers can register from the login page or sign in to:

- Browse and search available maritime routes.
- Review estimated transit days, distance, transshipments, and route pricing.
- Submit and review quotation requests.
- Download quotation PDFs.
- View shipment milestones and estimated arrival information reported by AMFO.
- Update their profile details.

Shipment milestones are entered by an administrator; live carrier tracking is not connected.

### Administrator portal

The administrator signs in using the email `admin@port.com` and the password configured during first-time setup. The administrator can:

- View and manage customer accounts and quotations.
- Create customer accounts and delete customer accounts.
- Add, edit, or remove routes and pricing records.
- Update quotation statuses and shipment milestones.
- Review quotation pricing and profit details.
- Download quotation PDFs.

There are no default administrator credentials. The administrator password is set locally during initial setup.

## Pricing calculation

Prices are in USD per 40-foot container unless stated otherwise. AMFO matches records by `route_id` across:

- `backend\app\agents\data\routes.csv`: route details and `base_freight_usd`.
- `backend\app\agents\data\pricing.csv`: fuel, port and risk surcharges, demand factor, and target margin.

Each route needs a matching pricing record to be available for new quotations. The calculation is:

1. **Operating cost per container** = base freight + fuel surcharge + port charge + risk surcharge.
2. **Demand-adjusted cost** = operating cost × demand factor.
3. **Selling price per container** = demand-adjusted cost ÷ (1 − target margin).
4. **Profit per container** = selling price − demand-adjusted cost.
5. **Actual margin** = profit ÷ selling price × 100.
6. **Totals** = the per-container amount × number of containers.

The target margin is a portion of the selling price, not a markup on cost. For example, a 15% target margin calculates the selling price as `cost / 0.85`. Customer views show pricing and margin details; profit values are reserved for administrators.

Administrators can edit route and pricing records in the application. Changes are validated, saved to the CSV files, and used for subsequent route listings and quotations. A route referenced by an existing quotation cannot be deleted.

## API overview

The API is served locally at `http://127.0.0.1:8000`. Authentication uses a session cookie.

### Authentication (`/api/auth`)

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/auth/captcha` | Issue a one-use CAPTCHA challenge. |
| `POST` | `/api/auth/login` | Sign in. |
| `POST` | `/api/auth/register` | Register a customer account. |
| `GET` | `/api/auth/me` | Get the signed-in account. |
| `PATCH` | `/api/auth/profile` | Update the signed-in profile. |
| `POST` | `/api/auth/logout` | End the current session. |
| `POST` | `/api/auth/forgot-password` | Request a password-reset email code. |
| `POST` | `/api/auth/reset-password` | Verify a code and set a new password. |

Password recovery request bodies:

```json
{ "email": "person@example.com" }
```

```json
{
  "email": "person@example.com",
  "otp": "123456",
  "new_password": "a-new-password"
}
```

### Routes and quotations

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/routes` | List routes and available pricing. |
| `POST` | `/api/routes/analyze` | Analyze a route request. |
| `GET` | `/api/quotations` | List the signed-in customer's quotations. |
| `POST` | `/api/quotations` | Create a quotation for a selected route. |
| `POST` | `/api/quotations/generate` | Select a route and generate a quotation. |

### Administrator (`/api/admin`)

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/admin/quotations` | List platform quotations. |
| `PATCH` | `/api/admin/quotations/{quote_id}/status` | Update a quotation's review status. |
| `PATCH` | `/api/admin/quotations/{quote_id}/shipment-status` | Update shipment progress. |
| `GET` | `/api/admin/users` | List customer accounts. |
| `POST` | `/api/admin/users` | Create a customer account. |
| `GET` | `/api/admin/users/{user_id}/quotations` | List a customer's quotations. |
| `DELETE` | `/api/admin/users/{user_id}` | Delete a customer account. |
| `POST` | `/api/admin/routes` | Add a route. |
| `PUT` | `/api/admin/routes/{route_id}` | Edit a route. |
| `DELETE` | `/api/admin/routes/{route_id}` | Delete a route not referenced by quotations. |
| `GET` | `/api/admin/pricing` | List pricing records. |
| `POST` | `/api/admin/pricing` | Add a pricing record. |
| `PUT` | `/api/admin/pricing/{pricing_id}` | Edit a pricing record. |
| `DELETE` | `/api/admin/pricing/{pricing_id}` | Delete a pricing record. |

The API allows frontend origins `http://localhost:5173`, `http://localhost:3000`, and `http://127.0.0.1:5173` by default. Set `CORS_ORIGINS` to a comma-separated list to override them.

## Data and security

- Local account profiles and quotations are stored in `backend\data\users.sqlite3`.
- Route and pricing catalogues are stored in CSV files under `backend\app\agents\data\`.
- Existing password hashes remain supported; passwords set through recovery are hashed with bcrypt.
- Supabase is used for authentication and password synchronization when configured.
- The launcher stores administrator and Supabase settings encrypted for the current Windows account.
- `.env`, virtual environments, frontend dependencies, and build output are excluded from Git.
- Do not commit credentials, private environment files, or local database files.

## Troubleshooting

### The website cannot connect to the backend

- Confirm both server windows are open and running.
- Re-run `start_servers.bat` if a server window was closed.
- Open the frontend at `http://127.0.0.1:5173`.

### Password recovery says Gmail is not configured

- Confirm the file is named `backend\.env`, not `.env.txt`.
- Check that both `GMAIL_USER` and `GMAIL_APP_PASSWORD` have actual values, not the example placeholders.
- Restart AMFO after changing `.env` so the backend reloads it.

### The reset email does not arrive

- Check the recipient's Spam or Junk folder.
- Confirm `GMAIL_USER` is the Gmail account that created the App Password.
- Confirm the App Password is current and belongs to an account with 2-Step Verification enabled. Do not use the normal Gmail password.
- If an App Password may have been exposed, revoke it in Google Account settings and create a replacement.
- Do not share credentials when requesting help; provide only the error text with secrets removed.

### The reset code is rejected

- Request another code and use the newest message; codes expire after five minutes.
- Wait 60 seconds between code requests.
- After three incorrect attempts, request a fresh code.
- A backend restart invalidates previously issued codes.

## Tests

Run the backend tests from PowerShell:

```powershell
cd D:\AMFO\backend
.\venv\Scripts\python.exe -m unittest discover -s tests
```

Run the frontend lint and production build:

```powershell
cd D:\AMFO\frontend
npm run lint
npm run build
```

## Project structure

```text
AMFO/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   │   └── data/           # Route and pricing CSV files
│   │   ├── auth.py             # Local accounts, sessions, password recovery
│   │   ├── models.py           # API request and response schemas
│   │   └── supabase_auth.py    # Supabase authentication integration
│   ├── data/
│   │   └── users.sqlite3       # Local account and quotation data
│   ├── tests/                  # Backend tests
│   ├── .env.example            # Gmail configuration template
│   ├── main.py                 # FastAPI application and API routes
│   ├── requirements.txt        # Python dependencies
│   └── start_backend.ps1       # Windows backend launcher
├── frontend/
│   ├── src/
│   │   ├── App.jsx             # Login and application portals
│   │   ├── ForgotPassword.jsx  # Password recovery interface
│   │   └── App.css             # Application styling
│   └── package.json
├── start_servers.bat           # Start backend and frontend
└── README.md
```
