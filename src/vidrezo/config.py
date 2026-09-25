"""Loads the tunables the product is configured with (spec: config, not code)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).resolve().parent / "defaults.toml"


@dataclass(frozen=True)
class Config:
    public: dict[str, Any]
    server: dict[str, Any]

    def setting(self, *path: str) -> Any:
        value: Any = self.server
        for key in path:
            value = value[key]
        return value


def load_config(path: Path | None = None) -> Config:
    source = path or Path(os.environ.get("VIDREZO_CONFIG_PATH", DEFAULT_PATH))
    data = tomllib.loads(source.read_text(encoding="utf-8"))
    return Config(public=data.get("public", {}), server=data.get("server", {}))


REPO_ROOT = Path(__file__).resolve().parents[2]


def load_admin_emails(config: Config) -> frozenset[str]:
    """KAN-99 interim admin identity (KAN-122 replaces it): the normalised addresses in a
    TOML file git never tracks. Read per call, so editing the file needs no restart.
    Missing, unreadable or malformed means no admins -- fail closed."""
    from vidrezo.domain.email import normalise

    raw = os.environ.get("VIDREZO_ADMINS_PATH") or config.setting("admin", "allowlist_path")
    path = Path(raw) if Path(raw).is_absolute() else REPO_ROOT / raw
    try:
        emails = tomllib.loads(path.read_text(encoding="utf-8")).get("emails", [])
    except (OSError, tomllib.TOMLDecodeError):
        return frozenset()
    if not isinstance(emails, list):
        return frozenset()
    return frozenset(
        normalise(email) for email in emails if isinstance(email, str) and email.strip()
    )
