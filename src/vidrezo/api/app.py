from __future__ import annotations

from fastapi import FastAPI
from psycopg_pool import ConnectionPool

from vidrezo.api.routes import account as account_routes
from vidrezo.api.routes import admin as admin_routes
from vidrezo.api.routes import analysis as analysis_routes
from vidrezo.api.routes import auth as auth_routes
from vidrezo.api.routes import config as config_routes
from vidrezo.api.routes import invite as invite_routes
from vidrezo.api.routes import source_video as source_video_routes
from vidrezo.config import Config
from vidrezo.ports import Ports


def create_app(*, pool: ConnectionPool, ports: Ports, config: Config) -> FastAPI:
    app = FastAPI(title="Vidrezo")
    app.state.pool = pool
    app.state.ports = ports
    app.state.config = config
    app.include_router(config_routes.router)
    app.include_router(auth_routes.router)
    app.include_router(invite_routes.router)
    app.include_router(source_video_routes.router)
    app.include_router(analysis_routes.router)
    app.include_router(account_routes.router)
    app.include_router(admin_routes.router)
    return app
