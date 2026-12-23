# LeadMitra AI

I am Raish Anwar. I built this after seeing the same simple problem
again and again, in India and abroad: enquiries at clinics, salons,
tutoring centres and home-service businesses arrive at night, the reply
goes out next morning, and by then the customer has booked somewhere else.

LeadMitra sits on a business website, answers from information the
business has approved (English by default, Hindi supported), captures
callback details, and puts the lead in the owner's dashboard. It
requests a callback, it does not confirm bookings. The owner follows
up by call or text, with a one-tap WhatsApp draft they send themselves.

Stack: Python, FastAPI, SQLite (demo) or PostgreSQL (client deployment),
plain HTML/CSS/JS. No heavy framework, so it runs comfortably on a small
server.

Live demo: https://leadmitra-ai.onrender.com — dashboard password `demo123`.

## Trying the demo

Open the live demo and switch the business at the top — Dental Clinic
(Austin), Salon (Denver), Tutoring (Toronto), Home Services (Pune).
Each has its own services, prices and currency. Try in the chat:

- `Root canal ka price kya hai?` (Hindi for "What is the price of a root
  canal?" — the reply comes back in Hindi)
- `What is the bridal makeup price?` in the salon, `What is the SAT Prep
  fee?` in tutoring, `AC service ka price kya hai?` in home services
- Submit the callback form, then open the dashboard. Password: `demo123`

The demo businesses and leads are sample data, labelled as such on the
page. There is no real customer data in the demo.

## What is in it

- **Multi-business** — several businesses run from one deployment. Each has
  its own slug, services/prices, leads and owner login. One business cannot
  see another's data, and there is a test that verifies this.
- **English chat, Hindi supported** — the reply matches the language the customer
  writes in. Prices and timings come from the owner's settings; the
  assistant never invents a price. That mattered most to me.
- **Lead scoring** — every lead is scored hot, warm or cold. A patient in
  pain who needs an urgent appointment ranks above someone just checking
  prices. The reasons behind the score are shown when you open the lead.
  It is a simple rule, not machine learning, and the dashboard says so.
- **Dedupe** — if the same number enquires again within 24 hours, the
  existing lead is updated instead of a duplicate being created.
- **Dashboard** — pipeline counts, search/filter/sort, score badges, status
  (New → Contacted → Follow-up → Qualified → Converted/Lost), follow-up
  dates with overdue markers, internal notes, lead history, CSV export.
  WhatsApp message templates are ready to edit before sending — nothing
  is ever sent automatically.
- **Analytics** — conversion rate, most-asked service, leads over the last
  7 days, and the estimated value sitting in the pipeline.
- **Settings editor** — when the owner changes a price, the chatbot quotes
  the new price immediately. An older lead's estimated value stays at the
  price from when it arrived; history does not change.
- **Embed widget** — `/widget.js` really works. Copy the snippet from the
  dashboard into any website and a chat button appears. The widget runs in
  its own shadow-DOM box, so the host site's design cannot break it.
  `/widget-test` shows it installed on a pretend customer website.
- **Setup request form** — the demo is free; implementation is paid
  (starter setup $49 for one website). Onboarding is manual and scoped
  first, and the page says so.
  Requests go to a separate table from demo leads and show separately in
  the dashboard.
- **Chat understanding** — abbreviations ("RCT"), everyday Hindi phrasing,
  Devanagari questions, two services asked together, and follow-ups to the
  previous question all work. If a service is not on the list, the
  assistant will not invent a price, and it does not promise discounts,
  slots or payment terms it cannot confirm.
- **Pricing and an ROI calculator** on the landing page — starter setup
  $49 one-time for one website, larger scopes quoted after discovery,
  hosting/maintenance/third-party costs separate. The calculator shows
  its assumptions and is an estimate, not a guarantee.
- **Per-business currency, timezone and date format** — INR, USD, GBP,
  EUR, CAD and AUD; dashboard dates use the business timezone.
- **Lead webhook** — optional signed POST on new leads for n8n, Make,
  Zapier and similar tools. See INTEGRATIONS.md for what works today
  versus what is scoped per client.
- **Optional Gemini fallback** — set `GEMINI_API_KEY` and open-ended
  questions are answered by the LLM. Without a key, the rule engine
  handles everything. A key is never compulsory.

If the backend is unreachable, the page says so honestly — it never
pretends a lead or setup request was saved when it was not.

## Running it

```bash
pip install -r requirements.txt
uvicorn backend.main:app --reload
# open http://127.0.0.1:8000
```

With Docker:

```bash
docker compose up --build
```

`render.yaml` is ready for deployment (connect the repo on Render).

### Deploying for a real client (paid setup)

The demo runs on SQLite, but do not keep client data there — free hosting
disks are wiped on restart. For a client setup:

1. Create a free Postgres database on [Neon](https://neon.tech) or
   [Supabase](https://supabase.com) and copy the connection string
   (the `postgresql://...?sslmode=require` one).
2. In the Render dashboard, set these environment variables:

   | Env var | Value |
   |---|---|
   | `DATABASE_URL` | Neon/Supabase connection string |
   | `LEADMITRA_SECRET` | a long random string (signs tokens) |
   | `ADMIN_PASSWORD` | the owner's private password (not `demo123`) |
   | `LEADMITRA_SETUP_PASSWORD` | private password for viewing setup requests |
   | `GEMINI_API_KEY` | optional, for the LLM fallback |

3. Redeploy. Tables are created and demo businesses seeded on first boot;
   then change the name/services in settings to make it the client's.
   `/api/health` should show `"database": "postgresql"` — that confirms
   the data now lives somewhere permanent.
4. Note: the setup-requests list never opens with the demo password —
   not even on the public demo, because the live form collects real
   phone numbers. Set `LEADMITRA_SETUP_PASSWORD` in the environment
   (including on the demo deployment) to view requests. That is
   deliberate: `demo123` is public.

### Privacy, retention and backups

- Lead and setup forms state why the number is collected (callback /
  setup contact) and ask for consent before submitting.
- Data is kept only for follow-up. There is no automatic deletion yet:
  the owner deletes a lead/setup request on request, and demo data is
  disposable (SQLite on free hosting resets on restart; demo business
  settings auto-reset on startup and 1 hour after a visitor edits them).
- For a client deployment on Postgres, turn on the provider's backups
  (Neon/Supabase free tiers include point-in-time restore windows) and
  export leads to CSV regularly from the dashboard. CSV exports escape
  spreadsheet formula injection.
- Secrets live only in environment variables, never in the repo.

Note: on first run the SQLite file is created automatically and the 3
demo businesses are seeded. To reset the demo database, delete
`leadmitra.db` and run again. On Postgres, resetting means emptying the
database and redeploying — never do that with client data.

## API

| Method | Endpoint | Login | Purpose |
|---|---|---|---|
| GET | `/api/health` | – | status, version, database |
| GET | `/api/businesses` | – | business list + services |
| POST | `/api/businesses/{slug}/chat` | – | chat reply |
| POST | `/api/businesses/{slug}/leads` | – | save lead (dedupe + score) |
| POST | `/api/auth/login` | – | owner login, returns token |
| GET | `/api/businesses/{slug}/leads` | owner | leads, search/filter |
| PATCH | `/api/leads/{id}/status` | owner | change status |
| GET | `/api/businesses/{slug}/stats` | owner | analytics |
| GET | `/api/businesses/{slug}/export.csv` | owner | CSV download |
| PUT | `/api/businesses/{slug}/settings` | owner | change name/timings/prices |
| PATCH | `/api/leads/{id}` | owner | status/notes/follow-up date |
| GET | `/api/leads/{id}` | owner | lead detail + history |
| POST | `/api/setup-enquiries` | – | free setup / demo request |
| GET | `/api/setup-enquiries` | setup password | setup requests list |
| GET | `/widget.js` | – | embed widget script |
| GET | `/widget-test` | – | widget test page |

On security: passwords are hashed with PBKDF2, tokens are HMAC-signed
with expiry, chat and lead endpoints are rate-limited, security headers
are set, and every error comes back in one format —
`{"error": {"code": 404, "message": "..."}}`.

## Tests

```bash
pip install pytest httpx
pytest -q
```

32 tests (31 on SQLite + 1 end-to-end on real PostgreSQL, which runs when
`pgserver` is installed and skips cleanly otherwise): business isolation,
login and wrong password, another business's token being rejected,
dedupe, scoring and its reasons, rate limiting, chat answers changing
when settings change, analytics numbers, CSV, XSS, length limits, service
matching (a "teeth whitening" question never returns the cleaning price),
Hindi/Hinglish/Devanagari questions, context follow-ups, the setup form,
the widget, lead CRM status/notes/follow-up, and older leads keeping
their captured price. CI runs the same tests on every push to GitHub.

## Known limitations (the honest list)

- **No payments yet.** There is a pricing page, but billing is not wired
  up. I will onboard the first customers manually, then add billing.
- **The demo database is SQLite, and on Render's free tier the file is
  not permanent.** Demo leads and setup requests can be lost on
  restart/redeploy. That is why PostgreSQL support is built in: set
  `DATABASE_URL` and the same code runs on Postgres (see the client
  deploy steps above), and that path has been tested against a real
  Postgres. The live demo stays on SQLite because it holds no real
  customer data; setting `DATABASE_URL` is the first step of the first
  paying client's setup. Timestamps are stored in UTC; the dashboard and
  analytics display in India time (Asia/Kolkata).
- **No WhatsApp auto-reply.** Today it is a one-tap follow-up link.
  WhatsApp Business API work comes later; it needs approval and costs
  money.
- **The chat is rule-based.** It is reliable on price, timing and booking
  questions. For anything unusual it either uses the Gemini fallback (if
  a key is set) or asks for a number so the team can call — better than
  making up an answer.
- **Demo data is sample data.** Real customer numbers will only appear on
  the page when a customer agrees to it.

## Contact

GitHub: github.com/raishanwar · Portfolio: raishanwar.github.io/Raish_Portfolio
