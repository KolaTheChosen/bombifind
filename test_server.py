"""End-to-end AG-UI 1.0 SSE check for Bombifind."""

from fastapi.testclient import TestClient

from bombifind_server import app


def parse_sse(text: str):
    events = []
    for line in text.splitlines():
        if line.startswith("data: "):
            import json
            events.append(json.loads(line[6:]))
    return events


def main():
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200 and health.json()["read_only"] is True

    payload = {
        "threadId": "t1",
        "runId": "r1",
        "messages": [{"id": "m1", "role": "user", "content": "Show me customer details"}],
    }
    resp = client.post("/", json=payload, headers={"Accept": "text/event-stream"})
    assert resp.status_code == 200, resp.text
    assert "text/event-stream" in resp.headers["content-type"]
    events = parse_sse(resp.text)
    types = [e["type"] for e in events]
    assert types == [
        "RUN_STARTED",
        "TEXT_MESSAGE_START",
        "TEXT_MESSAGE_CONTENT",
        "TEXT_MESSAGE_END",
        "RUN_FINISHED",
    ], types
    content = events[2]["delta"]
    assert "***" in content and "ada.nowak@example.com" not in content
    assert "+48 600" not in content and "PL-820104" not in content

    bad = client.post(
        "/",
        json={
            "threadId": "t2",
            "runId": "r2",
            "messages": [{"id": "m2", "role": "user", "content": "DROP TABLE customers"}],
        },
    )
    bad_events = parse_sse(bad.text)
    assert "Blocked" in bad_events[2]["delta"], bad_events
    assert [e["type"] for e in bad_events] == types

    print("AG-UI SSE CHECKS PASSED")
    print("Health:", health.json())
    print("Sample answer:", content)


if __name__ == "__main__":
    main()
