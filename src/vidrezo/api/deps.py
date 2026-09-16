from __future__ import annotations

from fastapi import Request
from psycopg_pool import ConnectionPool

from vidrezo.config import Config
from vidrezo.ports import Ports


def get_pool(request: Request) -> ConnectionPool:
    return request.app.state.pool


def get_ports(request: Request) -> Ports:
    return request.app.state.ports


def get_config(request: Request) -> Config:
    return request.app.state.config
