"""Loads config.toml: model, effort, number of samples and pricing."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import REPO_ROOT

DEFAULT_CONFIG_PATH = REPO_ROOT / "config.toml"
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
JUDGE_KINDS = ("anthropic", "stub")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    kind: str
    model: str
    effort: str
    samples: int
    max_tokens: int
    batch: bool
    profile: str | None = None
    pricing: dict[str, dict[str, float]] = field(default_factory=dict)
    batch_discount: float = 0.5
    # Feature switches (Phase 2). Each can be turned on or off on its own.
    evidence_required: bool = True
    extra_points: bool = False
    max_extra_marks: float = 1.0
    calibration_examples: int = 0
    spread_threshold: float = 1.0
    split_seed: int = 20261125
    train_fraction: float = 0.3
    drafting_model: str = "claude-opus-5-5"
    drafting_effort: str = "medium"

    def describe(self) -> dict:
        """The settings that identify a run, for logging next to every result."""
        return {
            "kind": self.kind,
            "model": self.model if self.kind == "anthropic" else "stub",
            "effort": self.effort,
            "samples": self.samples,
            "batch": self.batch,
            "profile": self.profile,
            "evidence_required": self.evidence_required,
            "extra_points": self.extra_points,
            "max_extra_marks": self.max_extra_marks,
            "calibration_examples": self.calibration_examples,
            "spread_threshold": self.spread_threshold,
        }


def load_config(path: Path | None = None, profile: str | None = None, **overrides) -> Config:
    """Read the config file, apply a named profile, then any explicit overrides.

    Overrides with a value of None are ignored, so CLI flags can be passed straight through.
    """
    path = path or DEFAULT_CONFIG_PATH
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    settings = dict(raw.get("judge", {}))
    if profile:
        profiles = raw.get("profiles", {})
        if profile not in profiles:
            raise ConfigError(f"Unknown profile {profile!r}. Available: {sorted(profiles) or 'none'}")
        settings.update(profiles[profile])
    settings.update(raw.get("features", {}))
    settings.update(raw.get("review", {}))
    splits = raw.get("splits", {})
    if profile:
        settings.update(raw["profiles"][profile])
    settings.update({k: v for k, v in overrides.items() if v is not None})

    missing = [k for k in ("kind", "model", "effort", "samples", "max_tokens") if k not in settings]
    if missing:
        raise ConfigError(f"{path.name} is missing [judge] settings: {', '.join(missing)}")

    cfg = Config(
        kind=settings["kind"],
        model=settings["model"],
        effort=settings["effort"],
        samples=int(settings["samples"]),
        max_tokens=int(settings["max_tokens"]),
        batch=bool(settings.get("batch", False)),
        profile=profile,
        pricing=raw.get("pricing", {}),
        batch_discount=float(raw.get("pricing_rules", {}).get("batch_discount", 0.5)),
        evidence_required=bool(settings.get("evidence_required", True)),
        extra_points=bool(settings.get("extra_points", False)),
        max_extra_marks=float(settings.get("max_extra_marks", 1.0)),
        calibration_examples=int(settings.get("calibration_examples", 0)),
        spread_threshold=float(settings.get("spread_threshold", 1.0)),
        split_seed=int(splits.get("seed", 20261125)),
        train_fraction=float(splits.get("train_fraction", 0.3)),
        drafting_model=str(overrides.get("drafting_model") or raw.get("drafting", {}).get("model", "claude-opus-5-5")),
        drafting_effort=str(raw.get("drafting", {}).get("effort", "medium")),
    )
    if cfg.kind not in JUDGE_KINDS:
        raise ConfigError(f"judge.kind must be one of {JUDGE_KINDS}, got {cfg.kind!r}")
    if cfg.effort not in EFFORT_LEVELS:
        raise ConfigError(f"judge.effort must be one of {EFFORT_LEVELS}, got {cfg.effort!r}")
    if cfg.samples < 1:
        raise ConfigError("judge.samples must be at least 1")
    if cfg.drafting_effort not in EFFORT_LEVELS:
        raise ConfigError(f"drafting.effort must be one of {EFFORT_LEVELS}, got {cfg.drafting_effort!r}")
    if not 0 <= cfg.calibration_examples <= 2:
        raise ConfigError("features.calibration_examples must be 0, 1 or 2")
    if cfg.max_extra_marks < 0 or not float(cfg.max_extra_marks * 2).is_integer():
        raise ConfigError("features.max_extra_marks must be a non-negative multiple of 0.5")
    if not 0 <= cfg.train_fraction < 1:
        raise ConfigError("splits.train_fraction must be at least 0 and below 1")
    return cfg


def with_overrides(cfg: Config, **changes) -> Config:
    return replace(cfg, **{k: v for k, v in changes.items() if v is not None})
