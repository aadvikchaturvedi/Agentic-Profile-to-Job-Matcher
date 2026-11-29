import asyncio
import json
from datetime import datetime, timezone
from typing import Optional, Set

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlmodel import Session, col, select

from new.auth import owner_from_client_id
from new.config import settings
from new.db import engine
from new.models import RunEvent, Run

router = APIRouter(tags=["new-ws"])

AUTH_TIMEOUT_SECONDS = 5
TERMINAL_STATUSES = ("completed", "partial", "failed", "stopped")


class ConnectionManager:
    def __init__(self):
        self._connections: dict[str, Set[WebSocket]] = {}

    async def connect(self, run_id: str, ws: WebSocket):
        if run_id not in self._connections:
            self._connections[run_id] = set()
        self._connections[run_id].add(ws)
        # Send existing events on connect
        with Session(engine) as session:
            events = session.exec(
                select(RunEvent)
                .where(RunEvent.run_id == run_id)
                .order_by(col(RunEvent.timestamp))
            ).all()
        for e in events:
            try:
                await ws.send_json({
                    "type": "event",
                    "data": {
                        "agent": e.agent,
                        "status": e.status,
                        "message": e.message,
                        "timestamp": e.timestamp.isoformat(),
                    },
                })
            except Exception:
                pass

    async def disconnect(self, run_id: str, ws: WebSocket):
        if run_id in self._connections:
            self._connections[run_id].discard(ws)
            if not self._connections[run_id]:
                del self._connections[run_id]

    async def broadcast(self, run_id: str, agent: str, status: str, message: str):
        payload = {
            "type": "event",
            "data": {
                "agent": agent,
                "status": status,
                "message": message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        }
        if run_id in self._connections:
            dead = set()
            for ws in list(self._connections[run_id]):
                try:
                    await ws.send_json(payload)
                except Exception:
                    dead.add(ws)
            for ws in dead:
                self._connections[run_id].discard(ws)

    async def broadcast_complete(
        self, run_id: str, status: str, job_count: int, only: Optional[WebSocket] = None
    ):
        """Tell clients the run is over, then close normally so they don't reconnect."""
        payload = {
            "type": "complete",
            "data": {"run_id": run_id, "status": status, "job_count": job_count},
        }
        targets = [only] if only else list(self._connections.get(run_id, ()))
        for ws in targets:
            try:
                await ws.send_json(payload)
                await ws.close(code=1000)
            except Exception:
                pass
            await self.disconnect(run_id, ws)


manager = ConnectionManager()


@router.websocket("/ws/new/runs/{run_id}")
async def run_websocket(websocket: WebSocket, run_id: str):
    # CORS doesn't cover WebSockets, so check the origin here.
    if websocket.headers.get("origin") not in settings.allowed_origins:
        await websocket.close(code=1008)
        return
    # Browsers can't send custom headers on WebSockets, and URLs and
    # subprotocols end up in logs, so the ID is the first message instead.
    await websocket.accept()
    owner = None
    try:
        first = await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT_SECONDS)
        owner = owner_from_client_id(json.loads(first)["client_id"])
    except WebSocketDisconnect:
        return
    except (asyncio.TimeoutError, ValueError, KeyError, TypeError):
        pass
    with Session(engine) as session:
        run_obj = session.get(Run, run_id)
        allowed = bool(owner and run_obj and run_obj.owner_id == owner)
    if not allowed:
        await websocket.close(code=1008)
        return

    await manager.connect(run_id, websocket)

    # Re-read: the run may have finished while events were being replayed.
    with Session(engine) as session:
        run_obj = session.get(Run, run_id)
        final_status = run_obj.status if run_obj else "failed"
        job_count = run_obj.job_count if run_obj else 0
    if final_status in TERMINAL_STATUSES:
        await manager.broadcast_complete(run_id, final_status, job_count, only=websocket)
        return

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        await manager.disconnect(run_id, websocket)
    except Exception:
        await manager.disconnect(run_id, websocket)
