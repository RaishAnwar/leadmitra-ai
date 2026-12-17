# Reviewer checklist — LeadMitra AI

I am Raish Anwar, from Bhopal, India. My first verification was rejected
for three reasons. Below, each reason is mapped to what is different this
time and where you can check it. Sixty seconds is enough to see it all.

**Try this first (it is at the top of the demo page):**
1. Tap "Root canal ka price kya hai?" in the chat (Hindi for "What is the
   price of a root canal?") → a Hindi reply with the real price
2. Fill in the callback form that opens → the lead is saved, with a score
3. Open the owner dashboard, password `demo123`
4. Your lead is at the top — hot/warm/cold badge and a WhatsApp link

---

## 1. "Generic, template-like design"

The design is not taken from a template this time. Teal/cream/gold
identity, serif headings, and copy written around a real problem I saw in
Bhopal clinics, salons and coaching institutes: enquiries arrive at
night, replies go out next morning.

Where to check:
- The hero and the "One extra customer pays for the month" section
- The business switcher — switching Clinic / Salon / Coaching changes the
  chat, services and prices. A template cannot do that; it is data-driven
  (the `BUSINESSES` object in `frontend/index.html`, the `businesses`
  table in the backend)
- Pricing at ₹999/₹1,999/₹3,999 (≈ $12/$24/$48) and an ROI calculator —
  built to sell, not just to show
- No fake testimonials, client logos or invented numbers. Demo data is
  labelled "sample data" on the page itself

## 2. "Weak professional presentation"

- The demo opens with a working chat and one-tap prompts. The dashboard
  password (`demo123`) is written at the top of the page — no hunting
- A "Try this — 60 seconds" guided path sits in the hero
- It works fully on mobile, with no sideways scroll
- The README is in my own voice: setup notes, an API table, and a
  **Known limitations** section that says honestly what is still missing
  (payments, WhatsApp API). Nothing is claimed that does not exist
- SALES.md has the pricing rationale, pitch script and objection
  handling — this is not just code, there is a plan to sell it

## 3. "No production-ready proof"

This is not a front-end demo. The backend (`backend/main.py`, FastAPI +
SQLite/PostgreSQL) really runs all of this:

| What | Where to look |
|---|---|
| Multi-business (3 businesses, data isolated) | `businesses` table, `/api/businesses/{slug}/...` routes |
| Owner auth — PBKDF2 hash + HMAC-signed expiring token | `hash_password`, `make_token`, `/api/auth/login` |
| Lead dedupe (24 hours) + hot/warm/cold scoring | `do_create_lead`, `score_lead` |
| Analytics — conversion, top service, 7-day trend, revenue pipeline | `do_stats`, dashboard stats |
| Change settings → chatbot answers change immediately | `PUT /settings`, dashboard settings panel |
| Rate limiting, security headers, structured errors | middleware + exception handlers |
| Conversation log | `conversations` table |
| Optional Gemini fallback (rule engine without a key) | `llm_fallback`, `.env.example` |
| **32 automated tests, all passing (SQLite + PostgreSQL)** | `tests/test_app.py` — run `pytest -q` |
| CI runs the tests on every push | `.github/workflows/ci.yml` |
| Docker / docker-compose / Render deploy ready | `Dockerfile`, `docker-compose.yml`, `render.yaml` |

The tests specifically cover: one business's data not being visible to
another, wrong passwords being rejected, another business's token not
working, no duplicate leads, rate limiting, and the chatbot quoting the
new price after a settings change.

## The honest account

Payments are not wired up yet, and WhatsApp is a one-tap follow-up link
rather than auto-reply. The demo runs on SQLite; PostgreSQL support is
built in and tested for client deployments. All of this is written in
the README's Known limitations. What I built is what I am showing — I am
asking for selection on this honesty and this work.
