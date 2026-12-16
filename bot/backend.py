"""HTTP-контракт бота с FastAPI."""

import httpx


class Backend:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def _list(self, path: str, *, params: dict[str, str] | None = None) -> list[dict]:
        items = (await self.client.get(path, params=params)).raise_for_status().json()
        if not isinstance(items, list):
            raise ValueError("API должно вернуть список")
        return items

    async def areas(self) -> list[str]:
        return [item["name"] for item in await self._list("/api/areas")]

    async def outages(self, area: str | None = None) -> list[dict]:
        return await self._list("/api/outages", params={"area": area} if area else None)

    async def subscription_area(self, chat_id: int) -> str | None:
        response = await self.client.get(f"/api/bot/subscriptions/{chat_id}")
        return response.raise_for_status().json()["area"]

    async def subscribe(self, chat_id: int, area: str) -> None:
        response = await self.client.put(f"/api/bot/subscriptions/{chat_id}", json={"area": area})
        response.raise_for_status()

    async def unsubscribe(self, chat_id: int) -> None:
        response = await self.client.delete(f"/api/bot/subscriptions/{chat_id}")
        response.raise_for_status()

    async def pending(self) -> list[dict]:
        return await self._list("/api/bot/notifications/pending")

    async def acknowledge(self, chat_id: int, outage_id: int) -> None:
        response = await self.client.post(
            "/api/bot/notifications/ack", json={"chat_id": chat_id, "outage_id": outage_id}
        )
        response.raise_for_status()

    async def check(self) -> bool:
        """Проверяет рабочий API без записи в БД и отправки уведомлений."""
        ready = True
        checks = [
            ("/api/areas", self.areas),
            ("/api/outages", self.outages),
            ("/api/bot/notifications/pending", self.pending),
        ]
        for path, load in checks:
            try:
                rows = await load()
            except httpx.HTTPStatusError as error:
                print(f"FAIL {path} — HTTP {error.response.status_code}")
                ready = False
            except httpx.RequestError as error:
                print(f"FAIL {path} — {type(error).__name__}")
                ready = False
            except (ValueError, KeyError, TypeError):
                print(f"FAIL {path} — неожиданный формат ответа")
                ready = False
            else:
                print(f"OK   {path} — записей: {len(rows)}")
        return ready
