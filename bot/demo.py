"""Тестовый HTTP API с данными в памяти."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx

AREAS = ("Юг-2", "Асанбай", "Джал")
BISHKEK = timezone(timedelta(hours=6))


class DemoAPI:
    def __init__(self):
        self.subscriptions: dict[int, str] = {}
        self.outages: list[dict] = []
        self.seen: set[tuple[int, int]] = set()
        self.notification_lock = asyncio.Lock()
        self.add_outage(AREAS[0])

    def add_outage(self, area: str) -> None:
        starts = datetime.now(BISHKEK).replace(second=0, microsecond=0) + timedelta(hours=1)
        self.outages.append({
            "id": len(self.outages) + 1,
            "utility": "water",
            "area": area,
            "starts_at": starts.isoformat(),
            "ends_at": (starts + timedelta(hours=2)).isoformat(),
        })

    def request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET":
            if path == "/api/areas":
                return httpx.Response(200, json=[{"name": name} for name in AREAS])
            if path == "/api/outages":
                area = request.url.params.get("area")
                return httpx.Response(200, json=[event for event in self.outages if area is None or event["area"] == area])
            if path == "/api/bot/notifications/pending":
                pending = [
                    {"chat_id": chat_id, "outage": event}
                    for chat_id, area in self.subscriptions.items()
                    for event in self.outages
                    if event["area"] == area and (chat_id, event["id"]) not in self.seen
                ]
                return httpx.Response(200, json=pending)
        if path.startswith("/api/bot/subscriptions/"):
            chat_id = int(path.rsplit("/", 1)[-1])
            if request.method == "GET":
                return httpx.Response(200, json={"area": self.subscriptions.get(chat_id)})
            if request.method == "PUT":
                area = json.loads(request.content)["area"]
                if area not in AREAS:
                    return httpx.Response(422, json={"detail": "Неизвестный район"})
                if self.subscriptions.get(chat_id) != area:
                    self.subscriptions[chat_id] = area
                    self.seen.update((chat_id, event["id"]) for event in self.outages if event["area"] == area)
                return httpx.Response(204)
            if request.method == "DELETE":
                self.subscriptions.pop(chat_id, None)
                return httpx.Response(204)
        if request.method == "POST" and path == "/api/bot/notifications/ack":
            data = json.loads(request.content)
            self.seen.add((data["chat_id"], data["outage_id"]))
            return httpx.Response(204)
        return httpx.Response(404)
