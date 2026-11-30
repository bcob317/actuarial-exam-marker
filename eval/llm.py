"""Model calls for the evaluation: a response cache, direct calls and Batches API submission.

Every response is stored in `results/cache/responses.jsonl`, keyed by a hash of
the full request and a run index. Rerunning the evaluation replays the cache, so
the tables can be rebuilt without paying again, and a batch can be collected in
a later session. Delete the cache to force fresh calls.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from marker import REPO_ROOT
from marker.config import Config
from marker.judge import Usage

CACHE_PATH = REPO_ROOT / "results" / "cache" / "responses.jsonl"
PENDING_PATH = REPO_ROOT / "results" / "cache" / "pending_batches.json"
POLL_SECONDS = 30


class CacheMiss(RuntimeError):
    """The response is not in the cache and live calls are switched off."""


@dataclass(frozen=True)
class Reply:
    text: str
    stop_reason: str
    model: str
    usage: Usage
    batch: bool

    def cost(self, cfg: Config) -> float | None:
        price = cfg.pricing.get(self.model) or cfg.pricing.get(_strip_date(self.model))
        if price is None:
            return None
        u = self.usage
        per_million = (
            u.input_tokens * price["input"]
            + u.output_tokens * price["output"]
            + u.cache_read_input_tokens * price.get("cache_read", price["input"])
            + u.cache_creation_input_tokens * price.get("cache_write", price["input"])
        )
        return per_million / 1_000_000 * (cfg.batch_discount if self.batch else 1.0)


def _strip_date(model: str) -> str:
    head, _, tail = model.rpartition("-")
    return head if tail.isdigit() and len(tail) == 8 else model


def request_key(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _reply_from_message(message, batch: bool) -> Reply:
    text = next((b.text for b in message.content if b.type == "text"), "")
    u = message.usage
    usage = Usage(
        input_tokens=getattr(u, "input_tokens", 0) or 0,
        output_tokens=getattr(u, "output_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
    )
    return Reply(text, message.stop_reason or "", message.model, usage, batch)


class Responses:
    """Cached model responses, with live calls and batch submission for what is missing."""

    def __init__(self, path: Path = CACHE_PATH, live: bool = True, client=None) -> None:
        self.path = path
        self.live = live
        self._client = client
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, int], Reply] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    e = json.loads(line)
                    self._entries[(e["key"], e["index"])] = Reply(
                        e["text"], e["stop_reason"], e["model"], Usage(**e["usage"]), e["batch"]
                    )

    def _get_client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(max_retries=5)
        return self._client

    def has(self, params: dict, index: int) -> bool:
        return (request_key(params), index) in self._entries

    def _store(self, key: str, index: int, reply: Reply) -> None:
        with self._lock:
            self._entries[(key, index)] = reply
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "key": key, "index": index, "text": reply.text, "stop_reason": reply.stop_reason,
                    "model": reply.model, "usage": reply.usage.to_dict(), "batch": reply.batch,
                }, ensure_ascii=False) + "\n")

    def call(self, params: dict, index: int = 0) -> Reply:
        """The cached reply for this request and run index, or a live call that is then cached."""
        key = request_key(params)
        cached = self._entries.get((key, index))
        if cached is not None:
            return cached
        if not self.live:
            raise CacheMiss("response not in the cache; run without --cached-only to call the model")
        reply = _reply_from_message(self._get_client().messages.create(**params), batch=False)
        self._store(key, index, reply)
        return reply

    # ── Batches ──────────────────────────────────────────────────────────────

    def submit_batch(self, wanted: list[tuple[dict, int]], label: str) -> str | None:
        """Submit every request that is not cached yet as one batch. Returns the batch id, or None if nothing is missing."""
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request

        requests, index_of = [], {}
        for params, index in wanted:
            key = request_key(params)
            custom_id = f"{key[:40]}-{index}"
            if (key, index) in self._entries or custom_id in index_of:
                continue
            index_of[custom_id] = [key, index]
            requests.append(Request(custom_id=custom_id, params=MessageCreateParamsNonStreaming(**params)))
        if not requests:
            return None
        batch = self._get_client().messages.batches.create(requests=requests)
        pending = json.loads(PENDING_PATH.read_text()) if PENDING_PATH.exists() else {}
        pending[batch.id] = {"label": label, "requests": index_of}
        PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
        PENDING_PATH.write_text(json.dumps(pending, indent=1) + "\n")
        return batch.id

    def collect_batches(self, wait: bool = True, announce=print) -> dict[str, dict]:
        """Fetch the results of every pending batch into the cache. Returns counts per batch id."""
        if not PENDING_PATH.exists():
            return {}
        pending = json.loads(PENDING_PATH.read_text())
        client = self._get_client()
        report: dict[str, dict] = {}
        for batch_id in list(pending):
            info = pending[batch_id]
            while True:
                batch = client.messages.batches.retrieve(batch_id)
                if batch.processing_status == "ended" or not wait:
                    break
                c = batch.request_counts
                announce(f"batch {batch_id} ({info['label']}): {c.processing} processing, {c.succeeded} done")
                time.sleep(POLL_SECONDS)
            if batch.processing_status != "ended":
                report[batch_id] = {"label": info["label"], "status": batch.processing_status}
                continue
            counts = {"label": info["label"], "status": "ended", "succeeded": 0, "failed": 0}
            for result in client.messages.batches.results(batch_id):
                if result.result.type == "succeeded" and result.custom_id in info["requests"]:
                    key, index = info["requests"][result.custom_id]
                    self._store(key, index, _reply_from_message(result.result.message, batch=True))
                    counts["succeeded"] += 1
                else:
                    counts["failed"] += 1   # left out of the cache: a later live call or batch fills it
            report[batch_id] = counts
            del pending[batch_id]
            PENDING_PATH.write_text(json.dumps(pending, indent=1) + "\n")
        return report
