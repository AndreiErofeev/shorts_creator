from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from vidrezo.api.deps import get_config
from vidrezo.config import Config

router = APIRouter()


@router.get("/config")
def read_config(config: Config = Depends(get_config)) -> dict[str, Any]:
    return config.public
