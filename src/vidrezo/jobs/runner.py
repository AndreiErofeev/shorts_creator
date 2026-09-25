"""Dequeue, dispatch, attempt records, visibility extension, terminal transition.

The runner owns the terminal transition: a handler reports, it does not decide.
"""

from __future__ import annotations

import logging
from uuid import UUID

from psycopg_pool import ConnectionPool

from vidrezo.config import Config
from vidrezo.jobs import reconcile, store, terminal
from vidrezo.jobs.handlers import HANDLERS, JobContext, JobHandler
from vidrezo.ports import Ports, QueueMessage

log = logging.getLogger(__name__)


class JobRunner:
    def __init__(
        self,
        *,
        pool: ConnectionPool,
        ports: Ports,
        config: Config,
        handlers: dict[str, JobHandler] | None = None,
    ) -> None:
        self._pool = pool
        self._ports = ports
        self._config = config
        self._handlers = handlers if handlers is not None else HANDLERS
        self._batch = config.setting("jobs", "receive_batch")
        self._visibility_seconds = config.setting("jobs", "visibility_seconds")

    def drain(self) -> int:
        """Run every visible Job to a terminal state.

        Tests call this in process; a worker task calls it once and exits. It is the
        only affordance tests get — there is no other way in past the API.
        """
        handled = 0
        while True:
            messages = self._ports.queue.receive(self._batch)
            if not messages:
                return handled
            for message in messages:
                self.run_one(message)
                handled += 1

    def run_one(self, message: QueueMessage) -> None:
        job_id = UUID(message.body["job_id"])
        with self._pool.connection() as conn:
            claimed = store.claim(
                conn, job_id=job_id, receipt=message.receipt, now=self._ports.clock.now()
            )
        if claimed is None:
            # At-least-once delivery: this attempt is already running or terminal.
            self._ports.queue.ack(message.receipt)
            return

        self._ports.queue.extend_visibility(message.receipt, self._visibility_seconds)
        try:
            # A handler gets its own transaction: whatever it did to this one, the
            # terminal transition below is written on a connection it never touched.
            with self._pool.connection() as conn:
                self._handlers[claimed.kind](
                    JobContext(
                        job_id=claimed.id,
                        attempt=claimed.attempt,
                        payload=claimed.payload,
                        message=message.body,
                        ports=self._ports,
                        config=self._config,
                        conn=conn,
                        heartbeat=lambda: self._ports.queue.extend_visibility(
                            message.receipt, self._visibility_seconds
                        ),
                    )
                )
        except Exception as error:
            self._settle(job_id, error=str(error))
            self._ports.queue.dead_letter(message, str(error))
        else:
            # A zero-Candidate Analysis fails here, but it is an outcome, not a poison
            # message: acked, not dead-lettered.
            self._settle(job_id, error=None)
            self._ports.queue.ack(message.receipt)

    def drain_dead_letters(self) -> int:
        """The second observer of a failure (F14): every dead-lettered message -- one this
        runner dead-lettered itself, or one SQS moved past its redrive policy without any
        runner seeing it fail -- is settled as failed. Settling twice is harmless."""
        handled = 0
        while True:
            messages = self._ports.queue.receive_dead_letters(self._batch)
            if not messages:
                return handled
            for message in messages:
                try:
                    job_id = UUID(message.body["job_id"])
                except (KeyError, TypeError, ValueError, AttributeError):
                    # Poison: no Job to settle, and never acking it would block the DLQ.
                    log.error("dropping dead letter without a usable job_id: %r", message.body)
                else:
                    self._settle(job_id, error=message.reason or "dead-lettered")
                self._ports.queue.ack_dead_letter(message.receipt)
                handled += 1

    def _settle(self, job_id: UUID, *, error: str | None) -> None:
        with self._pool.connection() as conn, conn.transaction():
            terminal.settle(conn, job_id=job_id, error=error, now=self._ports.clock.now())

    def reconcile(self) -> int:
        """Re-enqueue Jobs stuck `queued` with no message (KAN-120). Production calls it
        from the scheduler (KAN-107); tests call it by hand before drain()."""
        return reconcile.reconcile(pool=self._pool, ports=self._ports, config=self._config)
