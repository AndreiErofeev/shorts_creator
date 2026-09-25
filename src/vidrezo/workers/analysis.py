"""Analysis worker: build the real adapters, hand them to the runner, exit.

Same shape as workers/importer.py — a separate entrypoint so a deploy can give ASR its own
Fargate task type and egress path (ADR 0002) as a config change, not a rebuild.
"""

from __future__ import annotations

from vidrezo.config import load_config
from vidrezo.jobs.runner import JobRunner
from vidrezo.workers.wiring import build_pool, build_ports


def main() -> None:
    config = load_config()
    runner = JobRunner(pool=build_pool(), ports=build_ports(config), config=config)
    runner.drain()
    # KAN-96: the DLQ's second look -- settles (and refunds) whatever died past the
    # redrive policy without a runner seeing it fail.
    runner.drain_dead_letters()


if __name__ == "__main__":
    main()
