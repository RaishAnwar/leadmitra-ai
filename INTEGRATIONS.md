# LeadMitra integrations — what works, what is scoped

## Working today (verified)
- **Website embed widget** (`/widget.js`): one script snippet, shadow-DOM
  isolation from host CSS, mobile panel, chat + callback capture.
  Test page: `/widget-test` (deliberately conflicting host CSS).
  WordPress: the same snippet goes in a Custom HTML block or theme
  footer. A local WordPress install was not available in the build
  environment, so WordPress itself is untested; the widget was tested
  on a WordPress-like host page with conflicting theme CSS.
- **CSV export** from the owner dashboard.
- **Manual follow-up drafts**: call/text draft plus one-tap WhatsApp
  link. The owner reviews and sends. This is not automated WhatsApp
  messaging; auto-replies would need the WhatsApp Business API.
- **Outbound lead webhook** (off by default): set
  `LEADMITRA_WEBHOOK_URL` and optionally `LEADMITRA_WEBHOOK_SECRET`.
  On lead create/update LeadMitra POSTs JSON
  (`event`, `business`, `lead_id`, `name`, `phone`, `service`,
  `message`, `status`, `score`, `score_label`, `currency`) with an
  `X-LeadMitra-Signature: sha256=...` HMAC header when a secret is set.
  This feeds n8n, Make and Zapier webhook triggers, and from there
  Google Sheets, email or a CRM. Delivery failures are logged and
  never block lead capture. No retry queue yet.

## Scoped per client (not built-in, do not claim otherwise)
- Direct Google Sheets sync, email notifications, CRM sync
  (HubSpot, Zoho, etc.): usually done through the webhook above or a
  small scoped build after discovery.
- Booking/calendar confirmation: LeadMitra captures callback
  requests; it does not confirm appointments. Calendar integration is
  a separate scoped project.
- WhatsApp Business API auto-replies: future work, needs the client's
  WhatsApp Business account and template approval.
- Payments: not handled. Estimated pipeline values come from service
  prices, not collected money.
