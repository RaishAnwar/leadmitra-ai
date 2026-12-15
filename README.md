# LeadMitra AI

Main Raish Anwar, Bhopal se. Ye project maine ek simple problem dekh ke banaya
hai: clinic, salon aur coaching walo ke paas enquiry raat ko aati hai, jawab
subah jata hai, aur tab tak customer dusri jagah book kar chuka hota hai.

LeadMitra website par baithta hai, customer ko Hindi ya English me jawab deta
hai, uska naam-number leke owner ke dashboard me daal deta hai. Owner ko bas
WhatsApp par follow-up karna hota hai.

Stack: Python, FastAPI, SQLite, plain HTML/CSS/JS. Koi heavy framework nahi
rakha, taaki ek chhote server par aaram se chal jaye.

## Demo kaise dekhe

Live demo kholo, upar se business badlo — Dental Clinic, Salon, Coaching —
teeno ke services aur prices alag hain. Chat me ye try karo:

- `Root canal ka price kya hai?` (Hindi me jawab aayega)
- Salon me `Bridal makeup ka price?`, coaching me `JEE ki fees kitni hai?`
- Form bhar ke lead bhejo, phir dashboard kholo. Password: `demo123`

Demo wale business aur leads sample data hain, page par saaf likha bhi hai.
Asli customer ka data isme nahi hai.

## Kya-kya hai isme

- **Multi-business** — ek hi deployment se kai business chalte hain. Har ek ka
  apna slug, apne services/prices, apne leads, apna owner login. Ek ka data
  dusre ko nahi dikhta, iska test bhi likha hai.
- **Hindi + English chat** — customer jis bhasha me pooche, jawab usi me.
  Price aur timing owner ki settings se aata hai. Assistant apne mann se
  price nahi banata, ye mere liye sabse important tha.
- **Lead scoring** — har lead hot/warm/cold hota hai. "Dard hai, urgent hai"
  wala upar aata hai, bas price dekhne wala neeche.
- **Dedupe** — ek hi number se 24 ghante me dobara enquiry aaye to wahi lead
  update hota hai, duplicate nahi banta.
- **Dashboard** — pipeline counts, search/filter, score badge, status change,
  ek tap me WhatsApp follow-up, CSV export.
- **Analytics** — conversion rate, sabse zyada poochi gayi service, pichhle
  7 din ke leads, aur pipeline me kitne rupaye ka kaam khada hai.
- **Settings editor** — owner price badle to chatbot turant naya price bolta
  hai. Embed code bhi dashboard se copy ho jata hai.
- **Pricing aur ROI calculator** landing page par hai — ₹999 / ₹1,999 /
  ₹3,999 mahina. Ek extra customer aaya to mahina free, yahi hisaab hai.
- **Optional Gemini fallback** — `GEMINI_API_KEY` daalo to khule sawalo ke
  jawab LLM deta hai. Key na ho to rule engine sab sambhalta hai. Key kabhi
  compulsory nahi hai.

Frontend akele static page ki tarah bhi chalta hai (localStorage demo mode),
taaki public demo kabhi band na dikhe.

## Chalana kaise hai

```bash
pip install -r requirements.txt
uvicorn backend.main:app --reload
# browser me http://127.0.0.1:8000
```

Docker se:

```bash
docker compose up --build
```

Deploy ke liye `render.yaml` ready hai (Render par repo connect karo, bas).
`.env.example` ko `.env` bana ke `LEADMITRA_SECRET` aur `ADMIN_PASSWORD`
badal lena production me. Demo password `demo123` sirf demo ke liye hai.

Note: pehli baar run karne par SQLite file khud ban jati hai aur 3 demo
business seed ho jate hain. Database reset karna ho to `leadmitra.db` delete
karke dobara chalao.

## API

| Method | Endpoint | Login | Kaam |
|---|---|---|---|
| GET | `/api/health` | – | status, version |
| GET | `/api/businesses` | – | business list + services |
| POST | `/api/businesses/{slug}/chat` | – | chat ka jawab |
| POST | `/api/businesses/{slug}/leads` | – | lead save (dedupe + score) |
| POST | `/api/auth/login` | – | owner login, token milta hai |
| GET | `/api/businesses/{slug}/leads` | owner | leads, search/filter |
| PATCH | `/api/leads/{id}/status` | owner | status badlo |
| GET | `/api/businesses/{slug}/stats` | owner | analytics |
| GET | `/api/businesses/{slug}/export.csv` | owner | CSV download |
| PUT | `/api/businesses/{slug}/settings` | owner | naam/timing/price badlo |

Security ki taraf se: password PBKDF2 se hash hote hain, token HMAC-signed aur
expiry wala hai, chat aur lead par rate limit hai, security headers lage hain,
aur har error ek hi format me aata hai —
`{"error": {"code": 404, "message": "..."}}`.

## Tests

```bash
pip install pytest httpx
pytest -q
```

15 tests hain: business isolation, login aur galat password, dusre business
ka token reject hona, dedupe, scoring, rate limit, settings badalne par chat
ka jawab badalna, analytics ke number, CSV, XSS aur length limit. GitHub par
push karne se CI me bhi yahi tests chalte hain.

## Known limitations (sach wala hisaab)

- **Payments nahi hai.** Pricing page hai, lekin Razorpay billing abhi jodna
  baki hai. Pehle customer haath se onboard karunga, phir billing lagaunga.
- **Database SQLite hai.** Ek server ke liye theek hai. Zyada business aaye
  to Postgres par jana padega, schema us hisaab se rakha hai.
- **WhatsApp auto-reply nahi hai.** Abhi ek-tap follow-up link hai. WhatsApp
  Business API wala kaam baad ka hai, usme approval aur paisa dono lagta hai.
- **Chat rule-based hai.** Price, timing, booking jaise sawalo me pakka hai.
  Ulta-seedha sawal aaye to ya to Gemini fallback (key ho to) ya "number chhod
  dijiye, team call karegi" — jhootha jawab dene se ye better hai.
- **Demo data sample hai.** Asli customer milega to uske real number page par
  tabhi dalunga jab wo khud haan bole.

## Contact

GitHub: github.com/raishanwar · Portfolio: raishanwar.github.io/Raish_Portfolio
