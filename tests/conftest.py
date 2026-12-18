import os
import shutil
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from tests.fakes import (
    FakeBlobStore,
    FakeClock,
    FakeJobQueue,
    FakeMailer,
    FakeMedia,
    FakeSegmentation,
    FakeSourceFetch,
    FakeTranscription,
)
from vidrezo.api.app import create_app
from vidrezo.config import load_config
from vidrezo.db import build_pool
from vidrezo.domain import magic_link
from vidrezo.jobs.runner import JobRunner
from vidrezo.ports import Ports

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def _local_postgres(data_dir: str):
    """A throwaway cluster from PostgreSQL binaries on PATH (`initdb`, `pg_ctl`),
    listening only on a Unix socket in `data_dir`. None if the binaries are missing."""
    initdb, pg_ctl = shutil.which("initdb"), shutil.which("pg_ctl")
    if not (initdb and pg_ctl):
        return None
    pgdata = os.path.join(data_dir, "data")
    subprocess.run(
        [initdb, "-D", pgdata, "-U", "postgres", "--auth=trust", "--encoding=UTF8"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [pg_ctl, "-D", pgdata, "-w", "-l", os.path.join(data_dir, "log"), "-o",
         f"-k {data_dir} -c listen_addresses=''", "start"],
        check=True,
        capture_output=True,
    )
    stop = [pg_ctl, "-D", pgdata, "-w", "-m", "fast", "stop"]
    return f"postgresql:///postgres?host={data_dir}&user=postgres", stop


@pytest.fixture(scope="session")
def database_url() -> str:
    """`VIDREZO_TEST_DATABASE_URL` if set; otherwise a throwaway PostgreSQL 16 in a temp
    directory, deleted at the end: no Docker, no network. Embedded via the `pgserver`
    wheel where it exists, else built from `initdb`/`pg_ctl` on PATH."""
    url = os.environ.get("VIDREZO_TEST_DATABASE_URL")
    if url:
        yield url
        return
    with tempfile.TemporaryDirectory(prefix="vidrezo-test-pg-") as data_dir:
        try:
            import pgserver
        except ImportError:
            local = _local_postgres(data_dir)
            if local is None:
                pytest.exit(
                    "No test database: set VIDREZO_TEST_DATABASE_URL, use Python 3.11/3.12 "
                    "(embedded pgserver), or put PostgreSQL 16 binaries on PATH.",
                    returncode=4,
                )
            url, stop = local
            try:
                yield url
            finally:
                subprocess.run(stop, check=False, capture_output=True)
            return
        server = pgserver.get_server(data_dir, cleanup_mode="stop")
        try:
            yield server.get_uri()
        finally:
            server.cleanup()


@pytest.fixture(scope="session")
def pool(database_url: str):
    with build_pool(database_url, min_size=1, max_size=4) as pool:
        with pool.connection() as conn:
            conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
            for sql_file in sorted(MIGRATIONS.glob("*.sql")):
                conn.execute(sql_file.read_text(encoding="utf-8"))
        yield pool


@pytest.fixture
def clean_database(pool: ConnectionPool):
    with pool.connection() as conn:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
            ).fetchall()
        ]
        if tables:
            conn.execute(
                f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"  # noqa: S608
            )
    return pool


@pytest.fixture
def make_account(clean_database: ConnectionPool, config):
    """Arrangement only — no contract creates an account until the Invite Link slice."""

    def make(email: str) -> UUID:
        account_id = uuid4()
        with clean_database.connection() as conn:
            conn.execute(
                "INSERT INTO account (id, email, source_video_retention_days,"
                " clip_retention_days, created_at) VALUES (%s, %s, %s, %s, now())",
                (
                    account_id,
                    email,
                    config.setting("account", "default_source_video_retention_days"),
                    config.setting("account", "default_clip_retention_days"),
                ),
            )
        return account_id

    return make


@pytest.fixture
def insert_token(clean_database: ConnectionPool, ports, config):
    """Arrangement only — a token the holder got some way other than our mail."""

    def make(email: str, token: str = "arranged-token") -> str:
        from vidrezo.api import store

        with clean_database.connection() as conn:
            store.insert_magic_link_token(
                conn,
                email=email,
                token=token,
                expires_at=magic_link.expiry(
                    ports.clock.now(), config.setting("magic_link", "token_ttl_seconds")
                ),
                now=ports.clock.now(),
            )
        return token

    return make


@pytest.fixture
def sign_in_token(client, mailer, drain):
    """The token the way a user gets it: request a link, let the Job run, read the mail."""

    def get(email: str) -> str:
        client.post("/auth/magic-link", json={"email": email})
        drain()
        body = mailer.sent[-1].body
        return body.split("?token=")[1].split()[0]

    return get


@pytest.fixture
def sign_in_as(client, make_account, sign_in_token):
    """Creates the account, completes the magic-link dance, and leaves `client` signed in."""

    def sign_in(email: str) -> UUID:
        account_id = make_account(email)
        token = sign_in_token(email)
        response = client.post("/auth/session", json={"token": token})
        assert response.status_code == 200
        return account_id

    return sign_in


@pytest.fixture
def config():
    return load_config()


@pytest.fixture(autouse=True)
def _fake_import_dns(monkeypatch):
    """SSRF defence (repair cycle 1, blocker 1) does one real DNS lookup per import
    creation — faked here so the whole suite stays hermetic and independent of outbound
    network access, exactly like every vendor call this suite fakes at a port. "8.8.8.8"
    is a real, unambiguously public address (not private/loopback/link-local/reserved/
    multicast). TestImportUrlSafety overrides this per-test to drive the "resolves
    inward" rejection path deliberately.
    """
    monkeypatch.setattr(
        "vidrezo.api.routes.source_video._resolve_addresses", lambda host: ["8.8.8.8"]
    )


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def mailer():
    return FakeMailer()


@pytest.fixture
def queue():
    return FakeJobQueue()


@pytest.fixture
def blob_store():
    return FakeBlobStore()


@pytest.fixture
def media(blob_store: FakeBlobStore):
    return FakeMedia(blob_store=blob_store)


@pytest.fixture
def source_fetch(blob_store: FakeBlobStore):
    return FakeSourceFetch(blob_store=blob_store)


@pytest.fixture
def transcription():
    return FakeTranscription()


@pytest.fixture
def segmentation():
    return FakeSegmentation()


@pytest.fixture
def ports(
    clock: FakeClock,
    mailer: FakeMailer,
    queue: FakeJobQueue,
    blob_store: FakeBlobStore,
    media: FakeMedia,
    source_fetch: FakeSourceFetch,
    transcription: FakeTranscription,
    segmentation: FakeSegmentation,
) -> Ports:
    return Ports(
        clock=clock,
        mailer=mailer,
        queue=queue,
        blob_store=blob_store,
        media=media,
        source_fetch=source_fetch,
        transcription=transcription,
        segmentation=segmentation,
    )


@pytest.fixture
def client(clean_database: ConnectionPool, ports: Ports, config):
    app = create_app(pool=clean_database, ports=ports, config=config)
    # https, so the Secure session cookie is stored here exactly as a browser stores it.
    with TestClient(app, base_url="https://testserver") as client:
        yield client


@pytest.fixture
def second_client(clean_database: ConnectionPool, ports: Ports, config):
    """A second, independently cookied client against the same app/DB/ports.

    `client` and `second_client` share one Postgres and one set of fakes but hold separate
    cookie jars, so signing each in as a different account is the only way to prove one
    account cannot reach another's data — the "authorization" line the spec's one seam is
    supposed to carry, and which cannot be exercised with a single shared-cookie client.
    """
    app = create_app(pool=clean_database, ports=ports, config=config)
    with TestClient(app, base_url="https://testserver") as client:
        yield client


@pytest.fixture
def drain(clean_database: ConnectionPool, ports: Ports, config):
    runner = JobRunner(pool=clean_database, ports=ports, config=config)
    return runner.drain


@pytest.fixture
def reconcile(clean_database: ConnectionPool, ports: Ports, config):
    """The sweep a scheduler runs in production (KAN-107); tests call it by hand."""
    runner = JobRunner(pool=clean_database, ports=ports, config=config)
    return runner.reconcile


# --- Credit Ledger (KAN-88) --------------------------------------------------


@pytest.fixture
def grant_credits(clean_database: ConnectionPool, ports: Ports, config):
    """Arrangement only — gives an account a starting balance at the store seam.

    No HTTP grant endpoint exists yet (KAN-88's Grant is store-level; the first
    real caller is KAN-90's invite redemption), so tests arrange balances directly.
    """

    def grant(account_id: UUID, amount: int, *, actor: str = "test:arrange") -> None:
        from vidrezo.api import store
        from vidrezo.domain.credit_ledger import ADMIN_NOTE_REFERENCE_TYPE

        with clean_database.connection() as conn:
            store.grant_credits(
                conn,
                account_id=account_id,
                amount=amount,
                actor=actor,
                reference_type=ADMIN_NOTE_REFERENCE_TYPE,
                note="test arrangement",
                now=ports.clock.now(),
                config=config,
            )

    return grant


# --- Invite Links (KAN-90) ----------------------------------------------------


@pytest.fixture
def create_invite_link(clean_database: ConnectionPool, ports: Ports, config):
    """Arrangement only — the founder's onboarding profile, built directly at the store
    seam: creation has no HTTP route in KAN-90 (D11, that surface is KAN-109)."""

    def create(
        *,
        credit_grant_amount: int = 10,
        source_video_retention_days: int = 14,
        clip_retention_days: int = 14,
        feature_flags: list[str] | None = None,
        max_uses: int = 1,
        expires_at=None,
    ) -> UUID:
        from vidrezo.api import store

        now = ports.clock.now()
        with clean_database.connection() as conn:
            return store.create_invite_link(
                conn,
                config=config,
                credit_grant_amount=credit_grant_amount,
                source_video_retention_days=source_video_retention_days,
                clip_retention_days=clip_retention_days,
                feature_flags=feature_flags or [],
                max_uses=max_uses,
                expires_at=expires_at or (now + timedelta(days=30)),
                now=now,
            )

    return create
