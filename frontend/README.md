# AMFO frontend

The React and Vite frontend provides the public sign-in and registration page, customer portal, and administrator portal.

## Run locally

From `frontend`:

```powershell
npm install
npm run dev
```

The frontend connects to `http://127.0.0.1:8000` by default. Set `VITE_API_BASE_URL` when the backend is hosted elsewhere.

## Notifications and support

Both portals have an account-specific notification center backed by the backend API. Notifications refresh every 10 seconds and include customer quotation requests, quotation and shipment status changes, and route pricing updates.

The public sign-in page and customer portal provide a customer-support email link to `amfosupport@gmail.com`. Verify that this mailbox is configured and monitored before using the site for customer support. The link opens the customer's mail application; it does not create an in-portal support ticket or admin notification.

Run `npm run build` to create the production bundle, and `npm run lint` to check the frontend.
