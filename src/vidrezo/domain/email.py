from __future__ import annotations

import re

_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_address(value: str) -> bool:
    return bool(_ADDRESS.match(value.strip()))


def normalise(value: str) -> str:
    return value.strip().lower()
