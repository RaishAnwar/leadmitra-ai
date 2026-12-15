import os
import sys
import tempfile
from pathlib import Path

os.environ["LEADMITRA_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ["LEADMITRA_RATE_CHAT"] = "12"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from backend.main import app  # noqa: E402

client = TestClient(app)
DENTAL = "glowcare-dental"
SALON = "stylekart-salon"
COACHING = "apex-coaching"


def login(slug=DENTAL, password="demo123"):
    r = client.post("/api/auth/login", json={"slug": slug, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_health_reports_version_and_businesses():
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["version"] == "2.0.0"
    assert body["businesses"] == 3


def test_security_headers_present():
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" in r.headers


def test_structured_error_shape():
    r = client.get("/api/businesses/no-such-shop")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == 404
    assert "not found" in r.json()["error"]["message"]


def test_multi_business_listing_and_isolation():
    slugs = [b["slug"] for b in client.get("/api/businesses").json()]
    assert slugs == [DENTAL, SALON, COACHING]

    salon = client.get(f"/api/businesses/{SALON}").json()
    assert salon["name"] == "StyleKart Salon & Spa"
    assert {s["name"] for s in salon["services"]} >= {"Bridal Makeup"}

    # A salon lead must not appear in the dental dashboard.
    r = client.post(f"/api/businesses/{SALON}/leads", json={
        "name": "Isolation Test", "phone": "9000000001",
        "service": "Hair Spa", "message": ""})
    assert r.status_code == 201
    dental_leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
    assert all(l["phone"] != "9000000001" for l in dental_leads)
    salon_leads = client.get(f"/api/businesses/{SALON}/leads", headers=login(SALON)).json()
    assert any(l["phone"] == "9000000001" for l in salon_leads)


def test_chat_is_business_specific_and_bilingual():
    r = client.post(f"/api/businesses/{DENTAL}/chat",
                    json={"message": "Root canal ka price kya hai?"})
    assert "4,999" in r.json()["reply"] and r.json()["ask_lead"] is True
    r = client.post(f"/api/businesses/{SALON}/chat",
                    json={"message": "Bridal makeup ka price?"})
    assert "9,999" in r.json()["reply"]


def test_auth_token_flow_and_wrong_password():
    assert client.post("/api/auth/login",
                       json={"slug": DENTAL, "password": "wrong"}).status_code == 401
    assert client.get(f"/api/businesses/{DENTAL}/leads").status_code == 401
    # Token for one business cannot open another business's dashboard.
    assert client.get(f"/api/businesses/{SALON}/leads",
                      headers=login(DENTAL)).status_code == 401
    # Garbage token rejected.
    assert client.get(f"/api/businesses/{DENTAL}/leads",
                      headers={"Authorization": "Bearer garbage.token"}).status_code == 401
    # Legacy demo header still works.
    assert client.get(f"/api/businesses/{DENTAL}/leads",
                      headers={"X-Admin-Password": "demo123"}).status_code == 200


def test_lead_dedupe_within_24h():
    payload = {"name": "Dedupe User", "phone": "9000000002",
               "service": "Teeth Cleaning", "message": "first"}
    first = client.post(f"/api/businesses/{DENTAL}/leads", json=payload).json()
    second = client.post(f"/api/businesses/{DENTAL}/leads",
                         json={**payload, "service": "Braces", "message": "EMI chahiye"}).json()
    assert second["id"] == first["id"]
    assert second["deduped"] is True
    leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
    matches = [l for l in leads if l["phone"] == "9000000002"]
    assert len(matches) == 1 and matches[0]["service"] == "Braces"


def test_lead_scoring_hot_vs_cold():
    hot = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "Hot Lead", "phone": "9000000003", "service": "Braces",
        "message": "Shaadi hai, urgent appointment chahiye, EMI hai kya?"}).json()
    assert hot["score_label"] == "hot" and hot["score"] >= 55
    cold = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "Cold Lead", "phone": "9000000004", "service": "Teeth Cleaning",
        "message": ""}).json()
    assert cold["score_label"] == "cold" and cold["score"] < hot["score"]


def test_invalid_phone_and_xss_name_handling():
    r = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "Bad Phone", "phone": "12345", "service": "Braces"})
    assert r.status_code == 422 and "error" in r.json()
    r = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "<script>alert(1)</script>Ram", "phone": "9000000005",
        "service": "Teeth Cleaning", "message": ""})
    assert r.status_code == 201
    leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
    saved = next(l for l in leads if l["phone"] == "9000000005")
    assert "<" not in saved["name"] and ">" not in saved["name"]


def test_status_workflow_requires_owner():
    leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
    lead_id = leads[0]["id"]
    assert client.patch(f"/api/leads/{lead_id}/status",
                        json={"status": "Contacted"}).status_code == 401
    r = client.patch(f"/api/leads/{lead_id}/status",
                     json={"status": "Contacted"}, headers=login())
    assert r.json()["status"] == "Contacted"
    assert client.patch(f"/api/leads/{lead_id}/status",
                        json={"status": "Bogus"}, headers=login()).status_code == 422


def test_settings_change_reflected_in_chat():
    auth = login(COACHING)
    biz = client.get(f"/api/businesses/{COACHING}").json()
    services = "|".join(
        f"{s['name']} ₹{1299 if s['name'] == 'Spoken English' else s['price']:,}"
        for s in biz["services"])
    r = client.put(f"/api/businesses/{COACHING}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"],
        "location": biz["location"], "services": services})
    assert r.status_code == 200
    reply = client.post(f"/api/businesses/{COACHING}/chat",
                        json={"message": "Spoken English ka price kya hai?"}).json()["reply"]
    assert "1,299" in reply
    # Settings endpoint is owner-only.
    assert client.put(f"/api/businesses/{COACHING}/settings", json={
        "name": "X", "timing": "Y", "location": "Z",
        "services": "A ₹100"}).status_code == 401


def test_analytics_shape_and_revenue():
    client.post(f"/api/businesses/{DENTAL}/chat", json={"message": "timing kya hai?"})
    stats = client.get(f"/api/businesses/{DENTAL}/stats", headers=login()).json()
    for key in ("total_leads", "by_status", "conversion_rate", "top_services",
                "enquiries_by_hour", "leads_by_day", "estimated_revenue",
                "pipeline_value", "conversations"):
        assert key in stats, key
    assert len(stats["leads_by_day"]) == 7
    assert stats["total_leads"] >= 6
    # Two seeded converted Teeth Cleaning leads at ₹799 each.
    assert stats["estimated_revenue"] >= 1598
    assert stats["pipeline_value"] > 0
    assert stats["conversations"] >= 2  # chat calls above were logged


def test_csv_export_owner_only():
    assert client.get(f"/api/businesses/{DENTAL}/export.csv").status_code == 401
    r = client.get(f"/api/businesses/{DENTAL}/export.csv", headers=login())
    assert r.status_code == 200
    assert "score_label" in r.text.splitlines()[0]


def test_input_length_limits():
    r = client.post(f"/api/businesses/{DENTAL}/chat", json={"message": "x" * 501})
    assert r.status_code == 422


def test_chat_rate_limit():
    statuses = [client.post(f"/api/businesses/{DENTAL}/chat",
                            json={"message": "hello"}).status_code for _ in range(16)]
    assert 429 in statuses
