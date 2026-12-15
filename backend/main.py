"""LeadMitra AI backend.

FastAPI + SQLite. One deployment serves many businesses (slug based),
each with its own services/prices, leads and owner login.
Run: uvicorn backend.main:app --reload
"""
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import re
import sqlite3
import time
import urllib.request
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("LEADMITRA_DB", ROOT / "leadmitra.db"))
SECRET = os.environ.get("LEADMITRA_SECRET", "dev-secret-change-in-production")
DEMO_PASSWORD = os.environ.get("ADMIN_PASSWORD", "demo123")
TOKEN_TTL = int(os.environ.get("TOKEN_TTL_SECONDS", "43200"))  # 12h
RATE_CHAT = int(os.environ.get("LEADMITRA_RATE_CHAT", "30"))
RATE_LEADS = int(os.environ.get("LEADMITRA_RATE_LEADS", "10"))
VERSION = "2.0.0"

app = FastAPI(title="LeadMitra AI", version=VERSION)


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()


SEED_BUSINESSES = [
    {
        "slug": "glowcare-dental", "name": "GlowCare Dental Clinic", "category": "Dental Clinic",
        "timing": "Mon–Sat, 10 AM – 8 PM", "location": "MP Nagar, Bhopal",
        "services": "Teeth Cleaning ₹799|Root Canal ₹4,999|Braces ₹24,999|Teeth Whitening ₹5,999|Dental Implant ₹19,999",
        "leads": [
            ("Priya Sharma", "9876543210", "Teeth Cleaning", "Weekend slot chahiye", "Converted", 0),
            ("Aman Verma", "9812345678", "Root Canal", "Dard hai, urgent hai", "Contacted", 1),
            ("Sneha Patel", "9900011122", "Braces", "EMI option hai kya?", "New", 2),
            ("Rohit Kumar", "9765432109", "Teeth Whitening", "Shaadi se pehle karwana hai", "New", 3),
            ("Kavita Singh", "9654321098", "Teeth Cleaning", "", "Converted", 5),
            ("Arjun Mehta", "9543210987", "Dental Implant", "Price confirm karo", "Contacted", 6),
        ],
    },
    {
        "slug": "stylekart-salon", "name": "StyleKart Salon & Spa", "category": "Salon & Spa",
        "timing": "All days, 10 AM – 9 PM", "location": "Arera Colony, Bhopal",
        "services": "Haircut & Styling ₹399|Hair Spa ₹999|Keratin Treatment ₹2,999|Bridal Makeup ₹9,999|Manicure & Pedicure ₹799",
        "leads": [
            ("Ananya Gupta", "9822011223", "Bridal Makeup", "December me shaadi hai, trial chahiye", "New", 0),
            ("Riya Khan", "9822033445", "Keratin Treatment", "Baalo me frizz bahut hai", "Contacted", 2),
            ("Meera Joshi", "9822055667", "Hair Spa", "", "Converted", 4),
        ],
    },
    {
        "slug": "apex-coaching", "name": "Apex Coaching Academy", "category": "Coaching Institute",
        "timing": "Mon–Sat, 7 AM – 9 PM", "location": "Kolar Road, Bhopal",
        "services": "Class 10 Maths ₹1,500|JEE Foundation ₹3,500|NEET Biology ₹3,000|Spoken English ₹999|Class 12 Physics ₹2,000",
        "leads": [
            ("Vikash Yadav", "9425011223", "JEE Foundation", "Beta class 11 me hai, demo class chahiye", "New", 1),
            ("Pooja Rani", "9425033445", "Spoken English", "Job interview ke liye seekhna hai", "Contacted", 3),
            ("Sandeep Tiwari", "9425055667", "Class 10 Maths", "Board exam ki taiyari", "Converted", 6),
        ],
    },
]


def parse_services(raw: str) -> list[dict]:
    out = []
    for part in raw.split("|"):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(.*?)\s*₹\s*([\d,]+)$", part)
        if m:
            out.append({"name": m.group(1).strip(), "price": int(m.group(2).replace(",", ""))})
        else:
            out.append({"name": part, "price": 0})
    return out


def score_lead(service: str, message: str, services: list[dict]) -> tuple[int, str]:
    price = next((s["price"] for s in services if s["name"].lower() == service.lower()), 0)
    score = 10
    if price >= 10000:
        score += 30
    elif price >= 4000:
        score += 20
    elif price >= 1000:
        score += 10
    text = message.lower()
    for kw, pts in [("urgent", 25), ("dard", 20), ("shaadi", 20), ("today", 15), ("aaj", 15),
                    ("book", 15), ("appointment", 15), ("emi", 10), ("demo", 10),
                    ("trial", 10), ("interview", 10), ("exam", 10)]:
        if kw in text:
            score += pts
    if len(message.strip()) >= 20:
        score += 5
    score = min(score, 100)
    label = "hot" if score >= 55 else "warm" if score >= 35 else "cold"
    return score, label


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS businesses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                timing TEXT NOT NULL,
                location TEXT NOT NULL,
                services TEXT NOT NULL,
                owner_password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id INTEGER NOT NULL REFERENCES businesses(id),
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                service TEXT NOT NULL,
                message TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'New'
                    CHECK (status IN ('New','Contacted','Converted','Lost')),
                score INTEGER NOT NULL DEFAULT 0,
                score_label TEXT NOT NULL DEFAULT 'cold',
                source TEXT NOT NULL DEFAULT 'website-chat',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_leads_biz_phone ON leads(business_id, phone);
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id INTEGER NOT NULL REFERENCES businesses(id),
                user_message TEXT NOT NULL,
                bot_reply TEXT NOT NULL,
                intent TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        now = datetime.now(timezone.utc)
        for biz in SEED_BUSINESSES:
            cur = conn.execute(
                "INSERT OR IGNORE INTO businesses(slug,name,category,timing,location,services,owner_password_hash,created_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (biz["slug"], biz["name"], biz["category"], biz["timing"], biz["location"],
                 biz["services"], hash_password(DEMO_PASSWORD, biz["slug"]), now.isoformat()),
            )
            if cur.rowcount:
                biz_id = cur.lastrowid
                services = parse_services(biz["services"])
                for name, phone, service, msg, status, days_ago in biz["leads"]:
                    score, label = score_lead(service, msg, services)
                    ts = (now - timedelta(days=days_ago)).isoformat()
                    conn.execute(
                        "INSERT INTO leads(business_id,name,phone,service,message,status,score,score_label,created_at,updated_at)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (biz_id, name, phone, service, msg, status, score, label, ts, ts),
                    )


init_db()


def get_business(slug: str) -> dict:
    with db() as conn:
        row = conn.execute("SELECT * FROM businesses WHERE slug=?", (slug,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Business '{slug}' not found")
    return dict(row)


def public_business(biz: dict) -> dict:
    return {"slug": biz["slug"], "name": biz["name"], "category": biz["category"],
            "timing": biz["timing"], "location": biz["location"],
            "services": parse_services(biz["services"])}


def make_token(business_id: int, slug: str) -> str:
    payload = {"bid": business_id, "slug": slug, "exp": int(time.time()) + TOKEN_TTL}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_token(token: str) -> dict | None:
    try:
        body, sig = token.split(".", 1)
        expected = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if payload["exp"] < time.time():
            return None
        return payload
    except Exception:
        return None


def require_owner(biz: dict, authorization: str | None, x_admin_password: str | None) -> None:
    if authorization and authorization.lower().startswith("bearer "):
        payload = verify_token(authorization[7:].strip())
        if payload and payload.get("bid") == biz["id"]:
            return
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    if x_admin_password and hmac.compare_digest(
            hash_password(x_admin_password, biz["slug"]), biz["owner_password_hash"]):
        return
    raise HTTPException(status_code=401, detail="Owner login required")


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request, bucket: str, limit: int) -> None:
    key = f"{bucket}:{(request.client.host if request.client else 'unknown')}"
    now = time.time()
    q = _hits[key]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(status_code=429, detail="Too many requests, please wait a minute")
    q.append(now)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'")
    return response


@app.exception_handler(HTTPException)
async def http_error(_request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code,
                        content={"error": {"code": exc.status_code, "message": str(exc.detail)}})


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    msg = first.get("msg", "Invalid input")
    return JSONResponse(status_code=422, content={"error": {"code": 422, "message": msg}})


class LoginIn(BaseModel):
    slug: str = Field(max_length=80)
    password: str = Field(max_length=128)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)


class LeadIn(BaseModel):
    name: str = Field(max_length=80)
    phone: str = Field(max_length=20)
    service: str = Field(max_length=120)
    message: str = Field(default="", max_length=500)

    @field_validator("name")
    @classmethod
    def name_ok(cls, v: str) -> str:
        v = re.sub(r"[<>]", "", v).strip()
        if len(v) < 2:
            raise ValueError("Name is too short")
        return v

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, v: str) -> str:
        digits = re.sub(r"\D", "", v)
        if digits.startswith("91") and len(digits) == 12:
            digits = digits[2:]
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            raise ValueError("Enter a valid 10-digit Indian mobile number")
        return digits


class StatusIn(BaseModel):
    status: str = Field(max_length=20)


class SettingsIn(BaseModel):
    name: str = Field(max_length=120)
    timing: str = Field(max_length=120)
    location: str = Field(max_length=160)
    services: str = Field(max_length=1000)


HINDI_HINTS = ("kya", "hai", "chahiye", "kitna", "kab", "kahan", "mujhe", "karwana", "batao")


def inr(n: int) -> str:
    return "₹" + f"{n:,}"


def llm_fallback(biz: dict, message: str, hindi: bool) -> str | None:
    # Gemini is optional. No key / any error -> rule-based reply is used.
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    model = os.environ.get("GEMINI_MODEL", "gemini-1.5-flash")
    services = ", ".join(f"{s['name']} {inr(s['price'])}" for s in parse_services(biz["services"]))
    prompt = (
        f"You are the friendly assistant for {biz['name']} ({biz['category']}) in {biz['location']}. "
        f"Timings: {biz['timing']}. Services: {services}. "
        f"Answer in {'Hindi (Roman script)' if hindi else 'English'} in under 60 words. "
        f"Never invent prices or services. Customer: {message}"
    )
    try:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
            data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read())
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()[:600]
    except Exception:
        return None


def chat_reply(biz: dict, message: str) -> dict:
    text = message.lower()
    hindi = any(h in text for h in HINDI_HINTS) or bool(re.search(r"[\u0900-\u097F]", message))
    services = parse_services(biz["services"])

    def pick(en: str, hi: str) -> str:
        return hi if hindi else en

    for svc in services:
        if any(w in text for w in svc["name"].lower().split() if len(w) > 3):
            return {"reply": pick(
                f"{svc['name']} is {inr(svc['price'])}. Would you like to book? Share your name and mobile number and our team will call you back.",
                f"{svc['name']} {inr(svc['price'])} hai. Booking karni hai? Naam aur mobile number bhej dijiye, team call kar legi."),
                "intent": "service_price", "ask_lead": True}
    if any(w in text for w in ("price", "cost", "charge", "kitna", "rate", "fees")):
        listing = ", ".join(f"{s['name']} {inr(s['price'])}" for s in services)
        return {"reply": pick("Our services: ", "Hamari services: ") + listing + ".",
                "intent": "price_list", "ask_lead": False}
    if any(w in text for w in ("time", "timing", "open", "kab", "hours", "sunday")):
        return {"reply": pick(f"We are open {biz['timing']}.", f"Hum {biz['timing']} khule hain."),
                "intent": "timing", "ask_lead": False}
    if any(w in text for w in ("where", "location", "address", "kahan", "pata")):
        return {"reply": pick(f"We are at {biz['location']}.", f"Hum {biz['location']} par hain."),
                "intent": "location", "ask_lead": False}
    if any(w in text for w in ("book", "appointment", "slot", "chahiye", "karwana", "visit", "demo", "trial")):
        return {"reply": pick("Sure! Share your name, mobile number and the service you need — we will confirm on call.",
                               "Bilkul! Naam, mobile number aur service bhej dijiye — call par confirm kar denge."),
                "intent": "booking", "ask_lead": True}
    if any(w in text for w in ("hi", "hello", "namaste", "hey")):
        return {"reply": pick(
            f"Hello! Welcome to {biz['name']}. Ask me about services, prices or timings — or type 'book'.",
            f"Namaste! {biz['name']} me swagat hai. Service, price ya timing poochiye — ya 'book' likhiye."),
            "intent": "greeting", "ask_lead": False}
    llm = llm_fallback(biz, message, hindi)
    if llm:
        return {"reply": llm, "intent": "llm", "ask_lead": True}
    return {"reply": pick(
        "I can help with services, prices, timings and bookings. For anything else, leave your number and our team will call you.",
        "Main service, price, timing aur booking me madad kar sakti hu. Baaki ke liye number chhod dijiye, team call kar legi."),
        "intent": "fallback", "ask_lead": True}


@app.get("/")
def home():
    return FileResponse(ROOT / "frontend" / "index.html")


@app.get("/api/health")
def health():
    with db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
    return {"status": "ok", "app": "LeadMitra AI", "version": VERSION, "businesses": n,
            "llm_enabled": bool(os.environ.get("GEMINI_API_KEY"))}


@app.get("/api/businesses")
def list_businesses():
    with db() as conn:
        rows = conn.execute("SELECT * FROM businesses ORDER BY id").fetchall()
    return [public_business(dict(r)) for r in rows]


@app.get("/api/businesses/{slug}")
def read_business(slug: str):
    return public_business(get_business(slug))


@app.post("/api/auth/login")
def login(body: LoginIn):
    biz = get_business(body.slug)
    if not hmac.compare_digest(hash_password(body.password, biz["slug"]), biz["owner_password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong password")
    return {"token": make_token(biz["id"], biz["slug"]), "slug": biz["slug"],
            "expires_in": TOKEN_TTL}


def do_chat(biz: dict, message: str) -> dict:
    out = chat_reply(biz, message.strip())
    with db() as conn:
        conn.execute(
            "INSERT INTO conversations(business_id,user_message,bot_reply,intent,created_at) VALUES(?,?,?,?,?)",
            (biz["id"], message.strip()[:500], out["reply"], out["intent"],
             datetime.now(timezone.utc).isoformat()))
    return out


@app.post("/api/businesses/{slug}/chat")
def chat(slug: str, body: ChatIn, request: Request):
    rate_limit(request, "chat", RATE_CHAT)
    return do_chat(get_business(slug), body.message)


def do_create_lead(biz: dict, body: LeadIn) -> dict:
    services = parse_services(biz["services"])
    score, label = score_lead(body.service, body.message, services)
    now = datetime.now(timezone.utc)
    with db() as conn:
        existing = conn.execute(
            "SELECT * FROM leads WHERE business_id=? AND phone=? AND created_at>=? ORDER BY id DESC",
            (biz["id"], body.phone, (now - timedelta(hours=24)).isoformat())).fetchone()
        if existing:
            conn.execute(
                "UPDATE leads SET name=?, service=?, message=?, score=?, score_label=?, updated_at=? WHERE id=?",
                (body.name, body.service, body.message.strip(), score, label,
                 now.isoformat(), existing["id"]))
            return {"id": existing["id"], "status": existing["status"], "score": score,
                    "score_label": label, "deduped": True,
                    "message": "We already have your enquiry — updated it. Our team will call you shortly."}
        cur = conn.execute(
            "INSERT INTO leads(business_id,name,phone,service,message,score,score_label,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (biz["id"], body.name, body.phone, body.service, body.message.strip(),
             score, label, now.isoformat(), now.isoformat()))
        lead_id = cur.lastrowid
    return {"id": lead_id, "status": "New", "score": score, "score_label": label,
            "deduped": False, "message": "Lead saved. Our team will call you shortly."}


@app.post("/api/businesses/{slug}/leads", status_code=201)
def create_lead(slug: str, body: LeadIn, request: Request):
    rate_limit(request, "leads", RATE_LEADS)
    return do_create_lead(get_business(slug), body)


@app.get("/api/businesses/{slug}/leads")
def list_leads(slug: str, authorization: str | None = Header(default=None),
               x_admin_password: str | None = Header(default=None),
               q: str = "", status: str = ""):
    biz = get_business(slug)
    require_owner(biz, authorization, x_admin_password)
    sql = "SELECT * FROM leads WHERE business_id=?"
    args: list = [biz["id"]]
    if q:
        sql += " AND (name LIKE ? OR phone LIKE ? OR service LIKE ?)"
        args += [f"%{q[:80]}%"] * 3
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY score DESC, id DESC"
    with db() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


@app.patch("/api/leads/{lead_id}/status")
def update_status(lead_id: int, body: StatusIn,
                  authorization: str | None = Header(default=None),
                  x_admin_password: str | None = Header(default=None)):
    if body.status not in ("New", "Contacted", "Converted", "Lost"):
        raise HTTPException(status_code=422, detail="Invalid status")
    with db() as conn:
        row = conn.execute(
            "SELECT l.business_id, b.slug, b.owner_password_hash FROM leads l"
            " JOIN businesses b ON b.id=l.business_id WHERE l.id=?", (lead_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lead not found")
        require_owner({"id": row["business_id"], "slug": row["slug"],
                       "owner_password_hash": row["owner_password_hash"]},
                      authorization, x_admin_password)
        conn.execute("UPDATE leads SET status=?, updated_at=? WHERE id=?",
                     (body.status, datetime.now(timezone.utc).isoformat(), lead_id))
    return {"id": lead_id, "status": body.status}


def do_stats(biz: dict) -> dict:
    services = {s["name"].lower(): s["price"] for s in parse_services(biz["services"])}
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM leads WHERE business_id=?",
                             (biz["id"],)).fetchone()[0]
        by_status = {r["status"]: r["c"] for r in conn.execute(
            "SELECT status, COUNT(*) c FROM leads WHERE business_id=? GROUP BY status", (biz["id"],))}
        top = [dict(r) for r in conn.execute(
            "SELECT service, COUNT(*) c FROM leads WHERE business_id=? GROUP BY service ORDER BY c DESC",
            (biz["id"],))]
        by_hour = [dict(r) for r in conn.execute(
            "SELECT CAST(strftime('%H', created_at) AS INTEGER) hour, COUNT(*) c FROM leads"
            " WHERE business_id=? GROUP BY hour ORDER BY hour", (biz["id"],))]
        rows = conn.execute(
            "SELECT service, status, date(created_at) d FROM leads WHERE business_id=?",
            (biz["id"],)).fetchall()
        conversations = conn.execute(
            "SELECT COUNT(*) FROM conversations WHERE business_id=?", (biz["id"],)).fetchone()[0]
    today = datetime.now(timezone.utc).date()
    by_day = []
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        by_day.append({"date": day.isoformat(),
                       "count": sum(1 for r in rows if r["d"] == day.isoformat())})
    revenue = sum(services.get(r["service"].lower(), 0) for r in rows if r["status"] == "Converted")
    pipeline = sum(services.get(r["service"].lower(), 0) for r in rows
                   if r["status"] in ("New", "Contacted"))
    converted = by_status.get("Converted", 0)
    return {"business": biz["slug"], "total_leads": total, "by_status": by_status,
            "conversion_rate": round(100 * converted / total, 1) if total else 0,
            "top_services": top, "enquiries_by_hour": by_hour, "leads_by_day": by_day,
            "estimated_revenue": revenue, "pipeline_value": pipeline,
            "conversations": conversations}


@app.get("/api/businesses/{slug}/stats")
def stats(slug: str, authorization: str | None = Header(default=None),
          x_admin_password: str | None = Header(default=None)):
    biz = get_business(slug)
    require_owner(biz, authorization, x_admin_password)
    return do_stats(biz)


@app.get("/api/businesses/{slug}/export.csv")
def export_csv(slug: str, authorization: str | None = Header(default=None),
               x_admin_password: str | None = Header(default=None)):
    biz = get_business(slug)
    require_owner(biz, authorization, x_admin_password)
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id,name,phone,service,message,status,score,score_label,source,created_at"
            " FROM leads WHERE business_id=? ORDER BY id DESC", (biz["id"],))]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else
                            ["id", "name", "phone", "service", "message", "status",
                             "score", "score_label", "source", "created_at"])
    writer.writeheader()
    writer.writerows(rows)
    return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={slug}-leads.csv"})


@app.put("/api/businesses/{slug}/settings")
def update_settings(slug: str, body: SettingsIn,
                    authorization: str | None = Header(default=None),
                    x_admin_password: str | None = Header(default=None)):
    biz = get_business(slug)
    require_owner(biz, authorization, x_admin_password)
    if not parse_services(body.services):
        raise HTTPException(status_code=422, detail="Add at least one service")
    with db() as conn:
        conn.execute("UPDATE businesses SET name=?, timing=?, location=?, services=? WHERE id=?",
                     (body.name.strip(), body.timing.strip(), body.location.strip(),
                      body.services.strip(), biz["id"]))
    return public_business(get_business(slug))


DEFAULT_SLUG = "glowcare-dental"


@app.post("/api/chat")
def legacy_chat(body: ChatIn, request: Request):
    rate_limit(request, "chat", RATE_CHAT)
    return do_chat(get_business(DEFAULT_SLUG), body.message)


@app.post("/api/leads", status_code=201)
def legacy_create_lead(body: LeadIn, request: Request):
    rate_limit(request, "leads", RATE_LEADS)
    return do_create_lead(get_business(DEFAULT_SLUG), body)


@app.get("/api/leads")
def legacy_list_leads(authorization: str | None = Header(default=None),
                      x_admin_password: str | None = Header(default=None)):
    return list_leads(DEFAULT_SLUG, authorization, x_admin_password)


@app.get("/api/stats")
def legacy_stats(authorization: str | None = Header(default=None),
                 x_admin_password: str | None = Header(default=None)):
    return stats(DEFAULT_SLUG, authorization, x_admin_password)


@app.get("/api/settings")
def legacy_settings():
    biz = get_business(DEFAULT_SLUG)
    return {"business_name": biz["name"], "timing": biz["timing"],
            "location": biz["location"], "services": biz["services"]}
