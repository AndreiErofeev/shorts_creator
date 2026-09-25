"""Reconciliation sweep (KAN-120): recover Jobs committed `queued` whose message never
reached the queue because the process died between commit and enqueue.

Stamp-then-enqueue: the stamp commits first, so a crash before the enqueue only delays
the Job to the next sweep past the threshold. A duplicate of a message that was merely
slow is harmless: `store.claim` lets exactly one delivery move the attempt to running.
"""

from __future__ import annotations

from datetime import timedelta

from psycopg_pool import ConnectionPool

from vidrezo.config import Config
from vidrezo.domain.jobs import REPLAYABLE_KINDS
from vidrezo.jobs import store
from vidrezo.ports import Ports


def reconcile(*, pool: ConnectionPool, ports: Ports, config: Config) -> int:
    """Re-enqueue stale queued Jobs; returns how many were re-enqueued."""
    with pool.connection() as conn:
        stale = store.take_stale_queued(
            conn,
            kinds=REPLAYABLE_KINDS,
            older_than=timedelta(seconds=config.setting("jobs", "reconcile_after_seconds")),
            limit=config.setting("jobs", "reconcile_batch"),
            now=ports.clock.now(),
        )
    for job_id, kind in stale:
        ports.queue.enqueue({"job_id": str(job_id), "kind": kind})
    return len(stale)
