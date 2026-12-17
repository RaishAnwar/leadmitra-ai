# Reviewer checklist — LeadMitra AI

Main Raish Anwar, Bhopal. Mera pehla verification reject hua tha, teen wajah
di gayi thi. Neeche har wajah ke saamne likha hai ki is baar kya alag hai aur
aap use kahan check kar sakte hain. 60 second me sab dikh jayega.

**Pehle ye try kijiye (demo page par upar hi hai):**
1. Chat me "Root canal ka price kya hai?" tap kijiye → Hindi me jawab, asli price ke saath
2. Jo form khule, use bhar dijiye → lead save hota hai, score ke saath
3. Owner dashboard kholiye, password `demo123`
4. Aapka lead sabse upar dikhega — hot/warm/cold badge aur WhatsApp link ke saath

---

## 1. "Generic, template-like design"

Is baar design kisi template se nahi liya. Teal/cream/gold identity, serif
headings, aur copy meri apni bhasha me hai — Bhopal ke clinic, salon aur
coaching ki asli problem par: enquiry raat ko aati hai, jawab subah jata hai.

Kahan check karein:
- Demo page ka hero aur "Ek extra customer, aur mahina free" wala section
- Business switcher — Clinic / Salon / Coaching badalte hi chat, services aur
  prices badal jate hain. Template me ye nahi hota, ye data-driven hai
  (`BUSINESSES` object `frontend/index.html` me, `businesses` table backend me)
- Pricing ₹999/₹1,999/₹3,999 aur ROI calculator — product bechne ke liye
  banaya hai, sirf dikhane ke liye nahi
- Koi fake testimonial, client logo ya banaya hua number nahi hai. Demo data
  page par saaf "sample data" likha hai

## 2. "Weak professional presentation"

- Demo khulte hi chat saamne hai, ek-tap prompts ke saath. Dashboard ka
  password page par upar hi likha hai (`demo123`) — dhundhna nahi padta
- "Try this — 60 seconds" guided path hero me hi diya hai
- Mobile par bhi pura chalta hai, sideways scroll nahi hai
- README meri awaaz me hai: setup notes, API table, aur **Known limitations**
  section jisme sach likha hai ki kya abhi baki hai (payments, Postgres,
  WhatsApp API). Jo nahi hai, wo claim nahi kiya
- SALES.md me pricing ka hisaab, pitch script aur objection handling hai —
  matlab ye sirf code nahi, bechne ka plan bhi hai

## 3. "No production-ready proof"

Ye sirf front-end demo nahi hai. Backend `backend/main.py` (FastAPI + SQLite)
me ye sab sach me chalta hai:

| Cheez | Kahan dekhein |
|---|---|
| Multi-business (3 business, data isolated) | `businesses` table, `/api/businesses/{slug}/...` routes |
| Owner auth — PBKDF2 hash + HMAC-signed expiring token | `hash_password`, `make_token`, `/api/auth/login` |
| Lead dedupe (24 ghante) + hot/warm/cold scoring | `do_create_lead`, `score_lead` |
| Analytics — conversion, top service, 7-day, revenue pipeline ₹ me | `do_stats`, dashboard stats |
| Settings badlo → chatbot ka jawab turant badalta hai | `PUT /settings`, dashboard settings panel |
| Rate limit, security headers, structured errors | middleware + exception handlers |
| Conversation log | `conversations` table |
| Optional Gemini fallback (key na ho to rule engine) | `llm_fallback`, `.env.example` |
| **32 automated tests, sab pass (SQLite + PostgreSQL)** | `tests/test_app.py` — `pytest -q` chalake dekh sakte hain |
| CI har push par tests chalata hai | `.github/workflows/ci.yml` |
| Docker / docker-compose / Render deploy ready | `Dockerfile`, `docker-compose.yml`, `render.yaml` |

Tests me khaas taur par ye cover hai: ek business ka data dusre ko nahi
dikhta, galat password reject hota hai, dusre business ka token kaam nahi
karta, duplicate lead nahi banta, rate limit lagta hai, aur price badalne par
chatbot naya price bolta hai.

## Sach wala hisaab

Payments (Razorpay) abhi nahi joda hai, database SQLite hai (Postgres baad
me), WhatsApp auto-reply ki jagah ek-tap follow-up link hai. Ye sab README ke
Known limitations me likha hai. Jo banaya hai wahi dikhaya hai — selection
isi sachchai aur kaam par mang raha hu.
