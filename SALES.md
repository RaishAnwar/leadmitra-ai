> SUPERSEDED 2026-12-23: pricing and positioning in this file are the
> old India-local plan. Current offer: free demo, $49 starter setup for
> one website, larger scopes quoted, international + India clients.
> See README.md and INTEGRATIONS.md.

# LeadMitra AI — Sales Playbook

## Pricing rationale

| Plan | Price | Who | Why this price |
|---|---|---|---|
| Starter | ₹999/mo | Single shop testing the idea | Below the price of one recovered customer in almost every category (one hair spa = ₹999). Zero-risk entry. |
| Growth | ₹1,999/mo | Clinic/salon/coaching with a website | One root canal (₹4,999), one keratin (₹2,999) or one JEE admission covers 1.5–2.5 months. Analytics + embed widget justify the step up. |
| Multi-outlet | ₹3,999/mo | Chains, 2–5 outlets | Still cheaper than one part-time receptionist for one outlet; per-outlet dashboards replace five separate tools. |

The line that works in conversation: **"One extra customer and the
month is free."** Never sell features first — sell the recovered customer, then show
the dashboard as proof.

14-day free trial on every plan. No setup fee while acquiring first customers;
setup help (services, prices, embed) is the onboarding call, and it is also
where trust is built.

## 60-second pitch (local business, in person or WhatsApp)

> "Sir/Ma'am, one question — when an enquiry comes in after 9 PM, when
> does the reply go out? … That is exactly the problem. The customer
> books somewhere else.
>
> I have built an assistant that sits on your website 24 hours a day. A
> customer asks the price in Hindi, the answer comes back in Hindi. It
> takes their name and number into your dashboard and tells you who is
> serious and who is just looking. You only tap once to follow up on
> WhatsApp.
>
> Shall I show you the demo? Two minutes. If you like it, run it free
> for 14 days — one extra customer and it has paid for itself; if not,
> switch it off."

Then: open the live demo on your phone, switch to their business type, type
their most-asked question in Hindi, capture a fake lead, open the dashboard.
**Put the phone in their hand.** When they run the demo themselves, it
sells itself.

## Demo script (what to show, in order)

1. Switch business to their category (clinic/salon/coaching).
2. Type a Hindi price question → Hindi answer with price → callback form opens.
3. Fill the form with a test number → "lead saved".
4. Open dashboard (demo123) → lead at top with HOT badge → stats → pipeline value in ₹.
5. Change a price in settings → ask the assistant again → new price. ("It is all in your hands.")
6. Show embed snippet. ("Adding it to your website is one copy-paste.")
7. ROI calculator with *their* numbers. End on the ₹ figure, not features.

## Objection handling

- **"We already reply on WhatsApp."**
  "Exactly, and this makes that easier — the enquiry is captured here
  first, then reaches you on WhatsApp in one tap, with the number. The
  night-time enquiry no longer disappears by morning."
- **"What if the chatbot quotes a wrong price?"**
  "You enter the prices yourself in settings, and the assistant only
  quotes those — it invents nothing. Change a price and the answer
  changes immediately; let me show you."
- **"My website is old / I have no website."**
  "It works without a website too — you get a link for your Instagram
  bio, Google profile and WhatsApp status. If you have a website, it is
  one line of code."
- **"₹1,999 is too much."**
  "What does one [root canal / bridal booking / admission] bring in? …
  One extra customer and the month is free. That is why the 14-day trial
  exists — customer first, money after."
- **"Let me think about it."**
  "Of course. The trial is free and asks for no card. I will set it up
  today; if 14 days show a result we continue, otherwise we switch it
  off. You lose nothing."
- **"Is my data safe?"**
  "Every business's data is separate, behind a password-protected
  dashboard, and only you see your leads. You can export a CSV and keep
  it with you any time."

## VibeWork reviewer notes (ready for resubmission)

> I am Raish Anwar from Bhopal. My first verification was rejected for three
> reasons — generic template-like design, weak presentation, and no
> production-ready proof. This submission answers all three, and
> REVIEWER.md in the repo maps each point to where you can verify it.
>
> **Not a template:** I built LeadMitra AI around a real local problem —
> clinics, salons and coaching institutes here lose enquiries that arrive at
> night and get answered next morning. The design, copy and pricing
> (₹999/₹1,999/₹3,999 a month, ≈ $12/$24/$48) are mine, in plain
> English, with Hindi support where customers actually speak it. Three demo businesses (dental clinic, salon,
> coaching academy) run from one deployment; switching business changes the
> assistant, services and prices because it is data-driven, not hard-coded
> pages. No fake testimonials, logos or metrics — demo data is labelled
> sample data on the page itself.
>
> **Presentation:** the demo opens with a working chat and one-tap prompts,
> a "Try this — 60 seconds" guided path, and the dashboard password
> (demo123) visible at the top. Ask "Root canal ka price kya hai?" and you
> get a Hindi reply with the clinic's real price; submit the form and your
> lead appears in the dashboard ranked hot/warm/cold with a WhatsApp
> follow-up link. It works on mobile without sideways scroll.
>
> **Production proof:** FastAPI + SQLite backend with multi-business data
> isolation, PBKDF2 password hashing and HMAC-signed expiring tokens, lead
> dedupe within 24 hours, hot/warm/cold scoring, conversation logging, SQL
> analytics with revenue-pipeline estimation in rupees, a settings editor
> that changes chatbot answers live, rate limiting, security headers and
> structured errors. 32 automated tests pass (incl. PostgreSQL end-to-end) (isolation, auth, dedupe,
> scoring, rate limit, settings-to-chat, analytics, CSV, XSS), CI runs them
> on every push, and Docker, docker-compose and Render config are included.
> What is not done yet — payments, Postgres, WhatsApp Business API — is
> written honestly in the README's Known limitations section.

## First-customer plan (Bhopal)

1. List 30 clinics/salons/coaching within 5 km with a website or Instagram bio link.
2. WhatsApp/in-person pitch with the phone demo; offer 14-day free trial + free setup.
3. Target: 3 trials → 1 paying Growth customer (₹1,999/mo) as proof.
4. With the first real customer's permission, take a review + screenshot
   and put it on the landing page (replacing demo numbers with real,
   labelled results).
5. Then raise Starter to ₹1,499 for new signups; keep early customers grandfathered.
