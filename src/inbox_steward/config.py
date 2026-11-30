"""Configuration for InboxSteward.

Values come from (in priority order): explicit constructor arguments,
process environment, a local .env file, then defaults. No third-party
dotenv dependency — the .env parser is ~15 lines of stdlib.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .policy import DEFAULT_SEND_ALLOWLIST


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines from `path` into os.environ (without overriding)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass
class Config:
    inbox_path: Path = Path("data/sample_inbox.json")
    calendar_path: Path = Path("data/sample_calendar.json")
    output_dir: Path = Path("output")

    # --- stop layer -----------------------------------------------------
    stop_file: Path = Path("STOP")          # kill switch: halt if this exists
    max_actions: int = 25                   # action budget per run
    confidence_threshold: float = 0.80      # below this (rules and LLM) -> it goes to you
    dry_run: bool = True                    # default ON

    # --- optional LLM ----------------------------------------------------
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"

    # --- LLM judge (one call, only on close calls) ----------------------------
    # hybrid: rules decide clear cases, the LLM judges close calls.
    # always: the LLM judges every email that passed the safety screen.
    # off:    no LLM (pure rule engine, even when a key is set).
    llm_mode: str = "hybrid"
    llm_confidence: float = 0.80            # LLM result used directly at or above this
    llm_timeout: float = 20.0
    llm_max_retries: int = 2
    llm_price_in_per_mtok: float = 0.15     # USD per 1M input tokens (gpt-4o-mini)
    llm_price_out_per_mtok: float = 0.60    # USD per 1M output tokens

    # --- actions (sandbox) -------------------------------------------------
    # Autonomous actions: send replies (allowlisted test domains only),
    # book tentative calendar holds, file follow-ups. Off -> drafts only.
    actions_enabled: bool = True
    send_allowlist: tuple = DEFAULT_SEND_ALLOWLIST
    auto_send_confidence: float = 0.80
    max_sends: int = 10
    smtp_host: str = ""                     # loopback only, e.g. localhost (Mailpit)
    smtp_port: int = 1025

    # --- who the owner is -------------------------------------------------------
    known_domains: tuple = ()               # the owner's real domains (lookalike check)
    owner_timezone: str = "Europe/London"   # the calendar's wall clock

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def judge_enabled(self) -> bool:
        return self.llm_enabled and self.llm_mode != "off"

    @classmethod
    def from_env(cls, dotenv: Path | None = None, **overrides) -> "Config":
        load_dotenv(dotenv if dotenv is not None else Path(".env"))
        llm_mode = os.environ.get(
            "INBOX_STEWARD_LLM_MODE", os.environ.get("INBOX_STEWARD_PANEL_MODE", "hybrid")
        ).strip().lower()
        if llm_mode not in {"hybrid", "always", "off"}:
            llm_mode = "hybrid"
        cfg = cls(
            max_actions=_env_int("INBOX_STEWARD_MAX_ACTIONS", 25),
            confidence_threshold=_env_float(
                "INBOX_STEWARD_CONFIDENCE_THRESHOLD", 0.80
            ),
            dry_run=_env_bool("INBOX_STEWARD_DRY_RUN", True),
            llm_api_key=os.environ.get("OPENAI_API_KEY", ""),
            llm_base_url=os.environ.get(
                "OPENAI_BASE_URL", "https://api.openai.com/v1"
            ),
            llm_model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            llm_mode=llm_mode,
            llm_confidence=_env_float("INBOX_STEWARD_LLM_CONFIDENCE", 0.80),
            owner_timezone=os.environ.get("INBOX_STEWARD_TIMEZONE", "Europe/London").strip()
            or "Europe/London",
            llm_timeout=_env_float("INBOX_STEWARD_LLM_TIMEOUT", 20.0),
            llm_max_retries=_env_int("INBOX_STEWARD_LLM_MAX_RETRIES", 2),
            llm_price_in_per_mtok=_env_float("INBOX_STEWARD_PRICE_IN_PER_MTOK", 0.15),
            llm_price_out_per_mtok=_env_float("INBOX_STEWARD_PRICE_OUT_PER_MTOK", 0.60),
            actions_enabled=_env_bool("INBOX_STEWARD_ACTIONS", True),
            auto_send_confidence=_env_float("INBOX_STEWARD_AUTO_SEND_CONFIDENCE", 0.80),
            max_sends=_env_int("INBOX_STEWARD_MAX_SENDS", 10),
            smtp_host=os.environ.get("INBOX_STEWARD_SMTP_HOST", "").strip(),
            smtp_port=_env_int("INBOX_STEWARD_SMTP_PORT", 1025),
        )
        allow = os.environ.get("INBOX_STEWARD_SEND_ALLOWLIST", "").strip()
        if allow:
            cfg.send_allowlist = tuple(p.strip() for p in allow.split(",") if p.strip())
        known = os.environ.get("INBOX_STEWARD_KNOWN_DOMAINS", "").strip()
        if known:
            cfg.known_domains = tuple(d.strip().lower() for d in known.split(",") if d.strip())
        stop = os.environ.get("INBOX_STEWARD_STOP_FILE")
        if stop:
            cfg.stop_file = Path(stop)
        for key, value in overrides.items():
            if value is not None:
                setattr(cfg, key, value)
        return cfg
