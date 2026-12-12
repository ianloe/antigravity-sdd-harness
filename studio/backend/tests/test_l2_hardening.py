from fastapi.testclient import TestClient

from app import main


def test_l2_trusted_host_and_security_headers():
    client = TestClient(main.app, base_url="http://localhost:8080")

    r_ok = client.get("/api/health")
    assert r_ok.status_code == 200
    assert "content-security-policy" in r_ok.headers
    assert r_ok.headers.get("x-content-type-options") == "nosniff"
    assert r_ok.headers.get("x-frame-options") == "DENY"
    assert r_ok.headers.get("referrer-policy") == "no-referrer"

    r_bad_host = client.get("/api/health", headers={"Host": "evil.example.com"})
    assert r_bad_host.status_code == 400
