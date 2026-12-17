"""PostgreSQL path, exercised for real when an embedded Postgres is
available (pip install pgserver). Skips cleanly otherwise — CI and the
SQLite demo never need a database server.

The app reads DATABASE_URL at import time, so the smoke run happens in
a subprocess with its own environment, exactly like a Render deploy.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pgserver = pytest.importorskip("pgserver", reason="pgserver not installed")

ROOT = Path(__file__).resolve().parent.parent

SMOKE = textwrap.dedent("""
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)

    health = client.get("/api/health").json()
    assert health["status"] == "ok", health
    assert health["database"] == "postgresql", health
    assert health["businesses"] == 3, health  # seeded on first boot

    # Chat + lead capture + dedupe, ids coming back via RETURNING
    r = client.post("/api/businesses/glowcare-dental/chat",
                    json={"message": "Teeth whitening price?"})
    assert "5,999" in r.json()["reply"], r.text
    lead = {"name": "PG Test", "phone": "9876501234",
            "service": "Teeth Whitening", "message": "shaadi hai"}
    r1 = client.post("/api/businesses/glowcare-dental/leads", json=lead)
    assert r1.status_code == 201 and r1.json()["id"], r1.text
    r2 = client.post("/api/businesses/glowcare-dental/leads", json=lead)
    assert r2.json()["deduped"] is True and r2.json()["id"] == r1.json()["id"]

    token = client.post("/api/auth/login", json={
        "slug": "glowcare-dental", "password": "demo123"}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}

    # Case-insensitive search must work on Postgres too (ILIKE)
    found = client.get("/api/businesses/glowcare-dental/leads?q=pg test",
                       headers=auth).json()
    assert any(l["phone"] == "9876501234" for l in found), found

    stats = client.get("/api/businesses/glowcare-dental/stats", headers=auth).json()
    assert stats["total_leads"] >= 7, stats

    # Setup enquiry saved; list locked because no private setup
    # password is configured on this real-database deployment
    r = client.post("/api/setup-enquiries", json={
        "name": "Owner One", "business_name": "Test Clinic",
        "category": "Dental Clinic", "phone": "9876509999", "consent": True})
    assert r.status_code == 201 and r.json()["id"], r.text
    locked = client.get("/api/setup-enquiries",
                        headers={"x-setup-password": "demo123"})
    assert locked.status_code == 503, locked.text

    print("PG SMOKE OK")
""")


def test_postgres_end_to_end(tmp_path):
    server = pgserver.get_server(tmp_path / "pgdata")
    try:
        env = dict(os.environ)
        env["DATABASE_URL"] = server.get_uri()
        env["LEADMITRA_RATE_CHAT"] = "1000"
        env.pop("LEADMITRA_SETUP_PASSWORD", None)
        proc = subprocess.run([sys.executable, "-c", SMOKE], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "PG SMOKE OK" in proc.stdout
        # Second boot against the same database: schema + seed must be
        # idempotent (no duplicate businesses, leads survive).
        proc = subprocess.run([sys.executable, "-c", SMOKE], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stdout + proc.stderr
    finally:
        server.cleanup()
