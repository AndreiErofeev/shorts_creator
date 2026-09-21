"""Mail worker: build the real adapters, hand them to the runner, exit."""

from __future__ import annotations

from vidrezo.config import load_config
from vidrezo.jobs.runner import JobRunner
from vidrezo.workers.wiring import build_pool, build_ports


def main() -> None:
    config = load_config()
    JobRunner(pool=build_pool(), ports=build_ports(config), config=config).drain()


if __name__ == "__main__":
    main()
