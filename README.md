# LeadMitra AI

Main Raish Anwar, Bhopal se. Ye project maine ek simple problem dekh ke banaya
hai: clinic, salon aur coaching walo ke paas enquiry raat ko aati hai, jawab
subah jata hai, aur tab tak customer dusri jagah book kar chuka hota hai.

LeadMitra website par baithta hai, customer ko Hindi ya English me jawab deta
hai, uska naam-number leke owner ke dashboard me daal deta hai. Owner ko bas
WhatsApp par follow-up karna hota hai.

Stack: Python, FastAPI, SQLite (demo) ya PostgreSQL (client deployment),
plain HTML/CSS/JS. Koi heavy framework nahi rakha, taaki ek chhote server
par aaram se chal jaye.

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
  wala upar aata hai, bas price dekhne wala neeche. Score ke peeche ki wajah
  bhi lead kholne par dikhti hai. Ye simple rule hai, machine learning nahi,
  aur dashboard par saaf likha bhi hai.
- **Dedupe** — ek hi number se 24 ghante me dobara enquiry aaye to wahi lead
  update hota hai, duplicate nahi banta.
- **Dashboard** — pipeline counts, search/filter/sort, score badge, status
  (New → Contacted → Follow-up → Qualified → Converted/Lost), follow-up date
  ke saath overdue nishan, internal notes, lead ki history, CSV export.
  WhatsApp message ke ready template milte hain, bhejne se pehle edit kar
  sakte ho — kuch bhi apne aap send nahi hota.
- **Analytics** — conversion rate, sabse zyada poochi gayi service, pichhle
  7 din ke leads, aur pipeline me kitne rupaye ka kaam khada hai.
- **Settings editor** — owner price badle to chatbot turant naya price bolta
  hai. Purane lead ka estimated value capture wale price par hi rehta hai,
  history nahi badalti.
- **Embed widget** — `/widget.js` asal me kaam karta hai. Dashboard se code
  copy karke kisi bhi website me lagao, chat button aa jata hai. Widget apne
  alag shadow-DOM box me chalta hai, host website ka design use bigaad nahi
  sakta. `/widget-test` par ek nakli customer website par laga hua dekh
  sakte ho.
- **Free setup form** — landing page par "Request free setup / Book a demo"
  form hai. Onboarding abhi manual hai, page par saaf likha hai. Request
  demo leads se alag table me jati hai, dashboard me alag dikhti hai.
- **Chat samajh** — "RCT kitne ka hai", "daant saaf karwana hai", Devanagari
  sawal, do service ek saath ("cleaning aur whitening dono ka kitna"),
  pichhle sawal ka follow-up ("kitna time lagega?") — sab chalta hai.
  Jo service list me nahi, uska daam assistant nahi banata; discount, slot
  aur payment ka vaada bhi nahi karta.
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

### Asli client ke liye deploy (paid setup)

Demo SQLite par chalta hai, lekin client ka data wahan mat rakho — free
hosting ka disk restart par saaf ho jata hai. Client setup me ye karo:

1. [Neon](https://neon.tech) ya [Supabase](https://supabase.com) par free
   Postgres database banao aur connection string copy karo
   (`postgresql://...?sslmode=require` wali).
2. Render dashboard me service ke Environment me ye set karo:

   | Env var | Value |
   |---|---|
   | `DATABASE_URL` | Neon/Supabase connection string |
   | `LEADMITRA_SECRET` | lambi random string (token sign karne ke liye) |
   | `ADMIN_PASSWORD` | owner ka private password (`demo123` nahi) |
   | `LEADMITRA_SETUP_PASSWORD` | setup requests dekhne ka private password |
   | `GEMINI_API_KEY` | optional, LLM fallback ke liye |

3. Redeploy karo. Pehli baar me tables khud ban jati hain aur demo
   business seed ho jate hain; uske baad settings se naam/services badal
   ke client ka bana do. `/api/health` me `"database": "postgresql"`
   dikhna chahiye — yahi confirmation hai ki data ab permanent jagah par hai.
4. Dhyaan do: `DATABASE_URL` set hote hi setup-requests ki list demo
   password se nahi khulti; `LEADMITRA_SETUP_PASSWORD` set karna zaroori
   hai. Ye jaan-bujh ke hai, kyunki us list me logo ke phone number hote
   hain aur `demo123` sabko pata hai.

Note: pehli baar run karne par SQLite file khud ban jati hai aur 3 demo
business seed ho jate hain. Database reset karna ho to `leadmitra.db` delete
karke dobara chalao. Postgres par reset ka matlab hai database khaali
karke redeploy — client ke data par ye kabhi mat karna.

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
| PATCH | `/api/leads/{id}` | owner | status/notes/follow-up date |
| GET | `/api/leads/{id}` | owner | lead detail + history |
| POST | `/api/setup-enquiries` | – | free setup / demo request |
| GET | `/api/setup-enquiries` | setup password | setup requests ki list |
| GET | `/widget.js` | – | embed widget script |
| GET | `/widget-test` | – | widget test page |

Security ki taraf se: password PBKDF2 se hash hote hain, token HMAC-signed aur
expiry wala hai, chat aur lead par rate limit hai, security headers lage hain,
aur har error ek hi format me aata hai —
`{"error": {"code": 404, "message": "..."}}`.

## Tests

```bash
pip install pytest httpx
pytest -q
```

32 tests hain (31 SQLite par + 1 asli PostgreSQL par end-to-end,
jo `pgserver` installed ho tab chalta hai, warna saaf skip ho jata hai): business isolation, login aur galat password, dusre business
ka token reject hona, dedupe, scoring aur uski wajah, rate limit, settings
badalne par chat ka jawab badalna, analytics ke number, CSV, XSS, length
limit, service matching ("teeth whitening" par cleaning ka daam kabhi nahi),
Hindi/Hinglish/Devanagari sawal, context follow-up, setup form, widget,
lead CRM status/notes/follow-up, aur purane lead ka price freeze hona.
GitHub par push karne se CI me bhi yahi tests chalte hain.

## Known limitations (sach wala hisaab)

- **Payments nahi hai.** Pricing page hai, lekin Razorpay billing abhi jodna
  baki hai. Pehle customer haath se onboard karunga, phir billing lagaunga.
- **Demo database SQLite hai, aur Render free tier par file permanent nahi
  hai.** Restart/redeploy par demo leads aur setup requests ud sakti hain.
  Isi liye PostgreSQL support jod diya hai: `DATABASE_URL` set karte hi
  wahi code Postgres par chalta hai (upar client deploy wale steps dekho),
  aur ye path asli Postgres par test bhi kiya gaya hai. Live demo abhi
  SQLite par hi hai kyunki wahan asli customer ka data hai hi nahi; pehle
  paying client ke setup me `DATABASE_URL` lagana pehla kaam hoga. Time
  database me UTC me rehta hai, dashboard aur analytics India time
  (Asia/Kolkata) me dikhte hain.
- **WhatsApp auto-reply nahi hai.** Abhi ek-tap follow-up link hai. WhatsApp
  Business API wala kaam baad ka hai, usme approval aur paisa dono lagta hai.
- **Chat rule-based hai.** Price, timing, booking jaise sawalo me pakka hai.
  Ulta-seedha sawal aaye to ya to Gemini fallback (key ho to) ya "number chhod
  dijiye, team call karegi" — jhootha jawab dene se ye better hai.
- **Demo data sample hai.** Asli customer milega to uske real number page par
  tabhi dalunga jab wo khud haan bole.

## Contact

GitHub: github.com/raishanwar · Portfolio: raishanwar.github.io/Raish_Portfolio
