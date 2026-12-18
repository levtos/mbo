"""Private, atomic HA storage per account and calendar."""

from .dav import Failure
from .models import Snapshot


class Cache:
    def __init__(self, hass, entry, key):
        self.hass = hass
        self.key = f"mbo.{entry}.{key}"

    def store(self):
        from homeassistant.helpers.storage import Store

        return Store(self.hass, 1, self.key, private=True, atomic_writes=True)

    async def save(self, snapshot, blocked=None, error=None):
        data = {
            "key": self.key,
            "snapshot": snapshot.dump() if snapshot else None,
            "blocked": blocked,
            "error": error,
        }
        store = self.store()
        await store.async_save(data)
        if await self.store().async_load() != data:
            if blocked:
                await store.async_remove()
            raise Failure("storage_error")

    async def load(self, age, zone):
        try:
            data = await self.store().async_load()
            if data and data["key"] == self.key:
                snap = (
                    Snapshot.restore(data["snapshot"], age, zone)
                    if data["snapshot"]
                    else None
                )
                return snap, data["blocked"], data["error"]
        except ValueError, TypeError, KeyError, AttributeError:
            pass
        return None, None, None

    async def remove(self):
        await self.store().async_remove()
