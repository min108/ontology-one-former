"""Run leased background jobs or signed assistant turns in a separate process."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.infra.migrations import validate_runtime
from backend.jobs import prepare_agent_worker, worker_loop
from backend.maintenance import runtime_guard

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-only", action="store_true", help="Run the durable assistant queue")
    options = parser.parse_args()
    try:
        with runtime_guard(shared=True):
            validate_runtime()
            if options.agent_only:
                from backend.legacy_harness_runs import register_operations

                register_operations()
                prepare_agent_worker()
            print("Assistant worker ready" if options.agent_only else "Background worker ready", flush=True)
            asyncio.run(worker_loop(agent_only=options.agent_only))
    except KeyboardInterrupt:
        pass
