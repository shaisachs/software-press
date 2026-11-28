from app import main


def test_openapi_spec_is_generated_on_request(client):
    resp = client.get("/openapi.json")

    assert resp.status_code == 200
    spec = resp.json()
    assert spec == main.app.openapi()
    assert "/jobs" in spec["paths"]
