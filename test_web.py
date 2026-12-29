"""Checks for the web UI page and the simple JSON /api/ask endpoint."""

from fastapi.testclient import TestClient

from bombifind_server import app


def main():
    client = TestClient(app)

    # GET / redirects to the UI.
    root = client.get("/", follow_redirects=False)
    assert root.status_code in (301, 302, 307, 308), root.status_code
    assert root.headers["location"].endswith("/ui")

    # GET /ui serves the built-in chat page.
    ui = client.get("/ui")
    assert ui.status_code == 200
    assert "text/html" in ui.headers["content-type"]
    assert "api/ask" in ui.text
    assert "/icon.png" in ui.text

    # GET /icon.png serves the icon.
    icon = client.get("/icon.png")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/png")

    # POST /api/ask with a good question.
    resp = client.post("/api/ask", json={"question": "How many customers do we have?"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "orders_count" in data["answer"] or "customer" in data["answer"], data
    assert data["sql"]
    assert isinstance(data["rows"], list)
    assert data["mode"] == "deterministic"
    assert data.get("explanation", "").startswith("In plain words:"), data

    # Alpha's persona and database-only scope on the JSON endpoint.
    hi = client.post("/api/ask", json={"question": "hi"}).json()
    assert hi["agent"] == "Alpha" and "Alpha" in hi["answer"], hi
    assert hi["sql"] == "" and hi["mode"] == "guard", hi
    off = client.post("/api/ask", json={"question": "What is the weather in Warsaw?"}).json()
    assert "only answer" in off["answer"].lower() and off["sql"] == "", off

    # POST /api/ask with a missing question.
    bad = client.post("/api/ask", json={})
    assert bad.status_code == 400, bad.text

    # POST /api/ask with invalid JSON.
    r = client.post("/api/ask", content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400, r.text

    print("WEB UI AND API/ASK CHECKS PASSED")


if __name__ == "__main__":
    main()
