# AMFO frontend

The React and Vite frontend provides the public sign-in and registration page, customer portal, and administrator portal.

## Run locally

From `frontend`:

```powershell
npm install
npm run dev
```

The frontend connects to `http://127.0.0.1:8000` by default. Set `VITE_API_BASE_URL` when the backend is hosted elsewhere.

## Route maps

The customer route finder, shipment tracking modal, and administrator route catalog show interactive maps using Leaflet and Esri World Street Map tiles, with Esri and OpenStreetMap attribution. Route lines use the 20 km Eurostat MARNET maritime network through `searoute-ts`, rather than straight great-circle paths that can cross land. Port coordinates remain approximate city/port locations maintained in `src/RouteMap.jsx`; line endpoints snap to network vertices and may not meet the approximate markers exactly. Corridors are illustrative, not navigation data, exact carrier tracks, or live vessel positions. A corridor is omitted with a visible notice if the maritime network cannot route it; no straight-line fallback is drawn. The administrator overview shows mapped port markers without route lines by default; click a port or search the route catalog to display up to 12 connections at a time. Customers can see their own shipment routes and status milestones; administrators can open tracking for any quotation. Shipment statuses are manually updated by AMFO, not supplied by live vessel GPS. The map requires an internet connection for tiles. Route network attribution: Eurostat MARNET; the dataset is provided under EUPL-1.2.

## Supporting documents

Customers manually choose optional supporting document types while submitting a quotation: Commercial Invoice, Packing List, Certificate of Origin, or Other Supporting Document. The quotation form also accepts an optional 6–10 digit HS code. The app only checks its format and marks it as pending admin verification; it does not determine tariff classification or customs clearance.

PDF, PNG, and JPEG files up to 10 MB are accepted and stored privately with the quotation. Live Tracking is read-only for these documents and shows their verification status. Administrators review uploads in **Customs Documents**, can open or download each file, and approve or reject it with a comment. A rejection comment is required; the customer sees review status and feedback. Customer and admin access is authenticated and ownership-checked.

In the quotation verification view, admins assign a separate customs status (Valid, Warning, or Restricted) after reviewing every uploaded document. Warning and Restricted require an explanatory customer-visible note. Customers see the status in Live Tracking and quotation PDFs. Customs status is independent of quotation approval and is not final customs clearance.

After an administrator approves or verifies a quotation, its customer can submit one rating and comment from that quotation in **Live Tracking**. Administrators can see the quotation-specific response in the quotation **Verify** view; this is separate from general stakeholder feedback.

Customers can recheck all quotations that are still **Not booked**. Changed price or weather creates a saved revision that must be reviewed and resubmitted before booking. Booked, in-transit, and delivered quotations keep their original price/weather; shipment stages cannot be moved backwards.

## Quotation PDFs

Quotation downloads use a branded layout with the customer, route, shipment details, saved pricing totals, route recommendation, and weather assessment. Additional charges include the demand adjustment and are totaled across all containers in both the customer price summary and PDF. The document remains a quotation (not an invoice); totals come from the backend. The supplied AMFO logo appears on every page, while the supplied signature and seal appear only when the quotation record is approved, labeled **AMFO Administration** rather than with the founder title. Pending and rejected quotations are clearly labeled and are never shown as signed.

## Notifications and support

Both portals have an account-specific notification center backed by the backend API. Notifications refresh every 10 seconds and include customer quotation requests, quotation and shipment status changes, and route pricing updates.

The public sign-in page and customer portal provide a customer-support email link to `amfosupport@gmail.com`. Verify that this mailbox is configured and monitored before using the site for customer support. The link opens the customer's mail application; it does not create an in-portal support ticket or admin notification.

Run `npm run build` to create the production bundle, and `npm run lint` to check the frontend.
