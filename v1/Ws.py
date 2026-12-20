"""WebSocket 处理"""
import json
import time
from collections.abc import Callable

from ErisPulse import sdk
from ErisPulse.Core.Bases import WebSocketConnection
from ErisPulse.Core.Bases.errors import WebSocketError
from starlette.websockets import WebSocketDisconnect

class ConnectionManager:
    sync_handler: Callable[[float, float], list[dict]]

    def __init__(self):
        self.active_connections: set[WebSocketConnection] = set()
        self.tokens: dict[str, str] = {}

    async def broadcast(self, message):
        for bot in tuple(self.active_connections):
            try:
                await bot.send_json(message)
            except (WebSocketError, WebSocketDisconnect, OSError, RuntimeError):
                self.active_connections.discard(bot)


manager = ConnectionManager()


@sdk.router.ws("v1", "/blacklist/ws")
async def chat(ws: WebSocketConnection):
    botid = manager.tokens.get(ws.query_params.get("token"))
    if not botid:
        await ws.send_json({"msg": "无效的Token", "data": {}})
        await ws.close()
        return

    await ws.send_json({"event": "connected", "data": {"msg": "success", "yourId": botid, "yourid": botid}})
    manager.active_connections.add(ws)
    try:
        while True:
            text = await ws.receive_text()
            try:
                message = json.loads(text)
            except (ValueError, RecursionError):
                continue

            if not isinstance(message, dict) or message.get("event") != "data_sync":
                continue

            data = message.get("data")
            since = data.get("since") if isinstance(data, dict) else None
            now = time.time()
            if type(since) not in (int, float) or not 0 <= since <= now:
                await ws.send_json({"event": "data_sync", "msg": "since参数错误", "data": {}})
                continue

            await ws.send_json({
                "event": "data_sync",
                "data": {
                    "syncTime": now,
                    "blacklist": manager.sync_handler(since, now),
                },
            })
    finally:
        manager.active_connections.discard(ws)