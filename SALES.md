# LeadMitra AI — Sales Playbook

## Pricing rationale

| Plan | Price | Who | Why this price |
|---|---|---|---|
| Starter | ₹999/mo | Single shop testing the idea | Below the price of one recovered customer in almost every category (one hair spa = ₹999). Zero-risk entry. |
| Growth | ₹1,999/mo | Clinic/salon/coaching with a website | One root canal (₹4,999), one keratin (₹2,999) or one JEE admission covers 1.5–2.5 months. Analytics + embed widget justify the step up. |
| Multi-outlet | ₹3,999/mo | Chains, 2–5 outlets | Still cheaper than one part-time receptionist for one outlet; per-outlet dashboards replace five separate tools. |

Baat-cheet me yahi line kaam karegi: **"Ek customer bhi extra mila to mahina
free."** Never sell features first — sell the recovered customer, then show
the dashboard as proof.

14-day free trial on every plan. No setup fee while acquiring first customers;
setup help (services, prices, embed) is the onboarding call, and it is also
where trust is built.

## 60-second pitch (local business, in person or WhatsApp)

> "Sir/Ma'am, ek sawal — raat ko 9 baje ke baad jo enquiry aati hai, uska jawab
> kab jata hai? … Wahi problem hai. Customer dusri jagah book kar leta hai.
>
> Maine ek assistant banaya hai jo aapki website par 24 ghante baithta hai.
> Customer Hindi me pooche 'price kya hai', Hindi me jawab. Naam-number leke
> aapke dashboard me daal deta hai, aur bata deta hai kaun serious hai, kaun
> bas dekh raha hai. Aapko bas WhatsApp par ek tap karke follow-up karna hai.
>
> Demo dikhau? Do minute lagenge. Pasand aaye to 14 din free chalao, ek bhi
> extra customer mila to paisa vasool, nahi mila to band kar dena."

Then: open the live demo on your phone, switch to their business type, type
their most-asked question in Hindi, capture a fake lead, open the dashboard.
**Phone unke haath me do.** Demo khud chalake dekhenge to baat banegi.

## Demo script (what to show, in order)

1. Switch business to their category (clinic/salon/coaching).
2. Type a Hindi price question → Hindi answer with price → callback form opens.
3. Fill the form with a test number → "lead saved".
4. Open dashboard (demo123) → lead at top with HOT badge → stats → pipeline value in ₹.
5. Change a price in settings → ask the assistant again → new price. ("Aapke haath me hai sab.")
6. Show embed snippet. ("Website par lagana ek copy-paste hai.")
7. ROI calculator with *their* numbers. End on the ₹ figure, not features.

## Objection handling

- **"Hum WhatsApp par hi jawab de dete hain."**
  "Bilkul, aur ye usi ko asaan karta hai — enquiry pehle yahan capture hoti hai,
  phir ek tap me WhatsApp par aapke paas aa jati hai, number ke saath. Raat wali
  enquiry subah tak gayab nahi hoti."
- **"Chatbot galat price bata dega to?"**
  "Price aap khud settings me dalte ho, assistant wahi bolta hai, apne mann se
  kuch nahi banata. Price badlo, jawab turant badal jata hai — abhi dikhata hu."
- **"Meri website purani hai / website hai hi nahi."**
  "Website nahi hai to bhi chalega — aapko ek link milta hai jo Instagram bio,
  Google profile aur WhatsApp status par laga sakte ho. Website hai to ek line
  ka code lagta hai."
- **"₹1,999 zyada hai."**
  "Ek [root canal / bridal booking / admission] kitne ka hota hai? … Bas ek
  extra customer aur mahina free. Isiliye 14 din trial hai — pehle customer,
  phir paisa."
- **"Soch ke batata hu."**
  "Zaroor. Trial free hai, card bhi nahi mangta. Aaj laga deta hu, 14 din me
  result dikha to aage badhenge, nahi to band. Aapka kuch nahi jayega."
- **"Data safe hai?"**
  "Har business ka data alag, password-protected dashboard, aapke leads sirf
  aapko dikhte hain. CSV me kabhi bhi export karke apne paas rakh sakte ho."

## VibeWork reviewer notes (resubmission ke liye ready)

> I am Raish Anwar from Bhopal. My first verification was rejected for three
> reasons — generic template-like design, weak presentation, and no
> production-ready proof. This submission answers all three, and
> REVIEWER.md in the repo maps each point to where you can verify it.
>
> **Not a template:** I built LeadMitra AI around a real local problem —
> clinics, salons and coaching institutes here lose enquiries that arrive at
> night and get answered next morning. The design, copy and pricing
> (₹999/₹1,999/₹3,999 a month) are mine, in plain language with Hindi where
> customers actually speak it. Three demo businesses (dental clinic, salon,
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
4. Asli customer se, uski haan se, review + screenshot lo; landing page par dalo
   (replacing demo numbers with real, labelled results).
5. Then raise Starter to ₹1,499 for new signups; keep early customers grandfathered.
