"""Bounded, tenant-scoped cache for prepared retrieval + cited-context results.

Key  = sha256(firm_id | workspace_id | normalised query | document filter |
              workspace.index_version | retrieval config (model + algorithm version))
Size = CACHE_MAX_ENTRIES (LRU eviction); lifetime = CACHE_TTL_SECONDS.

Why results can never be stale or leak:
* The caller is authorised for (firm, workspace) BEFORE the cache is consulted.
* firm_id and workspace_id are inside the key, so another tenant can never compute it.
* index_version is bumped in the same transaction that publishes or removes a document, so a
  newly searchable document changes the key -> automatic MISS; old entries age out (TTL/LRU)
  and are also purged eagerly when a newer version is seen.
* Changing the embedding model or the algorithm version changes the key as well.
In production this would be Redis with the same key; per-process memory is enough here.
"""
from __future__ import annotations

import hashlib
import re
import threading

from cachetools import TTLCache

from ..config import settings

_cache: TTLCache = TTLCache(maxsize=settings.cache_max_entries, ttl=settings.cache_ttl_seconds)
_latest_version: dict[str, int] = {}
_lock = threading.Lock()
stats = {"hits": 0, "misses": 0, "purged": 0}


def normalise_query(q: str) -> str:
    q = q.lower().strip()
    q = re.sub(r"[^\w\s%./-]", " ", q)
    return re.sub(r"\s+", " ", q).strip()


def make_key(firm_id, workspace_id, query: str, document_id, index_version: int, config: str) -> str:
    raw = "|".join([str(firm_id), str(workspace_id), normalise_query(query), str(document_id or "*"), str(index_version), config])
    return hashlib.sha256(raw.encode()).hexdigest()


def get(key: str):
    with _lock:
        value = _cache.get(key)
        stats["hits" if value is not None else "misses"] += 1
        return value


def put(key: str, workspace_id, index_version: int, value) -> None:
    with _lock:
        ws = str(workspace_id)
        if _latest_version.get(ws, -1) < index_version:
            # a newer index exists for this workspace: drop entries built on older versions
            stale = [k for k, v in _cache.items() if v.get("_ws") == ws and v.get("_ver", -1) < index_version]
            for k in stale:
                _cache.pop(k, None)
            stats["purged"] += len(stale)
            _latest_version[ws] = index_version
        _cache[key] = {**value, "_ws": ws, "_ver": index_version}


def clear() -> None:
    with _lock:
        _cache.clear()
        _latest_version.clear()


def info() -> dict:
    with _lock:
        return {"entries": len(_cache), "max_entries": _cache.maxsize, "ttl_seconds": int(_cache.ttl), **stats}
