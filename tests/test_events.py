import asyncio
import itertools

import pytest

from .conftest import ev

URL = "/webhooks/call-events"

LIFECYCLE = [
    ev("e1", "initiated", "00:00"),
    ev("e2", "ringing", "00:05"),
    ev("e3", "in-progress", "00:10"),
    ev("e4", "completed", "00:30"),
]


async def post_all(client, events):
    for e in events:
        r = await client.post(URL, json=e)
        assert r.status_code == 200


async def test_in_order_reaches_completed(client):
    await post_all(client, LIFECYCLE)
    body = (await client.get("/calls/call_1")).json()
    assert body["status"] == "completed"
    assert body["is_terminal"] is True
    assert [e["event_id"] for e in body["events"]] == ["e1", "e2", "e3", "e4"]


async def test_completed_before_in_progress(client):
    await post_all(client, [LIFECYCLE[0], LIFECYCLE[3], LIFECYCLE[2], LIFECYCLE[1]])
    body = (await client.get("/calls/call_1")).json()
    assert body["status"] == "completed"
    assert body["status_event_id"] == "e4"
    # late events are kept in history, ordered by event time
    assert [e["event_id"] for e in body["events"]] == ["e1", "e2", "e3", "e4"]


async def test_exact_duplicate_is_idempotent(client):
    r1 = await client.post(URL, json=LIFECYCLE[0])
    r2 = await client.post(URL, json=LIFECYCLE[0])
    assert r1.json()["result"] == "accepted"
    assert r2.status_code == 200 and r2.json()["result"] == "duplicate"
    body = (await client.get("/calls/call_1")).json()
    assert len(body["events"]) == 1


async def test_stale_duplicate_does_not_regress(client):
    await post_all(client, LIFECYCLE)
    r = await client.post(URL, json=LIFECYCLE[2])  # redelivered in-progress
    assert r.json()["result"] == "duplicate"
    assert (await client.get("/calls/call_1")).json()["status"] == "completed"


@pytest.mark.parametrize("order", list(itertools.permutations(range(4))))
async def test_every_arrival_order_gives_same_state(client, order):
    await post_all(client, [LIFECYCLE[i] for i in order])
    body = (await client.get("/calls/call_1")).json()
    assert body["status"] == "completed"
    assert body["status_event_id"] == "e4"
    assert body["conflict"] is False
    assert len(body["events"]) == 4


@pytest.mark.parametrize("first_completed", [True, False])
async def test_terminal_conflict_is_deterministic_and_flagged(client, first_completed):
    done = ev("c", "completed", "00:30")
    fail = ev("f", "failed", "00:40")
    await post_all(client, [done, fail] if first_completed else [fail, done])
    body = (await client.get("/calls/call_1")).json()
    assert body["status"] == "completed"  # earlier timestamp wins either way
    assert body["conflict"] is True


async def test_same_status_different_event_ids(client):
    await post_all(client, [ev("a", "ringing", "00:05"), ev("b", "ringing", "00:06")])
    body = (await client.get("/calls/call_1")).json()
    assert body["status"] == "ringing"
    assert body["status_event_id"] == "a"
    assert len(body["events"]) == 2


async def test_calls_are_independent(client):
    await post_all(client, [ev("x1", "failed", "00:30", call_id="A"), ev("y1", "ringing", "00:05", call_id="B")])
    assert (await client.get("/calls/A")).json()["status"] == "failed"
    assert (await client.get("/calls/B")).json()["status"] == "ringing"


async def test_concurrent_deliveries_with_duplicates(client):
    events = LIFECYCLE * 12  # 48 posts, each event delivered 12 times
    results = await asyncio.gather(*(client.post(URL, json=e) for e in events))
    assert all(r.status_code == 200 for r in results)
    outcomes = [r.json()["result"] for r in results]
    assert outcomes.count("accepted") == 4
    assert outcomes.count("duplicate") == 44
    body = (await client.get("/calls/call_1")).json()
    assert body["status"] == "completed" and len(body["events"]) == 4


async def test_concurrent_reverse_order_race(client):
    # all four distinct events racing in parallel, many calls at once
    evs = [ev(f"{c}-{e['event_id']}", e["status"], e["timestamp"][14:19], call_id=c)
           for c in ("c1", "c2", "c3") for e in reversed(LIFECYCLE)]
    await asyncio.gather(*(client.post(URL, json=e) for e in evs))
    for c in ("c1", "c2", "c3"):
        assert (await client.get(f"/calls/{c}")).json()["status"] == "completed"


async def test_validation_errors(client):
    bad_status = {**LIFECYCLE[0], "status": "exploded"}
    naive_ts = {**LIFECYCLE[0], "timestamp": "2024-01-15T10:30:00"}
    missing = {"call_id": "c"}
    for payload in (bad_status, naive_ts, missing):
        assert (await client.post(URL, json=payload)).status_code == 422


async def test_unknown_call_404(client):
    assert (await client.get("/calls/nope")).status_code == 404


async def test_metadata_roundtrip(client):
    await client.post(URL, json={**LIFECYCLE[0], "metadata": {"carrier": "x", "n": 1}})
    body = (await client.get("/calls/call_1")).json()
    assert body["events"][0]["metadata"] == {"carrier": "x", "n": 1}
