"""Token cost of a run, and the run log."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import REPO_ROOT
from .config import Config
from .judge import Usage

RUN_LOG_PATH = REPO_ROOT / "results" / "runs.jsonl"


def cost_usd(usage: Usage, cfg: Config) -> float | None:
    """Cost in US dollars at the configured list prices, or None if the model has no price."""
    if cfg.kind != "anthropic":
        return 0.0
    price = cfg.pricing.get(cfg.model)
    if price is None:
        return None
    per_million = (
        usage.input_tokens * price["input"]
        + usage.output_tokens * price["output"]
        + usage.cache_read_input_tokens * price.get("cache_read", price["input"])
        + usage.cache_creation_input_tokens * price.get("cache_write", price["input"])
    )
    total = per_million / 1_000_000
    return total * cfg.batch_discount if cfg.batch else total


def log_run(record: dict, path: Path | None = None) -> None:
    """Append one JSON line per marked answer: settings, token usage, cost and marks."""
    path = path or RUN_LOG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
