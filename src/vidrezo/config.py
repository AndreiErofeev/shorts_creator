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

