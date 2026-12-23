"""LeadMitra AI backend.

FastAPI + SQLite by default; set DATABASE_URL to a PostgreSQL URL
(Neon/Supabase free tier works) and the same code runs on Postgres,
which is what a paying client's deployment should use — a free-tier
host's local disk does not survive restarts, Postgres does.
One deployment serves many businesses (slug based), each with its own
services/prices, leads and owner login.
Run: uvicorn backend.main:app --reload

Timestamps are stored in UTC. The created_at_ist field name is kept
for API compatibility; the dashboard labels dates neutrally.
"""
import base64
import csv
import difflib
import hashlib
import hmac
import io
import json
import logging
import os
import re
import sqlite3
import time
import threading
import urllib.request
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("LEADMITRA_DB", ROOT / "leadmitra.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):  # Heroku-style scheme
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
IS_PG = DATABASE_URL.startswith("postgresql://")
SECRET = os.environ.get("LEADMITRA_SECRET", "dev-secret-change-in-production")
DEMO_PASSWORD = os.environ.get("ADMIN_PASSWORD", "demo123")
# Setup enquiries are for me (the product owner), not for business owners,
# and they contain phone numbers. The demo-password default exists only
# so the public demo can show the flow; once a real database is attached
# (DATABASE_URL set) the list stays locked until a private
# LEADMITRA_SETUP_PASSWORD is configured — demo123 is public knowledge.
SETUP_PASSWORD = os.environ.get("LEADMITRA_SETUP_PASSWORD") or None
# Public demo = SQLite + the published demo123 password. In that mode
# seed-business settings are auto-reset (startup + 1h after a change)
# so one visitor cannot permanently deface the shared demo, and the
# setup-enquiry list (real phone numbers from the live form) stays
# locked until LEADMITRA_SETUP_PASSWORD is set in the environment.
DEMO_MODE = not IS_PG and DEMO_PASSWORD == "demo123"
TOKEN_TTL = int(os.environ.get("TOKEN_TTL_SECONDS", "43200"))  # 12h
RATE_CHAT = int(os.environ.get("LEADMITRA_RATE_CHAT", "30"))
RATE_LEADS = int(os.environ.get("LEADMITRA_RATE_LEADS", "10"))
RATE_LOGIN = int(os.environ.get("LEADMITRA_RATE_LOGIN", "10"))
VERSION = "2.4.0"
IST = ZoneInfo("UTC")  # neutral reporting timezone; name kept for compat
STATUSES = ("New", "Contacted", "Follow-up", "Qualified", "Converted", "Lost")
CURRENCIES = {"INR": "₹", "USD": "$", "GBP": "£", "EUR": "€", "CAD": "CA$", "AUD": "A$"}
DATE_FORMATS = {"DMY": "%d %b %Y, %I:%M %p", "MDY": "%b %d, %Y, %I:%M %p",
                "YMD": "%Y-%m-%d %H:%M"}


def biz_currency(biz: dict) -> str:
    code = str(biz.get("currency") or "USD").upper()
    return code if code in CURRENCIES else "USD"


def biz_tz(biz: dict) -> ZoneInfo:
    try:
        return ZoneInfo(str(biz.get("timezone") or "UTC"))
    except Exception:
        return ZoneInfo("UTC")


def fmt_money(amount, currency: str = "USD", suffix: str = "") -> str:
    code = currency if currency in CURRENCIES else "USD"
    locale = "en-IN" if code == "INR" else "en-US"
    # Python has no locale grouping switch without locale module state;
    # en-IN grouping only differs above 1 lakh, acceptable to format
    # Indian style manually for INR.
    n = int(amount or 0)
    if code == "INR":
        s = str(abs(n))
        if len(s) > 3:
            head, tail = s[:-3], s[-3:]
            parts = []
            while len(head) > 2:
                parts.insert(0, head[-2:]); head = head[:-2]
            if head:
                parts.insert(0, head)
            s = ",".join(parts + [tail])
        grouped = ("-" if n < 0 else "") + s
    else:
        grouped = f"{n:,}"
    return f"{CURRENCIES[code]}{grouped}{suffix}"

logging.basicConfig(level=os.environ.get("LEADMITRA_LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("leadmitra")
if IS_PG and SECRET == "dev-secret-change-in-production":
    log.warning("DATABASE_URL is set but LEADMITRA_SECRET is still the dev "
                "default — set a private secret before taking a client.")
if IS_PG and DEMO_PASSWORD == "demo123":
    log.warning("ADMIN_PASSWORD is still demo123 — seeded owner logins use "
                "it. Set a private ADMIN_PASSWORD for a client deployment.")
if IS_PG and not SETUP_PASSWORD:
    log.warning("LEADMITRA_SETUP_PASSWORD is not set — setup enquiries are "
                "being stored but the list stays locked until it is set.")
if not IS_PG and not SETUP_PASSWORD:
    log.info("Setup-enquiry list locked (no LEADMITRA_SETUP_PASSWORD); "
             "the public demo password never opens it.")

app = FastAPI(title="LeadMitra AI", version=VERSION)
# The embed widget runs on the customer's own website, so the public
# chat/lead/business endpoints must accept cross-origin calls. Owner
# endpoints still need a token; rate limits guard the public ones.
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["GET", "POST", "PATCH", "PUT"],
                   allow_headers=["Content-Type", "Authorization", "X-Admin-Password"])


class _Cursor:
    """One result shape for both backends: dict-like rows, rowcount,
    lastrowid. App SQL is written once with ? placeholders."""

    def __init__(self, rows: list, rowcount: int, lastrowid=None):
        self._rows = rows
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows

    def __iter__(self):
        return iter(self._rows)


class DB:
    """Thin wrapper so the same queries run on SQLite (demo/local) and
    PostgreSQL (paying client). Differences handled here and nowhere
    else: ? vs %s placeholders, INSERT id retrieval (lastrowid vs
    RETURNING id), executescript splitting. Timestamps stay ISO-8601
    TEXT in both, so reporting code never branches."""

    is_pg = IS_PG

    def __init__(self):
        if IS_PG:
            import psycopg  # lazy: SQLite deployments never need it
            from psycopg.rows import dict_row
            self._conn = psycopg.connect(DATABASE_URL, row_factory=dict_row,
                                         connect_timeout=10)
        else:
            self._conn = sqlite3.connect(DB_PATH)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA journal_mode=WAL")

    def execute(self, sql: str, params: tuple | list = ()) -> _Cursor:
        if not IS_PG:
            cur = self._conn.execute(sql, params)
            rows = cur.fetchall() if cur.description else []
            return _Cursor(rows, cur.rowcount, cur.lastrowid)
        pg_sql = sql.replace("?", "%s")
        want_id = pg_sql.lstrip().upper().startswith("INSERT") \
            and "RETURNING" not in pg_sql.upper()
        if want_id:
            pg_sql = pg_sql.rstrip().rstrip(";") + " RETURNING id"
        with self._conn.cursor() as cur:
            cur.execute(pg_sql, params)
            rows = cur.fetchall() if cur.description else []
            lastrowid = rows[0]["id"] if want_id and rows else None
            return _Cursor(rows, cur.rowcount, lastrowid)

    def executescript(self, script: str) -> None:
        if not IS_PG:
            self._conn.executescript(script)
            return
        for stmt in script.split(";"):
            if stmt.strip():
                self.execute(stmt)

    def __enter__(self) -> "DB":
        return self

    def __exit__(self, exc_type, *_exc) -> bool:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()
        return False


def db() -> DB:
    return DB()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def to_ist(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()


SEED_BUSINESSES = [
    {
        "slug": "glowcare-dental", "name": "GlowCare Dental Clinic", "category": "Dental Clinic",
        "currency": "USD", "timezone": "America/Chicago", "date_format": "MDY",
        "timing": "Mon–Sat, 9 AM – 6 PM", "location": "Austin, TX",
        "services": "Teeth Cleaning $129|Root Canal $649|Braces $2,499|Teeth Whitening $299|Dental Implant $1,899",
        "leads": [
            ("Emily Carter", "15125550101", "Teeth Cleaning", "Needs a weekend slot", "Converted", 0),
            ("James Miller", "15125550102", "Root Canal", "In pain, urgent", "Contacted", 1),
            ("Sophia Nguyen", "15125550103", "Braces", "Is there a payment plan option?", "New", 2),
            ("Liam Johnson", "15125550104", "Teeth Whitening", "Wants it done before the wedding", "New", 3),
            ("Ava Thompson", "15125550105", "Teeth Cleaning", "", "Converted", 5),
            ("Noah Williams", "15125550106", "Dental Implant", "Please confirm the price", "Contacted", 6),
        ],
    },
    {
        "slug": "stylekart-salon", "name": "StyleKart Salon & Spa", "category": "Salon & Spa",
        "currency": "USD", "timezone": "America/Denver", "date_format": "MDY",
        "timing": "Open daily, 10 AM – 8 PM", "location": "Denver, CO",
        "services": "Haircut & Styling $45|Hair Spa $85|Keratin Treatment $180|Bridal Makeup $250|Manicure & Pedicure $55",
        "leads": [
            ("Olivia Brown", "13035550111", "Bridal Makeup", "Wedding in December, wants a trial", "New", 0),
            ("Mia Davis", "13035550112", "Keratin Treatment", "Hair is very frizzy", "Contacted", 2),
            ("Charlotte Wilson", "13035550113", "Hair Spa", "", "Converted", 4),
        ],
    },
    {
        "slug": "apex-coaching", "name": "Apex Coaching Academy", "category": "Tutoring & Coaching",
        "currency": "USD", "timezone": "America/Toronto", "date_format": "DMY",
        "timing": "Mon–Sat, 8 AM – 8 PM", "location": "Toronto, ON",
        "services": "Grade 10 Maths $120/mo|SAT Prep $249/mo|Biology Tutoring $180/mo|English Speaking $99/mo|Grade 12 Physics $160/mo",
        "leads": [
            ("Ethan Moore", "14165550121", "SAT Prep", "Son is in grade 11, wants a trial class", "New", 1),
            ("Amelia Taylor", "14165550122", "English Speaking", "Wants to learn for a job interview", "Contacted", 3),
            ("Lucas Anderson", "14165550123", "Grade 10 Maths", "Preparing for final exams", "Converted", 6),
        ],
    },
    {
        "slug": "sharma-home-services", "name": "Sharma Home Services", "category": "Home Services",
        "currency": "INR", "timezone": "Asia/Kolkata", "date_format": "DMY",
        "timing": "Mon–Sun, 8 AM – 9 PM", "location": "Pune, India",
        "services": "AC Service ₹999|Plumbing Visit ₹499|Deep Cleaning ₹2,999|Electrician Visit ₹399|Water Purifier Service ₹799",
        "leads": [
            ("Priya Sharma", "919876543210", "AC Service", "AC not cooling, need a visit this weekend", "New", 0),
            ("Rahul Verma", "919812345678", "Plumbing Visit", "Kitchen tap is leaking", "Contacted", 1),
            ("Ananya Iyer", "919900011122", "Deep Cleaning", "Before Diwali cleaning for a 3BHK", "Converted", 4),
        ],
    },
]

# Pre-internationalization demo seed leads, so a live demo database can
# refresh its fictional sample rows on startup without touching real leads.
LEGACY_SEED_LEADS = {
    "glowcare-dental": [("Priya Sharma", "9876543210"), ("Aman Verma", "9812345678"),
                        ("Sneha Patel", "9900011122"), ("Rohit Kumar", "9765432109"),
                        ("Kavita Singh", "9654321098"), ("Arjun Mehta", "9543210987")],
    "stylekart-salon": [("Ananya Gupta", "9822011223"), ("Riya Khan", "9822033445"),
                        ("Meera Joshi", "9822055667")],
    "apex-coaching": [("Vikash Yadav", "9425011223"), ("Pooja Rani", "9425033445"),
                      ("Sandeep Tiwari", "9425055667")],
}


def parse_services(raw: str) -> list[dict]:
    out = []
    for part in raw.split("|"):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(.*?)\s*(?:₹|\$|£|€|CA\$|A\$|INR|USD|GBP|EUR|CAD|AUD)\s*([\d,]+)(\s*/\s*mo(?:nth)?)?$", part, re.I)
        if m:
            svc = {"name": m.group(1).strip(), "price": int(m.group(2).replace(",", ""))}
            if m.group(3):
                svc["suffix"] = "/mo"
            out.append(svc)
        else:
            out.append({"name": part, "price": 0})
    return out


def score_lead(service: str, message: str, services: list[dict]) -> tuple[int, str, list[str]]:
    """Rule-based score with plain reasons the owner can read.

    This is not machine learning and the dashboard never calls it that.
    """
    price = next((s["price"] for s in services if s["name"].lower() == service.lower()), 0)
    score, reasons = 10, []
    if service and service.lower() != "general enquiry":
        reasons.append(f"Asked about a specific service ({service})")
    if price >= 1000:
        score += 30; reasons.append("High-value service")
    elif price >= 250:
        score += 20; reasons.append("Mid/high-value service")
    elif price >= 100:
        score += 10
    text = message.lower()
    for kw, pts, why in [
            ("urgent", 25, "Said it is urgent"), ("dard", 20, "In pain / discomfort"),
            ("shaadi", 20, "Wedding coming up"), ("today", 15, "Wants it today"),
            ("aaj", 15, "Wants it today"), ("kal", 10, "Wants it tomorrow"),
            ("book", 15, "Asked to book"), ("appointment", 15, "Asked for an appointment"),
            ("slot", 10, "Asked for a slot"), ("emi", 10, "Asked about a payment plan"),
            ("installment", 10, "Asked about a payment plan"),
            ("payment plan", 10, "Asked about a payment plan"),
            ("demo", 10, "Asked for a demo class"), ("trial", 10, "Asked for a trial"),
            ("interview", 10, "Interview coming up"), ("exam", 10, "Exam coming up"),
            ("callback", 15, "Asked for a callback"), ("call karo", 15, "Asked for a callback")]:
        if kw in text:
            score += pts
            if why not in reasons:
                reasons.append(why)
    if len(message.strip()) >= 20:
        score += 5; reasons.append("Gave details in the message")
    score = min(score, 100)
    label = "hot" if score >= 55 else "warm" if score >= 35 else "cold"
    return score, label, reasons


ID_DDL = "SERIAL PRIMARY KEY" if IS_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"

LEADS_DDL = f"""
CREATE TABLE IF NOT EXISTS leads (
    id {ID_DDL},
    business_id INTEGER NOT NULL REFERENCES businesses(id),
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    service TEXT NOT NULL,
    message TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'New'
        CHECK (status IN ('New','Contacted','Follow-up','Qualified','Converted','Lost')),
    score INTEGER NOT NULL DEFAULT 0,
    score_label TEXT NOT NULL DEFAULT 'cold',
    score_reasons TEXT NOT NULL DEFAULT '[]',
    estimated_value INTEGER NOT NULL DEFAULT 0,
    follow_up_date TEXT,
    notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'website-chat',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)"""


def _migrate(conn: DB) -> None:
    """Bring an older database forward without losing leads.

    SQLite cannot widen a CHECK constraint, so a pre-2.1 leads table
    (only New/Contacted/Converted/Lost) is rebuilt in place. Postgres
    deployments start from the current schema, so there only missing
    columns are added (IF NOT EXISTS makes it a no-op when current).
    """
    if conn.is_pg:
        for col, ddl in [("currency", "TEXT NOT NULL DEFAULT 'USD'"),
                         ("timezone", "TEXT NOT NULL DEFAULT 'UTC'"),
                         ("date_format", "TEXT NOT NULL DEFAULT 'DMY'")]:
            conn.execute(f"ALTER TABLE businesses ADD COLUMN IF NOT EXISTS {col} {ddl}")
        for col, ddl in [("score_reasons", "TEXT NOT NULL DEFAULT '[]'"),
                         ("estimated_value", "INTEGER NOT NULL DEFAULT 0"),
                         ("follow_up_date", "TEXT"),
                         ("notes", "TEXT NOT NULL DEFAULT ''")]:
            conn.execute(f"ALTER TABLE leads ADD COLUMN IF NOT EXISTS {col} {ddl}")
        return
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='leads'").fetchone()
    if row and "Follow-up" not in row["sql"]:
        log.info("Migrating leads table to 2.1 schema")
        conn.executescript("""
            ALTER TABLE leads RENAME TO leads_old;
        """ + LEADS_DDL + f""";
            INSERT INTO leads(id,business_id,name,phone,service,message,status,score,
                              score_label,source,created_at,updated_at)
            SELECT id,business_id,name,phone,service,message,status,score,
                   score_label,source,created_at,updated_at FROM leads_old;
            DROP TABLE leads_old;
        """)
    bcols = {r["name"] for r in conn.execute("PRAGMA table_info(businesses)")}
    for col, ddl in [("currency", "TEXT NOT NULL DEFAULT 'USD'"),
                     ("timezone", "TEXT NOT NULL DEFAULT 'UTC'"),
                     ("date_format", "TEXT NOT NULL DEFAULT 'DMY'")]:
        if col not in bcols:
            conn.execute(f"ALTER TABLE businesses ADD COLUMN {col} {ddl}")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(leads)")}
    for col, ddl in [("score_reasons", "TEXT NOT NULL DEFAULT '[]'"),
                     ("estimated_value", "INTEGER NOT NULL DEFAULT 0"),
                     ("follow_up_date", "TEXT"),
                     ("notes", "TEXT NOT NULL DEFAULT ''")]:
        if col not in cols:
            conn.execute(f"ALTER TABLE leads ADD COLUMN {col} {ddl}")


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            f"""
            CREATE TABLE IF NOT EXISTS businesses (
                id {ID_DDL},
                slug TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                timing TEXT NOT NULL,
                location TEXT NOT NULL,
                services TEXT NOT NULL,
                currency TEXT NOT NULL DEFAULT 'USD',
                timezone TEXT NOT NULL DEFAULT 'UTC',
                date_format TEXT NOT NULL DEFAULT 'DMY',
                owner_password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """ + LEADS_DDL + f""";
            CREATE TABLE IF NOT EXISTS conversations (
                id {ID_DDL},
                business_id INTEGER NOT NULL REFERENCES businesses(id),
                user_message TEXT NOT NULL,
                bot_reply TEXT NOT NULL,
                intent TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS lead_interactions (
                id {ID_DDL},
                lead_id INTEGER NOT NULL REFERENCES leads(id),
                kind TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS setup_enquiries (
                id {ID_DDL},
                name TEXT NOT NULL,
                business_name TEXT NOT NULL,
                category TEXT NOT NULL,
                phone TEXT NOT NULL,
                email TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                website TEXT NOT NULL DEFAULT '',
                plan TEXT NOT NULL DEFAULT '',
                preferred_time TEXT NOT NULL DEFAULT '',
                requirements TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT 'setup',
                status TEXT NOT NULL DEFAULT 'New',
                created_at TEXT NOT NULL
            );
            """
        )
        _migrate(conn)
        conn.executescript("""
            CREATE INDEX IF NOT EXISTS idx_leads_biz_phone ON leads(business_id, phone);
            CREATE INDEX IF NOT EXISTS idx_leads_biz_status ON leads(business_id, status);
            CREATE INDEX IF NOT EXISTS idx_leads_biz_created ON leads(business_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_leads_followup ON leads(business_id, follow_up_date);
            CREATE INDEX IF NOT EXISTS idx_conv_biz_created ON conversations(business_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_interactions_lead ON lead_interactions(lead_id, created_at);
        """)
        # One active lead per business+phone, enforced by the database
        # so concurrent duplicate submissions cannot both insert.
        # Partial indexes work the same on SQLite and PostgreSQL. If an
        # old database already holds duplicates, log and continue —
        # dedupe logic still applies, startup must not die.
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_leads_active_phone"
                " ON leads(business_id, phone)"
                " WHERE status IN ('New','Contacted','Follow-up','Qualified')")
        except Exception:
            log.warning("Could not create unique active-lead index "
                        "(existing duplicates?); dedupe stays app-level.")
        now = now_utc()
        for biz in SEED_BUSINESSES:
            verb = "INSERT INTO" if IS_PG else "INSERT OR IGNORE INTO"
            conflict = " ON CONFLICT (slug) DO NOTHING" if IS_PG else ""
            cur = conn.execute(
                f"{verb} businesses(slug,name,category,timing,location,services,currency,timezone,date_format,owner_password_hash,created_at)"
                f" VALUES(?,?,?,?,?,?,?,?,?,?,?){conflict}",
                (biz["slug"], biz["name"], biz["category"], biz["timing"], biz["location"],
                 biz["services"], biz.get("currency", "USD"), biz.get("timezone", "UTC"),
                 biz.get("date_format", "DMY"),
                 hash_password(DEMO_PASSWORD, biz["slug"]), now.isoformat()),
            )
            if cur.rowcount:
                biz_id = cur.lastrowid
                services = parse_services(biz["services"])
                for name, phone, service, msg, status, days_ago in biz["leads"]:
                    score, label, reasons = score_lead(service, msg, services)
                    value = next((s["price"] for s in services if s["name"] == service), 0)
                    ts = (now - timedelta(days=days_ago)).isoformat()
                    conn.execute(
                        "INSERT INTO leads(business_id,name,phone,service,message,status,score,score_label,"
                        "score_reasons,estimated_value,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (biz_id, name, phone, service, msg, status, score, label,
                         json.dumps(reasons), value, ts, ts),
                    )
        if DEMO_MODE:
            # A visitor with the public demo password may edit demo
            # settings to try them; the shared demo must not stay
            # defaced. Reset seed businesses on every startup (and 1h
            # after a change, see get_business).
            for biz in SEED_BUSINESSES:
                conn.execute(
                    "UPDATE businesses SET name=?, category=?, timing=?, location=?, services=?,"
                    " currency=?, timezone=?, date_format=? WHERE slug=?",
                    (biz["name"], biz["category"], biz["timing"], biz["location"],
                     biz["services"], biz.get("currency", "USD"),
                     biz.get("timezone", "UTC"), biz.get("date_format", "DMY"), biz["slug"]))
                # Refresh only the known fictional legacy seed rows to the
                # international samples; visitor/real leads are untouched.
                row = conn.execute("SELECT id FROM businesses WHERE slug=?",
                                   (biz["slug"],)).fetchone()
                if not row:
                    continue
                services = parse_services(biz["services"])
                for (old_name, old_phone), (name, phone, service, msg, _st, _d) in zip(
                        LEGACY_SEED_LEADS.get(biz["slug"], []), biz["leads"]):
                    score, label, reasons = score_lead(service, msg, services)
                    value = next((s["price"] for s in services if s["name"] == service), 0)
                    conn.execute(
                        "UPDATE leads SET name=?, phone=?, service=?, message=?, score=?,"
                        " score_label=?, score_reasons=?, estimated_value=?"
                        " WHERE business_id=? AND name=? AND phone=?",
                        (name, phone, service, msg, score, label, json.dumps(reasons),
                         value, row["id"], old_name, old_phone))


init_db()


_demo_settings_changed: dict[str, float] = {}


def get_business(slug: str) -> dict:
    if DEMO_MODE:
        changed = _demo_settings_changed.get(slug)
        seed = next((b for b in SEED_BUSINESSES if b["slug"] == slug), None)
        if seed and changed and time.time() - changed > 3600:
            with db() as conn:
                conn.execute(
                    "UPDATE businesses SET name=?, category=?, timing=?, location=?, services=?,"
                    " currency=?, timezone=?, date_format=? WHERE slug=?",
                    (seed["name"], seed["category"], seed["timing"], seed["location"],
                     seed["services"], seed.get("currency", "USD"),
                     seed.get("timezone", "UTC"), seed.get("date_format", "DMY"), slug))
            _demo_settings_changed.pop(slug, None)
            log.info("Demo settings for %s auto-reset after 1h", slug)
    with db() as conn:
        row = conn.execute("SELECT * FROM businesses WHERE slug=?", (slug,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Business '{slug}' not found")
    return dict(row)


def public_business(biz: dict) -> dict:
    return {"slug": biz["slug"], "name": biz["name"], "category": biz["category"],
            "timing": biz["timing"], "location": biz["location"],
            "currency": biz_currency(biz), "timezone": str(biz.get("timezone") or "UTC"),
            "date_format": biz.get("date_format") if biz.get("date_format") in DATE_FORMATS else "DMY",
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
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    if x_admin_password and hmac.compare_digest(
            hash_password(x_admin_password, biz["slug"]), biz["owner_password_hash"]):
        return
    raise HTTPException(status_code=401, detail="Owner login required")


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request, bucket: str, limit: int) -> None:
    # Behind Render's proxy request.client is the proxy, so every visitor
    # would share one bucket and lock each other out. X-Forwarded-For's
    # first entry is the real client there.
    # Only trust X-Forwarded-For behind a known proxy (Render sets
    # RENDER=true; or set LEADMITRA_TRUST_PROXY=1). Directly exposed,
    # the header is attacker-controlled and would let anyone rotate
    # fake IPs to dodge the limit.
    trust_proxy = os.environ.get("RENDER") == "true" or \
        os.environ.get("LEADMITRA_TRUST_PROXY") == "1"
    forwarded = request.headers.get("x-forwarded-for", "") if trust_proxy else ""
    ip = forwarded.split(",")[0].strip() or \
        (request.client.host if request.client else "unknown")
    key = f"{bucket}:{ip}"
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
    # unsafe-inline is required by the single-file frontend (inline
    # script/style); everything else is locked to same-origin.
    # frame-ancestors 'self' stops clickjacking of the dashboard; the
    # embed widget is a <script>, not a frame, so embeds still work.
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'self'; base-uri 'self'")
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.scheme == "https" or \
            request.headers.get("x-forwarded-proto") == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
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


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500,
                        content={"error": {"code": 500, "message": "Something went wrong. Please try again."}})


def clean_phone(v: str) -> str:
    """International numbers: optional +, 7-15 digits (ITU E.164 range).
    Stored as digits only (country code included when given) so the
    same number dedupes and wa.me links work without forcing a prefix."""
    digits = re.sub(r"\D", "", v)
    if digits.startswith("00") and len(digits) > 9:
        digits = digits[2:]
    if not re.fullmatch(r"\d{7,15}", digits):
        raise ValueError("Enter a valid phone number with country code, e.g. +1 512 555 0101")
    return digits


class LoginIn(BaseModel):
    slug: str = Field(max_length=80)
    password: str = Field(max_length=128)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    # Conversation context the client keeps between messages, e.g.
    # {"last_service": "Root Canal"} so "kitna time lagega?" still works.
    context: dict = Field(default_factory=dict)


class LeadIn(BaseModel):
    name: str = Field(max_length=80)
    phone: str = Field(max_length=25)
    service: str = Field(max_length=120)
    # Latest chat intent, so an unsupported question cannot inherit a
    # stale service selection from an earlier enquiry.
    intent: str = Field(default="", max_length=40)
    message: str = Field(default="", max_length=500)
    source: str = Field(default="website-chat", max_length=40)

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
        return clean_phone(v)


class LeadUpdateIn(BaseModel):
    status: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=1000)
    follow_up_date: str | None = Field(default=None, max_length=10)


class SetupIn(BaseModel):
    name: str = Field(max_length=80)
    business_name: str = Field(max_length=120)
    category: str = Field(max_length=80)
    phone: str = Field(max_length=25)
    email: str = Field(default="", max_length=120)
    city: str = Field(default="", max_length=80)
    website: str = Field(default="", max_length=200)
    plan: str = Field(default="", max_length=40)
    preferred_time: str = Field(default="", max_length=80)
    requirements: str = Field(default="", max_length=1000)
    kind: str = Field(default="setup", max_length=20)  # setup | demo | trial
    consent: bool = False

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, v: str) -> str:
        return clean_phone(v)

    @field_validator("email")
    @classmethod
    def email_ok(cls, v: str) -> str:
        v = v.strip()
        if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("Enter a valid email address")
        return v

    @field_validator("name", "business_name")
    @classmethod
    def text_ok(cls, v: str) -> str:
        v = re.sub(r"[<>]", "", v).strip()
        if len(v) < 2:
            raise ValueError("This field is too short")
        return v


class SettingsIn(BaseModel):
    name: str = Field(max_length=120)
    timing: str = Field(max_length=120)
    location: str = Field(max_length=160)
    services: str = Field(max_length=1000)
    currency: str | None = Field(default=None, max_length=3)
    timezone: str | None = Field(default=None, max_length=60)
    date_format: str | None = Field(default=None, max_length=3)

    @field_validator("currency")
    @classmethod
    def currency_ok(cls, v):
        if v is None:
            return v
        v = v.strip().upper()
        if v not in CURRENCIES:
            raise ValueError("Currency must be one of INR, USD, GBP, EUR, CAD, AUD")
        return v

    @field_validator("timezone")
    @classmethod
    def timezone_ok(cls, v):
        if v is None:
            return v
        v = v.strip()
        try:
            ZoneInfo(v)
        except Exception:
            raise ValueError("Enter a valid timezone, e.g. America/Chicago or Asia/Kolkata")
        return v

    @field_validator("date_format")
    @classmethod
    def date_format_ok(cls, v):
        if v is None:
            return v
        v = v.strip().upper()
        if v not in DATE_FORMATS:
            raise ValueError("Date format must be DMY, MDY or YMD")
        return v


# ---------------------------------------------------------------- chat engine
# Customers write the way they speak: "RCT kitne ka hai", "daant saaf
# karwana hai", "दांत साफ करवाने का कितना लगता है". Aliases map that
# language to the owner's service list. Matching is phrase-first with
# word boundaries, so a shared word ("teeth") can never pick the wrong
# service — that bug sent "teeth whitening" customers the cleaning price.
SERVICE_ALIASES = {
    "teeth cleaning": ["daant saaf", "daant safai", "daanton ki safai", "teeth clean",
                       "cleaning", "safai karwana", "दांत साफ", "दांतों की सफाई", "सफाई"],
    "root canal": ["rct", "root canal treatment", "दांत की नस", "nas ka ilaaj"],
    "braces": ["ब्रेसेस", "daant ke taar", "teeth alignment"],
    "teeth whitening": ["whitening", "daant safed", "daant white", "दांत सफेद", "सफेद करवाना"],
    "dental implant": ["implant", "इम्प्लांट", "permanent nakli daant"],
    "haircut & styling": ["haircut", "hair cut", "baal katwana", "baal kaatna",
                          "ladies haircut", "बाल कटवाना", "हेयरकट"],
    "hair spa": ["बालों का स्पा", "hair treatment spa"],
    "keratin treatment": ["keratin", "केराटिन"],
    "bridal makeup": ["bridal", "dulhan makeup", "shaadi makeup", "दुल्हन मेकअप", "ब्राइडल"],
    "manicure & pedicure": ["manicure", "pedicure", "mani pedi", "मैनीक्योर", "पैडीक्योर"],
    "class 10 maths": ["class 10", "10th maths", "10th math", "dasvi", "maths", "math",
                       "कक्षा 10", "गणित"],
    "jee foundation": ["jee", "iit", "जेईई"],
    "neet biology": ["neet", "नीट"],
    "spoken english": ["english speaking", "angrezi bolna", "english seekhna", "स्पोकन इंग्लिश"],
    "class 12 physics": ["class 12", "12th physics", "physics", "फिजिक्स"],
    "grade 10 maths": ["grade 10", "10th grade maths", "10th grade math", "maths", "math"],
    "sat prep": ["sat", "sat preparation", "sat course", "sat tutoring"],
    "biology tutoring": ["biology", "bio tutoring"],
    "english speaking": ["spoken english", "english speaking course", "speaking english"],
    "grade 12 physics": ["grade 12", "12th grade physics", "physics"],
    "ac service": ["ac servicing", "air conditioner service", "ac repair", "ac not cooling"],
    "plumbing visit": ["plumber", "plumbing", "tap leaking", "leak repair"],
    "deep cleaning": ["home cleaning", "house cleaning", "full cleaning"],
    "electrician visit": ["electrician", "wiring", "switch repair"],
    "water purifier service": ["water purifier", "ro service", "purifier"],
}
# Words that appear in several service names and must never decide alone.
GENERIC_WORDS = {"teeth", "hair", "class", "treatment", "styling", "foundation",
                 "biology", "english", "makeup", "service", "course", "grade",
                 "prep", "tutoring", "speaking"}

HINDI_WORDS = {"kya", "hai", "hain", "chahiye", "kitna", "kitni", "kitne", "kab", "kahan",
               "mujhe", "karwana", "karwani", "batao", "milega", "milegi", "lagega",
               "hoga", "sakta", "sakti", "aap", "mera", "meri", "nahi", "aur", "bhi",
               "karna", "dena", "karo", "wala", "wali", "kaise", "kyu", "kyun",
               "dete", "deti", "hoga", "milegi", "chahiye"}


def normalize(text: str) -> str:
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^\w\s\u0900-\u097F]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _phrase_in(phrase: str, text: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text))


def match_services(message: str, services: list[dict]) -> list[tuple[dict, int]]:
    """Score every service against the message; best first.

    Exact name phrase > alias phrase > all name words > one distinctive
    word > close spelling. Shared words like "teeth" score nothing.
    """
    text = normalize(message)
    tokens = set(text.split())
    # Which words are distinctive to one service in this business?
    word_owners: dict[str, int] = defaultdict(int)
    for svc in services:
        for w in set(normalize(svc["name"]).split()):
            word_owners[w] += 1
    scored = []
    for svc in services:
        name = normalize(svc["name"])
        score = 0
        if _phrase_in(name, text):
            score = 100 + len(name)
        else:
            for alias in SERVICE_ALIASES.get(svc["name"].lower(), []):
                if _phrase_in(normalize(alias), text):
                    score = max(score, 90 + len(alias))
            name_words = [w for w in name.split() if w != "and"]
            if name_words and all(w in tokens for w in name_words):
                score = max(score, 80)
            for w in name_words:
                if w in tokens and len(w) > 3 and w not in GENERIC_WORDS \
                        and word_owners[w] == 1:
                    score = max(score, 60)
            if not score:  # spelling tolerance: "whitenng", "bridel"
                for w in name_words:
                    if len(w) >= 5 and w not in GENERIC_WORDS:
                        for tok in tokens:
                            if len(tok) >= 5 and difflib.SequenceMatcher(
                                    None, w, tok).ratio() >= 0.84:
                                score = max(score, 40)
        if score:
            scored.append((svc, score))
    return sorted(scored, key=lambda x: -x[1])


def usd(n: int) -> str:
    return fmt_money(n, "USD")


def money(svc: dict, biz: dict | None = None) -> str:
    return fmt_money(svc["price"], biz_currency(biz or {}), svc.get("suffix", ""))


def llm_fallback(biz: dict, message: str, hindi: bool) -> str | None:
    # Gemini is optional. No key / any error -> rule-based reply is used.
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    model = os.environ.get("GEMINI_MODEL", "gemini-1.5-flash")
    services = ", ".join(f"{s['name']} {money(s, biz)}" for s in parse_services(biz["services"]))
    prompt = (
        f"You are the friendly assistant for {biz['name']} ({biz['category']}) in {biz['location']}. "
        f"Timings: {biz['timing']}. Services: {services}. "
        f"Answer in {'Hindi (Roman script)' if hindi else 'English'} in under 60 words. "
        f"Never invent prices, services, discounts or availability. "
        f"Never give medical advice. Customer: {message}"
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


def chat_reply(biz: dict, message: str, context: dict | None = None) -> dict:
    context = context or {}
    raw = message.strip()
    text = normalize(raw)
    tokens = set(text.split())
    devanagari = bool(re.search(r"[\u0900-\u097F]", raw))
    hindi = devanagari or bool(tokens & HINDI_WORDS)
    services = parse_services(biz["services"])
    last_service = next((s for s in services
                         if s["name"].lower() == str(context.get("last_service", "")).lower()), None)

    def pick(en: str, hi: str, dev: str | None = None) -> str:
        if devanagari and dev:
            return dev
        return hi if hindi else en

    def out(reply: str, intent: str, ask_lead: bool = False, service: dict | None = None,
            suggestions: list[str] | None = None, keep_context: bool = False) -> dict:
        # Only an explicitly matched/related service stays in context.
        # Unrelated questions (timings, fallback, greeting...) clear the
        # previous service so a later "how much?" cannot resurrect a
        # stale enquiry the customer has moved on from.
        svc = service or (last_service if keep_context else None)
        return {"reply": reply, "intent": intent, "ask_lead": ask_lead,
                "service": service["name"] if service else None,
                "suggestions": suggestions or [],
                "context": {"last_service": svc["name"] if svc else None,
                            "last_intent": intent}}

    def has(*phrases: str) -> bool:
        return any(_phrase_in(normalize(p), text) for p in phrases)

    listing = ", ".join(f"{s['name']} {money(s, biz)}" for s in services)
    book_suggestions = [pick("I want to book", "Booking karni hai"),
                        pick("What are your timings?", "Timing kya hai?")]

    # Restart
    if has("restart", "start again", "phir se shuru", "dobara shuru", "reset"):
        return {"reply": pick(f"Sure, fresh start. Welcome to {biz['name']} — ask me about services, prices or timings.",
                              f"Bilkul, nayi shuruaat. {biz['name']} me swagat hai — service, price ya timing poochiye."),
                "intent": "restart", "ask_lead": False, "service": None,
                "suggestions": [], "context": {"last_service": None, "last_intent": "restart"}}

    # Human handoff — never pretend to be a person
    if has("human", "doctor se baat", "insaan se baat", "owner se baat", "staff se baat",
           "kisi se baat", "real person", "baat karni hai", "call me", "call karo",
           "phone karo", "number do", "contact number", "मुझे डॉक्टर से बात करनी है"):
        return out(pick("Of course. Share your name and phone number below and our team will call you back.",
                        "Bilkul. Neeche apna naam aur mobile number bhej dijiye, team aapko call kar legi.",
                        "बिल्कुल। नीचे अपना नाम और मोबाइल नंबर भेज दीजिए, टीम आपको कॉल कर लेगी।"),
                   "human_handoff", ask_lead=True, service=last_service)

    # Medical advice guard: symptoms + "what should I do" is not ours to answer
    if has("dawai", "medicine", "tablet", "sujan", "bleeding", "khoon", "infection") or \
            (has("dard") and has("kya karu", "kya karun", "ilaaj", "theek hoga")):
        return out(pick("I can't advise on treatment — the doctor needs to see it first. "
                        "Share your number and we will call you to fix a visit.",
                        "Ilaaj par main salah nahi de sakti — doctor ko pehle dekhna hoga. "
                        "Number bhej dijiye, visit fix karne ke liye call karenge."),
                   "medical_guard", ask_lead=True)

    if has("party makeup"):
        bridal = next((s for s in services if "bridal" in s["name"].lower()), None)
        extra = (f" Bridal Makeup is {money(bridal, biz)}." if bridal else "")
        return out(pick(f"Party makeup isn't in our price list, so I won't quote it.{extra} "
                        "Share your number and our team will confirm.",
                        f"Party makeup hamari price list me nahi hai, isliye daam nahi bolungi.{extra} "
                        "Number bhej dijiye, team confirm kar degi."),
                   "out_of_scope", ask_lead=True)

    matches = match_services(raw, services)
    strong = [m for m in matches if m[1] >= 80]
    matched_svc = matches[0][0] if matches and matches[0][1] >= 60 else last_service

    # Payment plan / discount / refund questions outrank the generic
    # service-price reply: "Can I pay for braces in installments?" is a payment
    # question, not a price question. Policies are never invented —
    # the team confirms on call. (Verified bug from external review.)
    svc_note_en = (f"For {matched_svc['name']} ({money(matched_svc, biz)}), "
                   if matched_svc else "")
    svc_note_hi = (f"{matched_svc['name']} ({money(matched_svc, biz)}) ke liye "
                   if matched_svc else "")
    if has("guarantee", "guaranteed", "pakka result", "result ki guarantee"):
        return out(pick(f"{svc_note_en}I can't guarantee a result or outcome from here, "
                        "and I won't promise one. Share your number and our team will "
                        "explain what they can and cannot commit to.",
                        f"{svc_note_hi}result ki guarantee main yahan se nahi de sakti, "
                        "aur vaada bhi nahi karungi. Number bhej dijiye, team saaf "
                        "batayegi ki kya commit kar sakte hain."),
                   "guarantee", ask_lead=True, service=matched_svc)
    if has("is my appointment confirmed", "is my booking confirmed", "booking confirmed",
           "appointment confirmed", "confirm ho gaya", "confirm hai kya"):
        return out(pick("Not yet. This chat takes a callback request, it does not confirm "
                        "a booking. Our team confirms the time on call. If you have not "
                        "left your number yet, share it below.",
                        "Abhi nahi. Ye chat callback request leti hai, booking confirm "
                        "nahi karti. Team call par time confirm karegi. Agar number "
                        "nahi diya hai to neeche bhej dijiye."),
                   "booking_status", ask_lead=True, service=matched_svc)
    if has("refund", "money back", "paisa wapas", "paise wapas", "advance wapas"):
        return out(pick(f"{svc_note_en}refund terms are confirmed by our team — I can't "
                        "promise a refund policy that isn't confirmed here. Share your "
                        "number and they will explain it clearly.",
                        f"{svc_note_hi}refund ki shartein team confirm karegi — jo policy "
                        "yahan confirm nahi hai, uska vaada nahi karungi. Number bhej "
                        "dijiye, wo saaf bata denge."),
                   "refund", ask_lead=True, service=matched_svc)
    if has("discount", "offer hai", "koi offer", "kam karo", "sasta", "छूट",
           "discount milega", "discount hai"):
        return out(pick(f"{svc_note_en}I don't have a discount to offer from here, and I "
                        "won't invent one. Share your number and our team will tell you "
                        "the best they can do.",
                        f"{svc_note_hi}yahan se main discount nahi de sakti, aur bana ke "
                        "bhi nahi bolungi. Number bhej dijiye, team best possible bata degi."),
                   "discount", ask_lead=True, service=matched_svc)
    if has("emi", "installment", "installments", "instalment", "instalments", "payment plan", "pay monthly", "kist", "किस्त", "payment", "pay kaise",
           "pay kar", "upi", "card se", "cash", "advance dena", "advance payment",
           "भुगतान", "किस्तों"):
        return out(pick(f"{svc_note_en}payment plan options are confirmed by our team "
                        "on call — I can't promise a payment plan or terms that "
                        "aren't confirmed here. Share your name and number below and "
                        "they will confirm the options for you.",
                        f"{svc_note_hi}EMI aur payment ke options team call par confirm "
                        "karegi — jo EMI plan ya payment terms yahan confirm nahi hain, "
                        "unka vaada nahi karungi. Neeche naam aur number bhej dijiye, "
                        "wo aapke liye options confirm kar denge.",
                        f"{svc_note_hi}EMI और payment के options टीम कॉल पर confirm करेगी — "
                        "जो यहाँ confirm नहीं है, उसका वादा नहीं करूँगी। नीचे नाम और नंबर "
                        "भेज दीजिए।"),
                   "payment", ask_lead=True, service=matched_svc)
    wants_price = has("price", "cost", "charge", "charges", "kitna", "kitni", "kitne",
                      "rate", "fees", "fee", "kharcha", "daam", "कितना", "कितनी", "फीस")
    wants_book = has("book", "booking", "appointment", "slot", "karwana", "karwani",
                     "chahiye", "visit", "aana hai", "aa sakta", "aa sakti", "बुक")

    # Comparison / two services in one message: answer both, invent nothing
    if len(strong) >= 2:
        (a, _), (b, _) = strong[0], strong[1]
        return out(pick(f"{a['name']} is {money(a, biz)} and {b['name']} is {money(b, biz)}. "
                        f"Together that is {fmt_money(a['price'] + b['price'], biz_currency(biz))}. "
                        "Which one would you like to book?",
                        f"{a['name']} {money(a, biz)} hai aur {b['name']} {money(b, biz)}. "
                        f"Dono mila ke {fmt_money(a['price'] + b['price'], biz_currency(biz))} hoga. "
                        "Kaunsi booking karni hai?"),
                   "comparison", ask_lead=True, service=a)

    # One clear service
    if matches and matches[0][1] >= 60 and (len(matches) == 1 or matches[0][1] - matches[1][1] >= 15):
        svc = matches[0][0]
        if wants_book and not wants_price:
            return out(pick(f"Sure, {svc['name']} ({money(svc, biz)}). Share your name and phone "
                            "number below — our team will call to confirm the time. "
                            "I can't confirm a slot from here.",
                            f"Bilkul, {svc['name']} ({money(svc, biz)}). Neeche naam aur mobile number "
                            "bhej dijiye — team call karke time confirm karegi. "
                            "Slot main yahan se confirm nahi kar sakti."),
                       "booking", ask_lead=True, service=svc)
        return out(pick(f"{svc['name']} is {money(svc, biz)}. Would you like to book? "
                        "Share your name and phone number and our team will call you back.",
                        f"{svc['name']} {money(svc, biz)} hai. Booking karni hai? Naam aur mobile "
                        "number bhej dijiye, team call kar legi.",
                        f"{svc['name']} {money(svc, biz)} है। बुकिंग करनी है? नाम और मोबाइल नंबर "
                        "भेज दीजिए, टीम कॉल कर लेगी।"),
                   "service_price", ask_lead=True, service=svc, suggestions=book_suggestions)

    # Ambiguous or low-confidence match: ask, don't guess a price
    if matches and matches[0][1] >= 40:
        names = [m[0]["name"] for m in matches[:2]]
        if len(names) == 2:
            return out(pick(f"Just to be sure — do you mean {names[0]} or {names[1]}?",
                            f"Pakka kar lun — aapka matlab {names[0]} hai ya {names[1]}?"),
                       "clarify", suggestions=names)
        svc = matches[0][0]
        return out(pick(f"Do you mean {svc['name']}? Tap below or type the service name.",
                        f"Kya aapka matlab {svc['name']} hai? Neeche tap kijiye ya service ka naam likhiye."),
                   "clarify", suggestions=[svc["name"]])

    # Follow-ups that lean on context: "kitna time lagega?", "kal available hai?"
    if has("kitna time", "time lagega", "time lagta", "duration", "kitni der"):
        if last_service:
            return out(pick(f"For {last_service['name']}, the exact time depends on your case — "
                            "our team will confirm on call. Share your number below.",
                            f"{last_service['name']} me kitna time lagega, ye aapke case par hai — "
                            "team call par confirm kar degi. Neeche number bhej dijiye."),
                       "followup_duration", ask_lead=True, service=last_service)
        return out(pick("Which service do you mean? " + listing + ".",
                        "Kaunsi service ke baare me? " + listing + "."),
                   "clarify", suggestions=[s["name"] for s in services[:3]])
    if not (has("appointment") and has("chahiye")) and \
            (has("slot milega", "slot hai", "kal aa", "aaj aa", "kal ka", "aaj ka", "appointment milega") or \
            (has("kal", "aaj", "tomorrow", "today") and has("hai", "milega", "possible", "available"))):
        svc_note = f" for {last_service['name']}" if last_service else ""
        return out(pick(f"I can't see live slots{svc_note}, so I won't promise one. "
                        "Share your name and number — our team will call and confirm availability.",
                        f"Live slot main nahi dekh sakti, isliye pakka wala jhooth nahi bolungi. "
                        "Naam aur number bhej dijiye — team call karke availability confirm karegi."),
                   "availability", ask_lead=True, service=last_service)
    if wants_price and last_service and len(tokens) <= 4:
        return out(pick(f"{last_service['name']} is {money(last_service, biz)}.",
                        f"{last_service['name']} {money(last_service, biz)} hai."),
                   "service_price", ask_lead=True, service=last_service)

    if has("home service", "ghar par", "ghar aa", "home visit"):
        return out(pick("Home service isn't in our listed services, so I can't confirm it. "
                        "Share your number and our team will check.",
                        "Home service hamari list me nahi hai, isliye confirm nahi kar sakti. "
                        "Number bhej dijiye, team check karke bata degi."),
                   "out_of_scope", ask_lead=True)
    if has("demo class", "demo milegi", "demo milega", "trial class", "free class"):
        return out(pick("Demo class requests go to our team — share your name and number "
                        "and they will call to fix a time.",
                        "Demo class ke liye team ko bolna padega — naam aur number bhej dijiye, "
                        "wo call karke time fix kar denge."),
                   "demo_request", ask_lead=True, service=last_service)
    if has("batch kab", "batch start", "admission", "join karna", "enroll"):
        return out(pick(f"Batch and admission details change, so our team confirms them on call. "
                        f"We are open {biz['timing']}. Share your number below.",
                        f"Batch aur admission ki jaankari badalti rehti hai, team call par confirm "
                        f"karti hai. Hum {biz['timing']} khule hain. Neeche number bhej dijiye."),
                   "admission", ask_lead=True, service=last_service)

    # Timings, with an honest Sunday answer based on the owner's timing text
    if has("time", "timing", "timings", "open", "khula", "khule", "hours", "sunday",
           "ravivaar", "kab khulta", "batch timing", "समय", "रविवार"):
        sunday_asked = has("sunday", "ravivaar", "रविवार")
        timing_l = biz["timing"].lower()
        if sunday_asked and ("all days" in timing_l or "daily" in timing_l):
            return out(pick(f"Yes, we are open on Sunday too. Timings: {biz['timing']}.",
                            f"Haan, Sunday ko bhi khula hai. Timing: {biz['timing']}."),
                       "timing", suggestions=book_suggestions)
        if sunday_asked and "mon" in timing_l:
            return out(pick(f"We are closed on Sunday. Timings: {biz['timing']}.",
                            f"Sunday ko band rehta hai. Timing: {biz['timing']}."),
                       "timing", suggestions=book_suggestions)
        return out(pick(f"We are open {biz['timing']}.", f"Hum {biz['timing']} khule hain.",
                        f"हम {biz['timing']} खुले हैं।"),
                   "timing", suggestions=book_suggestions)
    if has("where", "location", "address", "kahan", "kaha", "pata", "कहाँ", "पता"):
        return out(pick(f"We are at {biz['location']}.", f"Hum {biz['location']} par hain.",
                        f"हम {biz['location']} पर हैं।"),
                   "location", suggestions=book_suggestions)
    if has("services", "service kya", "kya kya hai", "what do you provide", "menu",
           "courses", "course available", "available hai kya"):
        return out(pick("Our services: ", "Hamari services: ", "हमारी services: ") + listing + ".",
                   "service_list", suggestions=[s["name"] for s in services[:3]])
    if wants_price:
        return out(pick("Which service? ", "Kaunsi service ka? ", "कौनसी service का? ") + listing + ".",
                   "price_list", suggestions=[s["name"] for s in services[:3]])
    if wants_book or has("callback", "enquiry", "inquiry"):
        return out(pick("Sure! Share your name, mobile number and the service you need — "
                        "we will confirm on call.",
                        "Bilkul! Naam, mobile number aur service bhej dijiye — call par confirm kar denge."),
                   "booking", ask_lead=True, service=last_service)
    if has("samajh nahi", "samajh ni", "nahi samjha", "confused", "समझ नहीं"):
        return out(pick("No problem. You can ask me a service price, our timings, or type "
                        "'book' and I will take your number for a callback.",
                        "Koi baat nahi. Service ka price poochiye, timing poochiye, ya 'book' "
                        "likhiye — main number leke callback karwa dungi."),
                   "help", suggestions=[s["name"] for s in services[:2]] + book_suggestions[:1])
    if has("thank", "thanks", "dhanyavaad", "shukriya", "धन्यवाद"):
        return out(pick("You're welcome! Anything else — a price, timings, or a booking?",
                        "Dhanyavaad! Aur kuch — price, timing, ya booking?"),
                   "thanks", service=last_service)
    if tokens & {"hi", "hello", "hey", "hlo", "namaste", "namaskar", "नमस्ते"} or \
            has("good morning", "good evening"):
        return out(pick(f"Hello! Welcome to {biz['name']}. Ask me about services, prices or "
                        "timings — or type 'book'.",
                        f"Namaste! {biz['name']} me swagat hai. Service, price ya timing "
                        "poochiye — ya 'book' likhiye."),
                   "greeting", suggestions=[s["name"] for s in services[:2]] + book_suggestions[:1])

    llm = llm_fallback(biz, raw, hindi)
    if llm:
        return out(llm, "llm", ask_lead=True)
    return out(pick("I can help with services, prices, timings and bookings. For anything "
                    "else, leave your number and our team will call you.",
                    "Main service, price, timing aur booking me madad kar sakti hu. Baaki ke "
                    "liye number chhod dijiye, team call kar legi."),
               "fallback", ask_lead=True,
               suggestions=[s["name"] for s in services[:2]] + book_suggestions[:1])


# --------------------------------------------------------------------- routes
@app.get("/")
def home():
    return FileResponse(ROOT / "frontend" / "index.html")


@app.get("/widget.js")
def widget_js():
    return FileResponse(ROOT / "frontend" / "widget.js",
                        media_type="application/javascript",
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/widget-test")
def widget_test():
    return FileResponse(ROOT / "frontend" / "widget-test.html")


@app.get("/api/health")
def health():
    try:
        with db() as conn:
            n = conn.execute("SELECT COUNT(*) AS c FROM businesses").fetchone()["c"]
    except Exception:
        log.exception("Health check: database unreachable")
        return JSONResponse(status_code=503, content={
            "status": "error", "app": "LeadMitra AI", "version": VERSION,
            "database": "postgresql" if IS_PG else "sqlite", "detail": "database unreachable"})
    return {"status": "ok", "app": "LeadMitra AI", "version": VERSION, "businesses": n,
            "database": "postgresql" if IS_PG else "sqlite",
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
def login(body: LoginIn, request: Request):
    rate_limit(request, "login", RATE_LOGIN)
    biz = get_business(body.slug)
    if not hmac.compare_digest(hash_password(body.password, biz["slug"]), biz["owner_password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong password")
    return {"token": make_token(biz["id"], biz["slug"]), "slug": biz["slug"],
            "business_name": biz["name"], "expires_in": TOKEN_TTL}


def do_chat(biz: dict, message: str, context: dict | None = None) -> dict:
    out = chat_reply(biz, message.strip(), context)
    with db() as conn:
        conn.execute(
            "INSERT INTO conversations(business_id,user_message,bot_reply,intent,created_at) VALUES(?,?,?,?,?)",
            (biz["id"], message.strip()[:500], out["reply"], out["intent"], now_utc().isoformat()))
    return out


@app.post("/api/businesses/{slug}/chat")
def chat(slug: str, body: ChatIn, request: Request):
    rate_limit(request, "chat", RATE_CHAT)
    return do_chat(get_business(slug), body.message, body.context)


def _log_interaction(conn, lead_id: int, kind: str, detail: str) -> None:
    conn.execute("INSERT INTO lead_interactions(lead_id,kind,detail,created_at) VALUES(?,?,?,?)",
                 (lead_id, kind, detail[:500], now_utc().isoformat()))


def _send_webhook(payload: dict) -> None:
    """Optional outbound webhook (n8n/Make/Zapier/Sheets/CRM via their
    webhook triggers). Off unless LEADMITRA_WEBHOOK_URL is set. Signed
    with HMAC-SHA256 when LEADMITRA_WEBHOOK_SECRET is set. Failures are
    logged, never break lead capture."""
    url = os.environ.get("LEADMITRA_WEBHOOK_URL", "").strip()
    if not url:
        return
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-LeadMitra-Event": payload["event"]}
    secret = os.environ.get("LEADMITRA_WEBHOOK_SECRET", "")
    if secret:
        headers["X-LeadMitra-Signature"] = "sha256=" + hmac.new(
            secret.encode(), body, hashlib.sha256).hexdigest()
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=4) as resp:
            resp.read()
    except Exception:
        log.warning("Lead webhook delivery failed", exc_info=True)


def _fire_webhook(biz: dict, result: dict, body: LeadIn) -> None:
    if not os.environ.get("LEADMITRA_WEBHOOK_URL"):
        return
    payload = {"event": "lead.updated" if result.get("deduped") else "lead.created",
               "business": biz["slug"], "lead_id": result.get("id"),
               "name": body.name, "phone": body.phone, "service": result.get("service", body.service),
               "message": body.message, "status": result.get("status"),
               "score": result.get("score"), "score_label": result.get("score_label"),
               "currency": biz_currency(biz)}
    threading.Thread(target=_send_webhook, args=(payload,), daemon=True).start()


def do_create_lead(biz: dict, body: LeadIn) -> dict:
    services = parse_services(biz["services"])
    # Snap the submitted service to the owner's exact name when possible,
    # and freeze today's price on the lead so later price edits do not
    # rewrite history in the pipeline numbers.
    match = next((s for s in services if s["name"].lower() == body.service.strip().lower()), None)
    service_name = match["name"] if match else body.service.strip()
    if body.intent in ("fallback", "out_of_scope", "llm"):
        # Latest question was unsupported/unrelated: never attach the
        # previous enquiry's service to this lead.
        service_name, match = "General Enquiry", None
    estimated = match["price"] if match else 0
    score, label, reasons = score_lead(service_name, body.message, services)
    now = now_utc()
    with db() as conn:
        existing = conn.execute(
            "SELECT * FROM leads WHERE business_id=? AND phone=? AND created_at>=? ORDER BY id DESC",
            (biz["id"], body.phone, (now - timedelta(hours=24)).isoformat())).fetchone()
        # A converted/lost lead is never silently reopened; a fresh
        # enquiry from that number starts a new lead instead.
        if existing and existing["status"] not in ("Converted", "Lost"):
            # Preserve the previous enquiry instead of overwriting it:
            # a repeat customer may have asked about two services.
            prev = (existing["message"] or "").strip()
            new_msg = body.message.strip()
            if existing["service"] != service_name:
                merged = (prev + f" | Also asked about {service_name}"
                          + (f": {new_msg}" if new_msg else "")).strip(" |")[:500]
            else:
                merged = new_msg or prev
            conn.execute(
                "UPDATE leads SET name=?, service=?, message=?, score=?, score_label=?,"
                " score_reasons=?, estimated_value=?, updated_at=? WHERE id=?",
                (body.name, service_name, merged, score, label,
                 json.dumps(reasons), estimated, now.isoformat(), existing["id"]))
            _log_interaction(conn, existing["id"], "repeat_enquiry",
                             f"{service_name}: {body.message.strip()}")
            result = {"id": existing["id"], "service": service_name, "status": existing["status"], "score": score,
                    "score_label": label, "score_reasons": reasons, "deduped": True,
                    "message": "We already have your enquiry — updated it. Our team will call you shortly."}
            _fire_webhook(biz, result, body)
            return result
        conn.execute("SAVEPOINT lead_insert")
        try:
            cur = conn.execute(
                "INSERT INTO leads(business_id,name,phone,service,message,score,score_label,"
                "score_reasons,estimated_value,source,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (biz["id"], body.name, body.phone, service_name, body.message.strip(),
                 score, label, json.dumps(reasons), estimated, body.source,
                 now.isoformat(), now.isoformat()))
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT lead_insert")
            # Unique active-lead index caught a concurrent duplicate
            # (or an older still-open lead). Update that lead instead
            # of creating a second active one.
            winner = conn.execute(
                "SELECT * FROM leads WHERE business_id=? AND phone=?"
                " AND status IN ('New','Contacted','Follow-up','Qualified')"
                " ORDER BY id DESC", (biz["id"], body.phone)).fetchone()
            if not winner:
                raise
            conn.execute(
                "UPDATE leads SET name=?, service=?, updated_at=? WHERE id=?",
                (body.name, service_name, now.isoformat(), winner["id"]))
            _log_interaction(conn, winner["id"], "repeat_enquiry",
                             f"{service_name}: {body.message.strip()}")
            result = {"id": winner["id"], "service": service_name, "status": winner["status"], "score": score,
                    "score_label": label, "score_reasons": reasons, "deduped": True,
                    "message": "We already have your enquiry — updated it. Our team will call you shortly."}
            _fire_webhook(biz, result, body)
            return result
        conn.execute("RELEASE SAVEPOINT lead_insert")
        lead_id = cur.lastrowid
        _log_interaction(conn, lead_id, "created", f"{service_name}: {body.message.strip()}")
    result = {"id": lead_id, "service": service_name, "status": "New", "score": score, "score_label": label,
            "score_reasons": reasons, "deduped": False,
            "message": "Callback request saved. This is not a confirmed booking — "
                       "our team will call you to confirm."}
    _fire_webhook(biz, result, body)
    return result


@app.post("/api/businesses/{slug}/leads", status_code=201)
def create_lead(slug: str, body: LeadIn, request: Request):
    rate_limit(request, "leads", RATE_LEADS)
    return do_create_lead(get_business(slug), body)


def lead_view(row: dict, biz: dict | None = None) -> dict:
    row = dict(row)
    try:
        row["score_reasons"] = json.loads(row.get("score_reasons") or "[]")
    except (ValueError, TypeError):
        row["score_reasons"] = []
    tz = biz_tz(biz or {})
    fmt = DATE_FORMATS.get((biz or {}).get("date_format"), DATE_FORMATS["DMY"])
    dt = datetime.fromisoformat(row["created_at"])
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    row["created_at_display"] = dt.astimezone(tz).strftime(fmt)
    row["created_at_ist"] = row["created_at_display"]  # legacy field name
    row["timezone"] = str(tz)
    today_ist = now_utc().astimezone(tz).date()
    row["follow_up_overdue"] = bool(
        row.get("follow_up_date") and row["status"] not in ("Converted", "Lost")
        and row["follow_up_date"] < today_ist.isoformat())
    row["follow_up_today"] = row.get("follow_up_date") == today_ist.isoformat() \
        and row["status"] not in ("Converted", "Lost")
    return row


@app.get("/api/businesses/{slug}/leads")
def list_leads(slug: str, authorization: str | None = Header(default=None),
               x_admin_password: str | None = Header(default=None),
               q: str = "", status: str = "", sort: str = "score",
               limit: int = 200, offset: int = 0):
    biz = get_business(slug)
    require_owner(biz, authorization, x_admin_password)
    sql = "SELECT * FROM leads WHERE business_id=?"
    args: list = [biz["id"]]
    if q:
        like = "ILIKE" if IS_PG else "LIKE"  # Postgres LIKE is case-sensitive
        sql += f" AND (name {like} ? OR phone {like} ? OR service {like} ? OR message {like} ?)"
        args += [f"%{q[:80]}%"] * 4
    if status:
        if status not in STATUSES:
            raise HTTPException(status_code=422, detail="Invalid status filter")
        sql += " AND status=?"
        args.append(status)
    order = {"score": "score DESC, id DESC", "newest": "created_at DESC, id DESC",
             "oldest": "created_at ASC, id ASC",
             "follow_up": "follow_up_date IS NULL, follow_up_date ASC, score DESC"}.get(
                 sort, "score DESC, id DESC")
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    with db() as conn:
        return [lead_view(dict(r), biz) for r in conn.execute(
            sql + f" ORDER BY {order} LIMIT ? OFFSET ?", (*args, limit, offset))]


@app.get("/api/leads/{lead_id}")
def read_lead(lead_id: int, authorization: str | None = Header(default=None),
              x_admin_password: str | None = Header(default=None)):
    with db() as conn:
        row = conn.execute(
            "SELECT l.*, b.slug, b.owner_password_hash FROM leads l"
            " JOIN businesses b ON b.id=l.business_id WHERE l.id=?", (lead_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lead not found")
        require_owner({"id": row["business_id"], "slug": row["slug"],
                       "owner_password_hash": row["owner_password_hash"]},
                      authorization, x_admin_password)
        history = [dict(r) for r in conn.execute(
            "SELECT kind, detail, created_at FROM lead_interactions WHERE lead_id=?"
            " ORDER BY id", (lead_id,))]
    view = lead_view({k: row[k] for k in row.keys() if k != "owner_password_hash"},
                     get_business(row["slug"]))
    view["history"] = history
    return view


@app.patch("/api/leads/{lead_id}")
def update_lead(lead_id: int, body: LeadUpdateIn,
                authorization: str | None = Header(default=None),
                x_admin_password: str | None = Header(default=None)):
    if body.status is not None and body.status not in STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status")
    if body.follow_up_date:
        try:
            datetime.strptime(body.follow_up_date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=422, detail="Follow-up date must be YYYY-MM-DD")
    with db() as conn:
        row = conn.execute(
            "SELECT l.business_id, b.slug, b.owner_password_hash FROM leads l"
            " JOIN businesses b ON b.id=l.business_id WHERE l.id=?", (lead_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lead not found")
        require_owner({"id": row["business_id"], "slug": row["slug"],
                       "owner_password_hash": row["owner_password_hash"]},
                      authorization, x_admin_password)
        sets, args = [], []
        for field in ("status", "notes", "follow_up_date"):
            value = getattr(body, field)
            if value is not None:
                sets.append(f"{field}=?")
                args.append(value if value != "" else None if field == "follow_up_date" else value)
        if sets:
            conn.execute(f"UPDATE leads SET {', '.join(sets)}, updated_at=? WHERE id=?",
                         (*args, now_utc().isoformat(), lead_id))
            _log_interaction(conn, lead_id, "updated",
                             ", ".join(f"{s.split('=')[0]} changed" for s in sets))
        updated = conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
        slug = row["slug"]
    return lead_view(dict(updated), get_business(slug))


@app.patch("/api/leads/{lead_id}/status")
def update_status(lead_id: int, body: LeadUpdateIn,
                  authorization: str | None = Header(default=None),
                  x_admin_password: str | None = Header(default=None)):
    if body.status is None:
        raise HTTPException(status_code=422, detail="Status is required")
    return update_lead(lead_id, body, authorization, x_admin_password)


def do_stats(biz: dict) -> dict:
    services = {s["name"].lower(): s["price"] for s in parse_services(biz["services"])}
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM leads WHERE business_id=?", (biz["id"],))]
        conversations = conn.execute(
            "SELECT COUNT(*) AS c FROM conversations WHERE business_id=?", (biz["id"],)).fetchone()["c"]
    total = len(rows)
    by_status = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    by_temp = {t: sum(1 for r in rows if r["score_label"] == t) for t in ("hot", "warm", "cold")}
    tz = biz_tz(biz)
    today_ist = now_utc().astimezone(tz).date()

    def value(r):
        # Frozen capture price first; current price only for old rows.
        return r["estimated_value"] or services.get(r["service"].lower(), 0)

    by_day, by_hour = [], defaultdict(int)
    def _local(iso):
        dt = datetime.fromisoformat(iso)
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(tz)
    ist_dates = [_local(r["created_at"]) for r in rows]
    for dt in ist_dates:
        by_hour[dt.hour] += 1
    for i in range(6, -1, -1):
        day = today_ist - timedelta(days=i)
        by_day.append({"date": day.isoformat(),
                       "count": sum(1 for dt in ist_dates if dt.date() == day)})
    top: dict[str, int] = defaultdict(int)
    for r in rows:
        top[r["service"]] += 1
    converted = by_status["Converted"]
    open_statuses = ("New", "Contacted", "Follow-up", "Qualified")
    return {
        "business": biz["slug"], "total_leads": total, "by_status": by_status,
        "by_temperature": by_temp,
        "new_leads": by_status["New"],
        "hot_leads": sum(1 for r in rows if r["score_label"] == "hot"
                         and r["status"] in open_statuses),
        "follow_ups_today": sum(1 for r in rows if r["follow_up_date"] == today_ist.isoformat()
                                and r["status"] in open_statuses),
        "follow_ups_overdue": sum(1 for r in rows if r["follow_up_date"]
                                  and r["follow_up_date"] < today_ist.isoformat()
                                  and r["status"] in open_statuses),
        "converted": converted,
        "lost": by_status["Lost"],
        "conversion_rate": round(100 * converted / total, 1) if total else 0,
        "top_services": [{"service": s, "c": c}
                         for s, c in sorted(top.items(), key=lambda x: -x[1])],
        "enquiries_by_hour": [{"hour": h, "c": by_hour[h]} for h in sorted(by_hour)],
        "leads_by_day": by_day,
        # Estimates from service prices — not money collected. The UI
        # labels them that way; there is no payment data in this system.
        "estimated_converted_revenue": sum(value(r) for r in rows if r["status"] == "Converted"),
        "estimated_revenue": sum(value(r) for r in rows if r["status"] == "Converted"),
        "pipeline_value": sum(value(r) for r in rows if r["status"] in open_statuses),
        "lost_value": sum(value(r) for r in rows if r["status"] == "Lost"),
        "conversations": conversations,
        "timezone": str(tz), "currency": biz_currency(biz),
    }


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
    fields = ["id", "name", "phone", "service", "message", "status", "score",
              "score_label", "estimated_value", "follow_up_date", "notes",
              "source", "created_at_ist"]
    with db() as conn:
        rows = [lead_view(dict(r), biz) for r in conn.execute(
            "SELECT * FROM leads WHERE business_id=? ORDER BY id DESC", (biz["id"],))]
    def csv_safe(value):
        # Spreadsheet formula injection: a lead named "=cmd|..." must
        # open as text, not execute. Prefix a single quote (OWASP).
        if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + value
        return value

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows({k: csv_safe(v) for k, v in row.items()} for row in rows)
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
        conn.execute(
            "UPDATE businesses SET name=?, timing=?, location=?, services=?,"
            " currency=?, timezone=?, date_format=? WHERE id=?",
            (body.name.strip(), body.timing.strip(), body.location.strip(),
             body.services.strip(), body.currency or biz_currency(biz),
             body.timezone or str(biz.get("timezone") or "UTC"),
             body.date_format or biz.get("date_format") or "DMY", biz["id"]))
    if DEMO_MODE:
        _demo_settings_changed[slug] = time.time()
    return public_business(get_business(slug))


# ------------------------------------------------------- setup enquiries
@app.post("/api/setup-enquiries", status_code=201)
def create_setup_enquiry(body: SetupIn, request: Request):
    rate_limit(request, "setup", RATE_LEADS)
    if not body.consent:
        raise HTTPException(status_code=422,
                            detail="Please tick the consent box so I can contact you")
    if body.kind not in ("setup", "demo", "trial"):
        raise HTTPException(status_code=422, detail="Invalid request type")
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO setup_enquiries(name,business_name,category,phone,email,city,website,"
            "plan,preferred_time,requirements,kind,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (body.name, body.business_name, body.category, body.phone, body.email.strip(),
             body.city.strip(), body.website.strip(), body.plan.strip(),
             body.preferred_time.strip(), body.requirements.strip(), body.kind,
             now_utc().isoformat()))
        enquiry_id = cur.lastrowid
    log.info("Setup enquiry %s (%s, %s)", enquiry_id, body.kind, body.category)
    return {"id": enquiry_id, "status": "New",
            "message": "Request received. Setup is manual right now — I will call you "
                       "myself, understand your business, and set everything up with you."}


@app.get("/api/setup-enquiries")
def list_setup_enquiries(x_setup_password: str | None = Header(default=None)):
    if SETUP_PASSWORD is None:
        raise HTTPException(status_code=503, detail=(
            "Setup list is locked: set LEADMITRA_SETUP_PASSWORD in the "
            "deployment environment to view setup requests. The public "
            "demo password never opens this list."))
    if not x_setup_password or not hmac.compare_digest(x_setup_password, SETUP_PASSWORD):
        raise HTTPException(status_code=401, detail="Setup admin password required")
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM setup_enquiries ORDER BY id DESC")]
    for r in rows:
        r["created_at_ist"] = to_ist(r["created_at"]).strftime("%d %b %Y, %I:%M %p")
    return rows


# ------------------------------------------------------------- legacy routes
DEFAULT_SLUG = "glowcare-dental"


@app.post("/api/chat")
def legacy_chat(body: ChatIn, request: Request):
    rate_limit(request, "chat", RATE_CHAT)
    return do_chat(get_business(DEFAULT_SLUG), body.message, body.context)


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
