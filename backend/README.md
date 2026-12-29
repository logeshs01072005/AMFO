# AMFO backend setup

## Local development

Run `start_servers.bat` from the project root. On first startup, the backend asks for the admin password and Supabase project settings. It stores them encrypted for the current Windows account under `%LOCALAPPDATA%\AMFO\startup-credentials.json`; later launches reuse them. The admin email is `admin@port.com`. Older saved settings are upgraded on startup while preserving the admin and Supabase credentials. Do not share the Supabase Secret key or commit the encrypted credentials file.

Self-service password recovery sends a six-digit OTP through Gmail SMTP. Copy `.env.example` to `.env`, set `GMAIL_USER` to the Gmail sender address, and set `GMAIL_APP_PASSWORD` to a Google App Password (requires Google 2-Step Verification). Keep `.env` private; it is ignored by Git. Users verify the emailed code before choosing a new password, and do not need terminal access. Codes expire after five minutes, resend is limited to once per minute, and three invalid codes expire the challenge. Successful resets update the existing local account and its Supabase password without recreating or deleting users. Unknown email addresses receive a generic response.

The backend uses Supabase Auth for password verification and user creation. Existing users and admin accounts stored locally are migrated to Supabase on successful legacy sign-in. Local profile and quotation data remains in `backend\data\users.sqlite3`. User roles and profiles continue to be served by the backend. Phone numbers remain optional profile contact information and are not used for authentication or recovery.

To re-enter Supabase settings, remove `%LOCALAPPDATA%\AMFO\startup-credentials.json` and run the launcher again. The frontend can still be started separately:

```powershell
cd D:\AMFO\frontend
npm run dev
```

Sign in on the Vite page with the configured admin email and password. There are no default admin credentials or public admin registration. Login and customer-account creation use a local, one-use math CAPTCHA challenge that expires after five minutes. Regular customers can create accounts from the login screen, and signed-in admins can also create customer accounts from the dashboard. Account creation captures optional organization, phone, country, state/province, street address, and postal code details; users can edit their profile details from either dashboard. Designation is managed from profile editing rather than account creation. Admins can permanently delete a customer account and its quotations from **Customer Details**.

The frontend uses `http://127.0.0.1:8000` by default. Open the frontend at `http://127.0.0.1:5173` so the browser sends its session cookie to the API. Set `VITE_API_BASE_URL` when the API is hosted elsewhere.

## Route data

The API reads `app\agents\data\routes.csv`. Its required columns are `route_id`, `origin`, `destination`, `distance_nm`, `transit_days`, `transshipments`, `route_type`, and `base_freight_usd`. Administrators can add, edit, and delete routes from the **Routes** section; changes are validated and saved atomically to the CSV file and appear in customer route listings immediately. External CSV edits are detected and reloaded by the backend without a restart. Customer route cards show the estimated selling price and expandable cost, surcharge, demand, and margin details; profit amounts are reserved for the admin portal. Routes without a matching pricing row are marked unavailable for quotation. Route IDs are restricted to letters, numbers, underscores, and hyphens, and route text that begins with spreadsheet-formula characters is rejected. Routes referenced by existing quotations cannot be deleted. Optional columns such as `origin_port`, `destination_port`, `carrier`, `service_frequency`, `via_ports`, `container_types`, `cargo_types`, `estimated_co2_kg_per_container`, and `schedule_reliability_pct` are preserved when present; unavailable details are left unspecified. Use **Refresh** in either portal to reload the latest routes and account data.

The API reads `app\agents\data\pricing.csv`. Administrators can add, edit, and delete its records from **Pricing Management**. Changes are validated and saved atomically, then used immediately for route prices and future quotations. Each route can have at most one pricing record; deleting a record makes that route unavailable for new quotations until pricing is added again. Pricing IDs and route IDs may contain only letters, numbers, underscores, and hyphens.

## Quotation generation

`POST /api/quotations` prices the customer's selected route before saving the quotation. `POST /api/quotations/generate` first selects a route, then uses the same pricing flow. Both apply the matching row in `app\agents\data\pricing.csv`, calculate operating and demand-adjusted costs, and apply the target margin to produce the selling price. Customer responses include the cost and margin breakdown and final quotation, but omit per-container and total profit amounts; admins see profit per quotation in the quotations table and details, plus total quoted profit on the admin dashboard. A new quotation is rejected if the selected route has no pricing row instead of silently using base freight. Older quotations without pricing data remain visible with pricing marked unavailable.

Quotation submissions may include a manually supplied HS code (6–10 digits). It is stored with the quotation and shown to the customer and administrator as pending verification. Format validation does not confirm the tariff classification; the customer or administrator must verify the code with an official tariff source or customs broker.

Predefined cargo selection uses `app\agents\data\restricted cargo.csv`, with `cargo_name`, `restriction_type`, `status`, and `reason` columns. Catalog cargo marked `ALLOWED` can be quoted; `PENDING` cargo is flagged for administrator verification; `RESTRICTED` cargo is blocked. Manual cargo names use a separate shared database catalog and are never classified from a name match. New manual cargo starts as `UNKNOWN` / `AWAITING_ADMIN_REVIEW` and appears in the shared manual-cargo dropdown for all users. Administrators can approve cargo as allowed, request more information, or reject it; customers can update and resubmit requests that need more information. An approved and allowed classification applies globally. Manual submissions and review history are stored in SQLite; the CSV remains the seed for predefined cargo.

Authenticated customers use `GET /api/cargo-types`, which returns both `cargo_types` (the predefined CSV entries) and `manual_cargo_types` (the shared database catalog); `GET /api/cargo-verifications`, `POST /api/cargo-verifications`, and `PUT /api/cargo-verifications/{request_id}/resubmit` manage customer requests. Administrators review the queue with `GET /api/admin/cargo-verifications` and `PATCH /api/admin/cargo-verifications/{request_id}`. Manual quotations are accepted only for cargo globally approved as `ALLOWED`; a customer-specific request ID is not required once approved.

Administrators assign a separate customs status using `PATCH /api/admin/quotations/{quote_id}/customs-status`: `VALID`, `WARNING`, or `RESTRICTED`. Every uploaded document must be reviewed first; Warning and Restricted require an explanatory comment. The status and comment are shown to the customer and kept separate from the quotation lifecycle status. This preliminary review is not customs clearance.

Price and weather rechecks apply only while shipment status is **Not booked**. If current conditions change, the original and updated terms are saved as a revision and customer review/resubmission is required before booking. Booking is allowed only for an approved quotation whose price and weather still match current conditions. **Booked** and later shipment records keep their saved quotation values and cannot be rechecked or moved back to an earlier shipment stage.

Administrators creating a quotation can select any active account, including their own admin account. The quotation is associated with that account and appears in that account's quotation list when they sign in.

After an administrator approves or verifies a quotation, its customer can submit one 1–5 rating and comment using `POST /api/quotations/{quote_id}/feedback`; customers can retrieve their own response with `GET /api/quotations/{quote_id}/feedback`. Administrators can view the response with `GET /api/admin/quotations/{quote_id}/feedback`. Feedback is tied to that quotation and removed if the quotation or customer account is deleted. This per-quotation review is separate from general stakeholder feedback.

## Weather management

The API reads `app\agents\data\weather.csv`. Administrators can add, edit, and search weather records from the **Weather Management** section. Each route can have at most one weather record. Updates are saved atomically and immediately recalculate the weather risk for route assessments and quotations. `GET /api/weather/{route_id}` remains available for direct weather checks and Swagger testing.

## Customs document uploads

Customers must attach a Commercial Invoice and Packing List while submitting a quotation. Certificate of Origin and Other Supporting Document are optional. `POST /api/quotations/{quote_id}/customs-documents` accepts a raw PDF, PNG, or JPEG request body with `X-Document-Type` and URL-encoded `X-File-Name` headers; it streams uploads with a 10 MB limit and checks the filename, MIME type, and file signature. `GET /api/quotations/{quote_id}/customs-documents` returns only the authenticated customer's documents for that quotation. After an administrator rejects a document with a reason, the customer can replace that specific document from the quotation details; the rejected version and replacement remain separately recorded. Files are stored outside static serving in `app\data\customs_uploads`; SQLite stores ownership and review metadata. The directory is Git-ignored. Live Tracking displays submitted document statuses but does not allow uploads.

Customers can also call `GET /api/quotations/{quote_id}/customs-assessment` for an ownership-checked report containing the route ID, cargo classification, HS code, document statuses, and administrator customs status. The customer portal shows concise yes/no document submission indicators and provides the quotation PDF download from the saved report. Refreshing the report fetches current administrator verification.

The quotation verification view also lets administrators set the separate customs status after all uploaded documents have been reviewed. The initial status is Pending Verification; Warning and Restricted require a customer-visible note. Customs status is not a quotation approval or a customs-clearance decision.

The database-backed `CustomsAgent` assesses the latest supporting-document review for one quotation. It reports required documents that are missing, pending, or rejected and is used by the customs-status workflow. It does not read a customs CSV. Cargo restrictions are handled separately by the cargo catalog and verification workflow; HS-code requirements remain an explicit administrator review rather than an automatic decision.

Administrators use `GET /api/admin/quotations/{quote_id}/customs-assessment` to see the database-backed assessment, `GET /api/admin/customs-documents` to review submissions (optionally scoped to a quotation with `?quotation_id={quote_id}`), and `PATCH /api/admin/customs-documents/{document_id}/review` with `{"status":"APPROVED"}` or `{"status":"REJECTED","comment":"..."}`. Rejections require a reason and affect only that document; they do not change the quotation's approval status. The review queue groups documents under their owning customer and quotation. Authenticated downloads use `GET /api/customs-documents/{document_id}/download`; customers can download only their own files, while admins can review all submissions. Review history is retained in SQLite, and the customer is notified of the decision.

## Notifications and customer support

The notification bell is available in both portals. Customer quotation requests notify administrators; quotation-status and shipment-status changes notify the affected customer. Route base-freight changes and pricing additions, edits, or removals notify customer accounts with the affected route and the updated price components, target margin, and estimated selling price when available. Notifications are stored per account in SQLite, polled by the portals, and can be marked read individually or all at once.

Signed-in users can submit a 1–5 rating and a comment from **Feedback** in the customer portal. Feedback is stored in the account SQLite database with the submitter's account and timestamp. Users can view their own submissions; administrators can review all submissions from **Stakeholder Feedback**. Feedback is deleted automatically when its account is deleted.

The public sign-in page and customer portal link to customer support at `amfosupport@gmail.com` using an email link. Confirm that this mailbox is owned, monitored, and configured to receive support requests before presenting it as a live contact channel. The email link opens the customer's mail application; it does not create an in-portal support ticket or admin notification.

## Tests

From `backend`:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests
```
