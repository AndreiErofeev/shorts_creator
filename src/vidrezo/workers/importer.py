"""Import worker: build the real adapters, hand them to the runner, exit.

Same shape as workers/mail.py — `import.py` is impossible, `import` is a reserved word.
JobRunner.drain() still dispatches by kind against the shared HANDLERS dict regardless
of which entrypoint invoked it, so nothing here changes runtime behaviour today; this is
what lets a later deploy point a dedicated Fargate task type at this module — its own
egress path and security group (ADR 0002) — as a config change, not a rebuild (D5).
"""

from __future__ import annotations

from vidrezo.config import load_config
from vidrezo.jobs.runner import JobRunner
from vidrezo.workers.wiring import build_pool, build_ports


def main() -> None:
    config = load_config()
    JobRunner(pool=build_pool(), ports=build_ports(config), config=config).drain()


if __name__ == "__main__":
    main()
