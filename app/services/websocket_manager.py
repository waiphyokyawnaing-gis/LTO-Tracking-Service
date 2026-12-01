import json, asyncio, logging
from typing import Dict, List, Set, Optional
from fastapi import WebSocket
import redis.asyncio as aioredis
from app.config import settings

logger = logging.getLogger(__name__)

class ConnectionManager:
    REDIS_CHANNEL = "lto_location_updates"

    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.lto_subscribers: Dict[int, Set[WebSocket]] = {}
        self.redis_client: Optional[aioredis.Redis] = None
        self.pubsub: Optional[aioredis.client.PubSub] = None
        self.listener_task: Optional[asyncio.Task] = None

    async def startup(self):
        try:
            self.redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
            self.pubsub = self.redis_client.pubsub()
            await self.pubsub.subscribe(self.REDIS_CHANNEL)
            self.listener_task = asyncio.create_task(self._pubsub_listener())
        except Exception as e:
            logger.warning(f"Redis connection skipped/failed: {e}")

    async def shutdown(self):
        if self.listener_task:
            self.listener_task.cancel()
        if self.pubsub:
            await self.pubsub.close()
        if self.redis_client:
            await self.redis_client.close()

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def publish_location_update(self, lto_id: int, payload: dict):
        message = json.dumps({"event": "location_update", "lto_id": lto_id, "data": payload})
        if self.redis_client:
            await self.redis_client.publish(self.REDIS_CHANNEL, message)
        else:
            await self._broadcast_local(message)

    async def _pubsub_listener(self):
        async for message in self.pubsub.listen():
            if message and message.get("type") == "message":
                await self._broadcast_local(message.get("data"))

    async def _broadcast_local(self, message_str: str):
        for connection in list(self.active_connections):
            try:
                await connection.send_text(message_str)
            except Exception:
                self.disconnect(connection)

ws_manager = ConnectionManager()