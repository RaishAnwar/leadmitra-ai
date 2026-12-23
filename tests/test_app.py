import os
import sys
import tempfile
from pathlib import Path

os.environ["LEADMITRA_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ["LEADMITRA_RATE_CHAT"] = "1000"
os.environ["LEADMITRA_RATE_LOGIN"] = "1000"  # suite logs in many times
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from backend.main import app  # noqa: E402

client = TestClient(app)
DENTAL = "glowcare-dental"
SALON = "stylekart-salon"
COACHING = "apex-coaching"
HOME = "sharma-home-services"


def login(slug=DENTAL, password="demo123"):
    r = client.post("/api/auth/login", json={"slug": slug, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_health_reports_version_and_businesses():
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["version"] == "2.4.0"
    assert body["database"] == "sqlite"
    assert body["businesses"] == 4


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
    assert slugs == [DENTAL, SALON, COACHING, HOME]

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
    assert "$649" in r.json()["reply"] and r.json()["ask_lead"] is True
    r = client.post(f"/api/businesses/{SALON}/chat",
                    json={"message": "Bridal makeup ka price?"})
    assert "$250" in r.json()["reply"]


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
        f"{s['name']} ${129 if s['name'] == 'English Speaking' else s['price']:,}{s.get('suffix','')}"
        for s in biz["services"])
    r = client.put(f"/api/businesses/{COACHING}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"],
        "location": biz["location"], "services": services})
    assert r.status_code == 200
    reply = client.post(f"/api/businesses/{COACHING}/chat",
                        json={"message": "What is the English Speaking price?"}).json()["reply"]
    assert "$129" in reply
    # Restore the demo price so later tests see the seeded value.
    services = "|".join(
        f"{s['name']} ${99 if s['name'] == 'English Speaking' else s['price']:,}{s.get('suffix','')}"
        for s in biz["services"])
    client.put(f"/api/businesses/{COACHING}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"],
        "location": biz["location"], "services": services})
    # Settings endpoint is owner-only.
    assert client.put(f"/api/businesses/{COACHING}/settings", json={
        "name": "X", "timing": "Y", "location": "Z",
        "services": "A $100"}).status_code == 401


def test_analytics_shape_and_revenue():
    client.post(f"/api/businesses/{DENTAL}/chat", json={"message": "timing kya hai?"})
    stats = client.get(f"/api/businesses/{DENTAL}/stats", headers=login()).json()
    for key in ("total_leads", "by_status", "conversion_rate", "top_services",
                "enquiries_by_hour", "leads_by_day", "estimated_revenue",
                "pipeline_value", "conversations"):
        assert key in stats, key
    assert len(stats["leads_by_day"]) == 7
    assert stats["total_leads"] >= 6
    # Two seeded converted Teeth Cleaning leads at $129 each.
    assert stats["estimated_revenue"] >= 258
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


def test_chat_rate_limit(monkeypatch):
    import backend.main as main
    monkeypatch.setattr(main, "RATE_CHAT", 3)
    main._hits.clear()
    statuses = [client.post(f"/api/businesses/{DENTAL}/chat",
                            json={"message": "hello"}).status_code for _ in range(6)]
    assert 429 in statuses
    main._hits.clear()



# ---------------------------------------------------------- 2.1 audit fixes
def chat(slug, message, context=None):
    r = client.post(f"/api/businesses/{slug}/chat",
                    json={"message": message, "context": context or {}})
    assert r.status_code == 200, r.text
    return r.json()


def test_whitening_is_not_cleaning():
    # The verified bug: a shared word ("teeth") picked the wrong service.
    out = chat(DENTAL, "What is the price of teeth whitening?")
    assert "$299" in out["reply"] and "$129" not in out["reply"]
    assert out["service"] == "Teeth Whitening"
    out = chat(DENTAL, "Teeth cleaning charges?")
    assert "$129" in out["reply"] and out["service"] == "Teeth Cleaning"


def test_service_aliases_hinglish_and_devanagari():
    cases = [
        (DENTAL, "RCT kitne ka hai?", "Root Canal", "$649"),
        (DENTAL, "Daant saaf karwane ka kitna lagega?", "Teeth Cleaning", "$129"),
        (DENTAL, "दांत साफ करवाने का कितना लगता है?", "Teeth Cleaning", "$129"),
        (DENTAL, "Braces ka kharcha?", "Braces", "$2,499"),
        (SALON, "Haircut kitne ka hai?", "Haircut & Styling", "$45"),
        (SALON, "Bridal makeup charges?", "Bridal Makeup", "$250"),
        (SALON, "Hair spa ka price?", "Hair Spa", "$85"),
        (SALON, "Ladies haircut available hai?", "Haircut & Styling", "$45"),
        (COACHING, "What is the SAT Prep fee?", "SAT Prep", "$249/mo"),
        (COACHING, "Is biology tutoring available?", "Biology Tutoring", "$180/mo"),
        (COACHING, "Grade 10 maths fee?", "Grade 10 Maths", "$120/mo"),
        (COACHING, "Is English speaking available?", "English Speaking", "$99/mo"),
    ]
    for slug, q, service, price in cases:
        out = chat(slug, q)
        assert out["service"] == service, (q, out)
        assert price in out["reply"], (q, out)


def test_two_services_answered_together():
    out = chat(DENTAL, "Cleaning aur whitening dono ka kitna?")
    assert out["intent"] == "comparison"
    assert "$129" in out["reply"] and "$299" in out["reply"] and "$428" in out["reply"]


def test_unlisted_service_never_quoted():
    out = chat(SALON, "Party makeup aur bridal makeup me difference?")
    assert "$250" in out["reply"]            # bridal is listed
    assert "price list me nahi" in out["reply"]  # party makeup is not invented
    out = chat(SALON, "Home service dete ho?")
    assert out["intent"] == "out_of_scope" and out["ask_lead"] is True


def test_intents_from_the_brief():
    cases = [
        (DENTAL, "Sunday ko khula hai?", "timing", "band"),
        (SALON, "Sunday booking possible hai?", "timing", "khula"),
        (DENTAL, "Clinic kaha hai?", "location", "Austin, TX"),
        (DENTAL, "Mujhe doctor se baat karni hai.", "human_handoff", None),
        (DENTAL, "I want to talk to a human.", "human_handoff", None),
        (DENTAL, "Is there any discount?", "discount", None),
        (DENTAL, "Payment kaise kar sakte hain?", "payment", None),
        (COACHING, "Installment available hai?", "payment", None),
        (COACHING, "Demo class milegi?", "demo_request", None),
        (COACHING, "Batch kab start hoga?", "admission", None),
        (COACHING, "Admission ka process kya hai?", "admission", None),
        (DENTAL, "Aaj appointment mil sakta hai?", "availability", None),
        (DENTAL, "Kal ka slot available hai?", "availability", None),
        (DENTAL, "Hlo", "greeting", None),
        (DENTAL, "Price?", "price_list", None),
        (DENTAL, "Kitna?", "price_list", None),
        (DENTAL, "Timing?", "timing", None),
        (DENTAL, "Number do", "human_handoff", None),
        (DENTAL, "Call me", "human_handoff", None),
        (DENTAL, "What services do you provide?", "service_list", None),
        (DENTAL, "Mujhe samajh nahi aaya.", "help", None),
        (DENTAL, "Thank you.", "thanks", None),
        (SALON, "Kal shaadi hai appointment chahiye.", "booking", None),
    ]
    for slug, q, intent, needle in cases:
        out = chat(slug, q)
        assert out["intent"] == intent, (q, out)
        if needle:
            assert needle in out["reply"], (q, out)


def test_availability_never_promises_a_slot():
    out = chat(DENTAL, "Kal available hai?")
    assert "confirm" in out["reply"]
    assert "booked" not in out["reply"].lower()


def test_conversation_context_followups():
    first = chat(DENTAL, "Root canal ka price?")
    assert first["context"]["last_service"] == "Root Canal"
    out = chat(DENTAL, "Kitna time lagega?", first["context"])
    assert out["intent"] == "followup_duration"
    assert "Root Canal" in out["reply"]
    # Without context the bot asks instead of guessing.
    out = chat(DENTAL, "Kitna time lagega?")
    assert out["intent"] == "clarify"
    # Restart clears context.
    out = chat(DENTAL, "restart", first["context"])
    assert out["context"]["last_service"] is None


def test_no_medical_advice():
    out = chat(DENTAL, "Daant me sujan hai, kaunsi dawai lun?")
    assert out["intent"] == "medical_guard"
    assert "dawai" not in out["reply"].lower().replace("dawai par", "")


def test_callback_service_preserved_end_to_end():
    out = chat(DENTAL, "Root canal ka price kya hai?")
    assert out["service"] == "Root Canal"  # form auto-selects this
    r = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "Callback User", "phone": "9000000010",
        "service": out["service"], "message": "callback chahiye"})
    assert r.status_code == 201
    leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
    saved = next(l for l in leads if l["phone"] == "9000000010")
    assert saved["service"] == "Root Canal"
    assert saved["estimated_value"] == 649
    assert saved["score_reasons"]  # explanation stored
    stats = client.get(f"/api/businesses/{DENTAL}/stats", headers=login()).json()
    assert any(t["service"] == "Root Canal" for t in stats["top_services"])


def test_setup_enquiry_flow_and_separation(monkeypatch):
    payload = {"name": "Owner One", "business_name": "Smile Dental",
               "category": "Dental Clinic", "phone": "9000000011",
               "email": "owner@example.com", "city": "Austin, TX",
               "plan": "Growth (scoped quote)", "kind": "setup", "consent": True,
               "preferred_time": "Shaam ko", "requirements": "2 chairs hain"}
    r = client.post("/api/setup-enquiries", json=payload)
    assert r.status_code == 201, r.text
    assert "manual" in r.json()["message"]
    # Consent is mandatory.
    assert client.post("/api/setup-enquiries",
                       json={**payload, "consent": False}).status_code == 422
    # Bad phone / email rejected.
    assert client.post("/api/setup-enquiries",
                       json={**payload, "phone": "123"}).status_code == 422
    assert client.post("/api/setup-enquiries",
                       json={**payload, "email": "not-an-email"}).status_code == 422
    # The public demo password must NEVER open the list: the live form
    # collects real phone numbers. Locked (503) until a private
    # LEADMITRA_SETUP_PASSWORD is configured.
    assert client.get("/api/setup-enquiries").status_code == 503
    assert client.get("/api/setup-enquiries",
                      headers={"X-Setup-Password": "demo123"}).status_code == 503
    import backend.main as main
    monkeypatch.setattr(main, "SETUP_PASSWORD", "private-test-pass")
    assert client.get("/api/setup-enquiries",
                      headers={"X-Setup-Password": "demo123"}).status_code == 401
    rows = client.get("/api/setup-enquiries",
                      headers={"X-Setup-Password": "private-test-pass"}).json()
    assert any(r["business_name"] == "Smile Dental" for r in rows)
    leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
    assert all(l["phone"] != "9000000011" for l in leads)


def test_widget_served_and_snippet_host_is_real():
    r = client.get("/widget.js")
    assert r.status_code == 200
    assert "attachShadow" in r.text            # CSS isolation
    assert "data-business" in r.text
    assert "leadmitra.ai/widget" not in r.text  # no fake domain anywhere
    page = client.get("/").text
    assert "leadmitra.ai/widget" not in page
    assert "location.origin" in page           # snippet uses the real host
    assert client.get("/widget-test").status_code == 200


def test_lead_crm_statuses_notes_followup():
    r = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "CRM User", "phone": "9000000012", "service": "Braces",
        "message": "EMI hai kya?"})
    lead_id = r.json()["id"]
    for status in ("Contacted", "Follow-up", "Qualified"):
        out = client.patch(f"/api/leads/{lead_id}", headers=login(),
                           json={"status": status})
        assert out.status_code == 200 and out.json()["status"] == status
    out = client.patch(f"/api/leads/{lead_id}", headers=login(), json={
        "notes": "Kal call karna hai", "follow_up_date": "2020-01-01"})
    body = out.json()
    assert body["notes"] == "Kal call karna hai"
    assert body["follow_up_overdue"] is True
    assert client.patch(f"/api/leads/{lead_id}", headers=login(),
                        json={"follow_up_date": "01-01-2020"}).status_code == 422
    assert client.patch(f"/api/leads/{lead_id}",
                        json={"status": "Lost"}).status_code == 401
    detail = client.get(f"/api/leads/{lead_id}", headers=login()).json()
    assert detail["history"], "interaction history recorded"
    # Filter + sort work server-side too.
    rows = client.get(f"/api/businesses/{DENTAL}/leads?status=Qualified&sort=newest",
                      headers=login()).json()
    assert all(r["status"] == "Qualified" for r in rows)


def test_converted_lead_not_silently_reopened():
    payload = {"name": "Done User", "phone": "9000000013",
               "service": "Teeth Cleaning", "message": ""}
    first = client.post(f"/api/businesses/{DENTAL}/leads", json=payload).json()
    client.patch(f"/api/leads/{first['id']}", headers=login(),
                 json={"status": "Converted"})
    second = client.post(f"/api/businesses/{DENTAL}/leads",
                         json={**payload, "service": "Braces"}).json()
    assert second["id"] != first["id"] and second["deduped"] is False
    leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
    old = next(l for l in leads if l["id"] == first["id"])
    assert old["status"] == "Converted"


def test_estimated_value_frozen_at_capture():
    r = client.post(f"/api/businesses/{SALON}/leads", json={
        "name": "Freeze User", "phone": "9000000014", "service": "Hair Spa",
        "message": ""})
    lead_id = r.json()["id"]
    auth = login(SALON)
    biz = client.get(f"/api/businesses/{SALON}").json()
    services = "|".join(
        f"{s['name']} ${120 if s['name'] == 'Hair Spa' else s['price']:,}"
        for s in biz["services"])
    client.put(f"/api/businesses/{SALON}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"],
        "location": biz["location"], "services": services})
    detail = client.get(f"/api/leads/{lead_id}", headers=auth).json()
    assert detail["estimated_value"] == 85  # capture price, not new price
    # Restore the demo price for other tests.
    services = "|".join(
        f"{s['name']} ${85 if s['name'] == 'Hair Spa' else s['price']:,}"
        for s in biz["services"])
    client.put(f"/api/businesses/{SALON}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"],
        "location": biz["location"], "services": services})


def test_stats_timezone_and_estimate_labels():
    stats = client.get(f"/api/businesses/{DENTAL}/stats", headers=login()).json()
    assert stats["timezone"] == "America/Chicago"
    assert stats["currency"] == "USD"
    for key in ("by_temperature", "new_leads", "hot_leads", "follow_ups_today",
                "follow_ups_overdue", "estimated_converted_revenue", "lost_value"):
        assert key in stats, key
    assert set(stats["by_status"]) == {"New", "Contacted", "Follow-up",
                                       "Qualified", "Converted", "Lost"}
    # A lead created "now" lands in today's bucket.
    client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "Today User", "phone": "9000000015", "service": "Braces",
        "message": ""})
    stats = client.get(f"/api/businesses/{DENTAL}/stats", headers=login()).json()
    assert stats["leads_by_day"][-1]["count"] >= 1


def test_score_reasons_explained():
    r = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "Reason User", "phone": "9000000016", "service": "Root Canal",
        "message": "Dard hai, urgent appointment chahiye aaj hi"})
    body = r.json()
    assert body["score_label"] == "hot"
    assert any("urgent" in x.lower() or "pain" in x.lower()
               for x in body["score_reasons"])


# ------------------------------------------------- 2.3 review-round fixes
def test_payment_emi_discount_refund_outrank_price():
    # Verified bug: this used to return only price + booking prompt.
    out = chat(DENTAL, "Can I pay for braces in installments?")
    assert out["intent"] == "payment"
    assert "payment plan" in out["reply"] and "$2,499" in out["reply"]
    assert "confirm" in out["reply"].lower() and out["ask_lead"] is True
    assert out["service"] == "Braces"
    # Hinglish + Devanagari variants.
    out = chat(DENTAL, "Braces kist par milega kya?")
    assert out["intent"] == "payment"
    out = chat(DENTAL, "ब्रेसेस किस्त पर मिलेगा क्या?")
    assert out["intent"] == "payment"
    # Discount and refund with a service named.
    out = chat(DENTAL, "Root canal par discount milega?")
    assert out["intent"] == "discount" and "$649" in out["reply"]
    out = chat(SALON, "Bridal makeup ka refund policy kya hai?")
    assert out["intent"] == "refund"
    # Plain price question still gets the price.
    out = chat(DENTAL, "Braces ka price kya hai?")
    assert out["intent"] == "service_price" and "$2,499" in out["reply"]


def test_csv_formula_injection_escaped():
    client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "=cmd|' /C calc'!A0", "phone": "9000000020",
        "service": "Braces", "message": "@SUM(1+1)"})
    text = client.get(f"/api/businesses/{DENTAL}/export.csv",
                      headers=login()).text
    assert "'=cmd" in text and "'@SUM" in text
    assert "\n=cmd" not in text


def test_tenant_token_cannot_cross_businesses():
    dental_auth = login(DENTAL)
    assert client.get(f"/api/businesses/{SALON}/leads",
                      headers=dental_auth).status_code == 401
    assert client.get(f"/api/businesses/{SALON}/stats",
                      headers=dental_auth).status_code == 401
    assert client.get(f"/api/businesses/{SALON}/export.csv",
                      headers=dental_auth).status_code == 401
    assert client.put(f"/api/businesses/{SALON}/settings", headers=dental_auth,
                      json={"name": "X", "timing": "Y", "location": "Z",
                            "services": "A $100"}).status_code == 401


def test_rate_limit_ignores_spoofed_forwarded_for(monkeypatch):
    import backend.main as main
    monkeypatch.setattr(main, "RATE_CHAT", 3)
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("LEADMITRA_TRUST_PROXY", raising=False)
    main._hits.clear()
    statuses = [
        client.post(f"/api/businesses/{DENTAL}/chat", json={"message": "hello"},
                    headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code
        for i in range(6)]
    assert 429 in statuses  # rotating fake IPs does not dodge the limit
    main._hits.clear()


def test_repeat_enquiry_preserves_previous_interest():
    payload = {"name": "Repeat User", "phone": "9000000021",
               "service": "Teeth Cleaning", "message": "Weekend slot chahiye"}
    first = client.post(f"/api/businesses/{DENTAL}/leads", json=payload).json()
    second = client.post(f"/api/businesses/{DENTAL}/leads", json={
        **payload, "service": "Braces", "message": "EMI hai kya?"}).json()
    assert second["id"] == first["id"] and second["deduped"] is True
    detail = client.get(f"/api/leads/{first['id']}", headers=login()).json()
    assert "Also asked about Braces" in detail["message"]
    assert "Weekend slot" in detail["message"]


def test_leads_pagination_params():
    rows = client.get(f"/api/businesses/{DENTAL}/leads?limit=2&offset=0",
                      headers=login()).json()
    assert len(rows) == 2
    rows2 = client.get(f"/api/businesses/{DENTAL}/leads?limit=2&offset=2",
                       headers=login()).json()
    assert {r["id"] for r in rows}.isdisjoint({r["id"] for r in rows2})


def test_demo_settings_auto_reset(monkeypatch):
    import backend.main as main
    assert main.DEMO_MODE is True  # test env: SQLite + demo123
    auth = login(COACHING)
    biz = client.get(f"/api/businesses/{COACHING}").json()
    client.put(f"/api/businesses/{COACHING}/settings", headers=auth, json={
        "name": "Hacked Coaching", "timing": biz["timing"],
        "location": biz["location"],
        "services": "|".join(f"{s['name']} ${s['price']:,}{s.get('suffix','')}" for s in biz["services"])})
    assert client.get(f"/api/businesses/{COACHING}").json()["name"] == "Hacked Coaching"
    # Simulate the 1-hour expiry.
    monkeypatch.setitem(main._demo_settings_changed, COACHING,
                        main.time.time() - 3601)
    assert client.get(f"/api/businesses/{COACHING}").json()["name"] == "Apex Coaching Academy"


def test_english_fallback_replies_in_english():
    r = client.post(f"/api/businesses/{COACHING}/chat",
                    json={"message": "Do you sell laptops or repair phones?"}).json()
    assert r["intent"] == "fallback"
    assert r["reply"].startswith("I can help")


def test_frontend_defines_render_switcher():
    html = client.get("/").text
    assert "function renderSwitcher()" in html
    assert 'id="switcher"' in html


def test_international_phone_and_usd_parsing():
    import backend.main as main
    # USD with monthly suffix, rupee still parses for old settings.
    assert main.parse_services("SAT Prep $249/mo|Cleaning ₹799") == [
        {"name": "SAT Prep", "price": 249, "suffix": "/mo"},
        {"name": "Cleaning", "price": 799}]
    # International numbers accepted and stored as digits with country code.
    for raw, stored in [("+1 (512) 555-0199", "15125550199"),
                        ("+44 20 7946 0958", "442079460958"),
                        ("+91 98765 43210", "919876543210"),
                        ("0061 2 5550 1234", "61255501234")]:
        r = client.post(f"/api/businesses/{DENTAL}/leads", json={
            "name": "Intl User", "phone": raw, "service": "Teeth Cleaning"})
        assert r.status_code == 201, (raw, r.text)
        leads = client.get(f"/api/businesses/{DENTAL}/leads", headers=login()).json()
        assert any(l["phone"] == stored for l in leads), raw
    # Same international number dedupes.
    again = client.post(f"/api/businesses/{DENTAL}/leads", json={
        "name": "Intl User", "phone": "+15125550199", "service": "Braces"}).json()
    assert again["deduped"] is True


def test_demo_businesses_are_international_usd():
    biz = {b["slug"]: b for b in client.get("/api/businesses").json()}
    assert biz[COACHING]["location"] == "Toronto, ON"
    assert biz[SALON]["location"] == "Denver, CO"
    assert biz[DENTAL]["location"] == "Austin, TX"
    sat = next(s for s in biz[COACHING]["services"] if s["name"] == "SAT Prep")
    assert sat["price"] == 249 and sat["suffix"] == "/mo"
    html = client.get("/").text
    assert "Bhopal" not in html and "Pune, India" in html  # Indian example is intentional
    assert "$49" in html


def chat(slug, message, context=None):
    r = client.post(f"/api/businesses/{slug}/chat",
                    json={"message": message, "context": context or {}})
    assert r.status_code == 200, r.text
    return r.json()


def test_international_and_indian_demo_businesses():
    biz = {b["slug"]: b for b in client.get("/api/businesses").json()}
    assert biz[DENTAL]["currency"] == "USD" and biz[DENTAL]["timezone"] == "America/Chicago"
    assert biz[HOME]["currency"] == "INR" and biz[HOME]["timezone"] == "Asia/Kolkata"
    assert "Pune" in biz[HOME]["location"]
    r = chat(HOME, "AC service ka price kya hai?")
    assert "₹999" in r["reply"] and r["service"] == "AC Service"
    r = chat(HOME, "Do you repair laptops?")
    assert r["intent"] == "fallback" and "leave your number" in r["reply"]


def test_currency_settings_gbp_and_validation():
    auth = login(SALON)
    biz = client.get(f"/api/businesses/{SALON}").json()
    services = "|".join(f"{s['name']} £{s['price']}" for s in biz["services"])
    r = client.put(f"/api/businesses/{SALON}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"], "location": "London, UK",
        "services": services, "currency": "GBP", "timezone": "Europe/London",
        "date_format": "DMY"})
    assert r.status_code == 200, r.text
    assert r.json()["currency"] == "GBP"
    assert "£250" in chat(SALON, "What is the bridal makeup price?")["reply"]
    bad = client.put(f"/api/businesses/{SALON}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"], "location": "London, UK",
        "services": services, "currency": "XXX"})
    assert bad.status_code == 422
    bad_tz = client.put(f"/api/businesses/{SALON}/settings", headers=auth, json={
        "name": biz["name"], "timing": biz["timing"], "location": "London, UK",
        "services": services, "timezone": "Mars/Olympus"})
    assert bad_tz.status_code == 422


def test_stale_service_context_clears_on_unrelated_question():
    first = chat(DENTAL, "What is the root canal price?")
    assert first["context"]["last_service"] == "Root Canal"
    second = chat(DENTAL, "What are your timings?", first["context"])
    assert second["intent"] == "timing"
    assert second["context"]["last_service"] is None
    third = chat(DENTAL, "How much is it?", second["context"])
    assert "Root Canal" not in third["reply"] or "Which service" in third["reply"]
    # Changing enquiry switches service immediately.
    changed = chat(DENTAL, "Actually, what about teeth whitening?", first["context"])
    assert changed["service"] == "Teeth Whitening" and "$299" in changed["reply"]


def test_guarantee_and_booking_confirmation_never_invented():
    r = chat(COACHING, "Do you guarantee my child will pass?")
    assert r["intent"] == "guarantee" and "can't guarantee" in r["reply"]
    r = chat(DENTAL, "Is my appointment confirmed?")
    assert r["intent"] == "booking_status" and "does not confirm" in r["reply"]
    r = chat(DENTAL, "Book a cleaning tomorrow at 10, guaranteed slot please")
    assert "confirmed" not in r["reply"].lower().replace("can't confirm", "") \
        or "call to confirm" in r["reply"]


def test_ambiguous_incomplete_unsupported_questions():
    assert chat(DENTAL, "price?")["intent"] in ("price_list", "clarify")
    r = chat(DENTAL, "Do you do something for teeth?")
    assert r["intent"] in ("clarify", "fallback", "service_list")
    r = chat(SALON, "मुझे हेयरकट करवाना है, कितना लगेगा?")
    assert r["service"] == "Haircut & Styling"
    r = chat(COACHING, "asdf qwer zxcv")
    assert r["intent"] == "fallback"


def test_international_phones_and_dedupe():
    import backend.main as main; main._hits.clear()
    for phone in ["+44 20 7946 0958", "+61 2 5550 1234", "+91 98765 43210"]:
        r = client.post(f"/api/businesses/{HOME}/leads", json={
            "name": "Intl Test", "phone": phone, "service": "AC Service",
            "message": "test"})
        assert r.status_code == 201, (phone, r.text)
    again = client.post(f"/api/businesses/{HOME}/leads", json={
        "name": "Intl Test", "phone": "0044 20 7946 0958",
        "service": "Plumbing Visit", "message": "also this"})
    assert again.json()["deduped"] is True


def test_lead_webhook_fires_when_configured(monkeypatch):
    import backend.main as main
    main._hits.clear()
    sent = []
    monkeypatch.setenv("LEADMITRA_WEBHOOK_URL", "https://example.invalid/hook")
    monkeypatch.setattr(main, "_send_webhook", lambda payload: sent.append(payload))
    # _fire_webhook runs in a thread calling _send_webhook by name at
    # call time through module globals, so join briefly via polling.
    import time as _time
    r = client.post(f"/api/businesses/{COACHING}/leads", json={
        "name": "Webhook Test", "phone": "+1 416 555 0199",
        "service": "SAT Prep", "message": "trial class"})
    assert r.status_code == 201
    for _ in range(50):
        if sent:
            break
        _time.sleep(0.05)
    assert sent and sent[0]["event"] in ("lead.created", "lead.updated")
    assert sent[0]["business"] == COACHING and sent[0]["currency"] == "USD"


def test_setup_enquiries_locked_for_public():
    r = client.get("/api/setup-enquiries")
    assert r.status_code in (401, 503)
    r2 = client.get("/api/setup-enquiries",
                    headers={"X-Setup-Password": "demo123"})
    assert r2.status_code in (401, 503)


def test_ac_then_laptop_clears_service_and_lead():
    first = chat(HOME, "AC service ka price kya hai?")
    assert first["service"] == "AC Service"
    assert first["context"]["last_service"] == "AC Service"
    second = chat(HOME, "Do you sell laptops?", first["context"])
    assert second["intent"] == "fallback"
    assert second["service"] is None
    assert second["context"]["last_service"] is None
    # Even if a stale form value is submitted, backend must not attach it.
    r = client.post(f"/api/businesses/{HOME}/leads", json={
        "name": "Stale Test", "phone": "+91 98111 22233",
        "service": "AC Service", "intent": second["intent"],
        "message": "Do you sell laptops?"})
    assert r.status_code == 201, r.text
    assert r.json()["service"] == "General Enquiry"
    leads = client.get(f"/api/businesses/{HOME}/leads", headers=login(HOME)).json()
    mine = [x for x in leads if x["phone"] == "919811122233"]
    assert mine and mine[0]["service"] == "General Enquiry"
    # Changing to another valid service updates selection.
    changed = chat(HOME, "What is the plumbing visit price?", first["context"])
    assert changed["service"] == "Plumbing Visit"
    assert changed["context"]["last_service"] == "Plumbing Visit"


def test_frontend_roi_preview_and_form_sync_hooks():
    html = client.get("/").text
    # ROI follows selected business currency; setup separated, not monthly.
    assert "syncRoiCurrency" in html and "roiState" in html
    assert "INR:{ticket:1000" in html
    assert "One-time setup cost (separate, not monthly)" in html
    assert "Payback period (estimate)" in html
    assert "from $49, agreed at setup" in html
    assert "ESTIMATED MONTHLY BENEFIT BEFORE ONE-TIME SETUP" in html
    # Dashboard preview is rendered per selected business.
    assert 'id="previewRows"' in html and "renderPreview" in html
    assert "previewTitle" in html and "Fictional sample data" in html
    # Form selection always syncs, clearing stale service to General.
    assert 'sel.value="General Enquiry"' in html
    assert "preselectService(out.service||null)" in html
