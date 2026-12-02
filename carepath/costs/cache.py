from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from copy import deepcopy
from threading import RLock

from carepath.workflows.schemas import RoleCallResult


class PromptResultCache:
    def __init__(self, max_entries: int = 256):
        self.max_entries = max_entries
        self._items: OrderedDict[str, dict] = OrderedDict()
        self._lock = RLock()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(*, role: str, system_prompt: str, user_prompt: str, schema: dict) -> str:
        raw = json.dumps(
            {"role": role, "system": system_prompt, "user": user_prompt, "schema": schema},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return hashlib.sha256(raw).hexdigest()

    def get(self, key: str) -> RoleCallResult | None:
        with self._lock:
            value = self._items.get(key)
            if value is None:
                self.misses += 1
                return None
            self.hits += 1
            self._items.move_to_end(key)
            return RoleCallResult.model_validate(deepcopy(value))

    def put(self, key: str, value: RoleCallResult) -> None:
        with self._lock:
            self._items[key] = value.model_dump(mode="json")
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {
            "entries": len(self._items),
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": self.hits / total if total else 0,
        }


_PROMPT_CACHE = PromptResultCache()


def get_prompt_cache() -> PromptResultCache:
    return _PROMPT_CACHE
