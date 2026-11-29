import pytest
from starlette.websockets import WebSocketDisconnect

from new.api import ws as ws_module
from new.api.ws import manager
from new.event_bridge import make_ws_callback
from test_scoping import make_run

ORIGIN = {"Origin": "http://localhost:3000"}


def auth(headers):
    return {"client_id": headers["X-Client-Id"]}


@pytest.mark.parametrize("status", ["completed", "partial", "failed", "stopped"])
def test_finished_run_sends_complete_then_closes_normally(client, alice, status):
    """Code 1000 is what tells the browser not to reconnect."""
    run_id = make_run(alice, status=status)
    with client.websocket_connect(f"/ws/new/runs/{run_id}", headers=ORIGIN) as ws:
        ws.send_json(auth(alice))
        msg = ws.receive_json()
        assert (msg["type"], msg["data"]["status"]) == ("complete", status)
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 1000


@pytest.mark.parametrize("status", ["completed", "partial", "failed", "stopped"])
def test_live_run_closes_normally_when_it_ends(client, alice, status):
    run_id = make_run(alice, status="running")
    with client.websocket_connect(f"/ws/new/runs/{run_id}", headers=ORIGIN) as ws:
        ws.send_json(auth(alice))
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"  # registered
        client.portal.call(make_ws_callback(run_id), "pipeline", status, "done")
        seen = []
        with pytest.raises(WebSocketDisconnect) as e:
            while True:
                seen.append(ws.receive_json()["type"])
    assert seen[-1] == "complete" and e.value.code == 1000
    assert run_id not in manager._connections


def refused(client, run_id, first, headers=ORIGIN):
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/new/runs/{run_id}", headers=headers) as ws:
            ws.send_text(first) if isinstance(first, str) else ws.send_json(first)
            ws.receive_json()
    return e.value.code == 1008


def test_other_users_are_refused(client, alice, bob):
    assert refused(client, make_run(alice), auth(bob))


@pytest.mark.parametrize("first", ["not json", "[]", "{}", '"x"', '{"client_id": 5}', '{"client_id": "x"}'])
def test_bad_auth_is_refused(client, alice, first):
    assert refused(client, make_run(alice), first)


@pytest.mark.parametrize("headers", [{}, {"Origin": "https://evil.example"}])
def test_bad_origin_is_refused(client, alice, headers):
    assert refused(client, make_run(alice), auth(alice), headers)


def test_silent_client_times_out(client, alice, monkeypatch):
    monkeypatch.setattr(ws_module, "AUTH_TIMEOUT_SECONDS", 0.05)
    with client.websocket_connect(f"/ws/new/runs/{make_run(alice)}", headers=ORIGIN) as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 1008


def test_stopping_a_run_closes_the_socket(client, alice, monkeypatch):
    run_id = make_run(alice, status="running")
    monkeypatch.setattr("new.api.runs.task_manager.stop_run", lambda _: True)
    with client.websocket_connect(f"/ws/new/runs/{run_id}", headers=ORIGIN) as ws:
        ws.send_json(auth(alice))
        ws.send_json({"type": "ping"})
        ws.receive_json()
        assert client.post(f"/api/new/runs/{run_id}/stop", headers=alice).status_code == 200
        msg = ws.receive_json()
        assert (msg["type"], msg["data"]["status"]) == ("complete", "stopped")
