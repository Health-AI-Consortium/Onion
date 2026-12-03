"""Default job script for the v6 → Flare bridge (contract: see onion/bridge/flare.py).

    python -m onion.flare.job --envelope <file> --n_clients <n> --output <file> [--timeout <s>]

Runs the envelope with :class:`~onion.flare.recipe.OnionRecipe` in the Flare simulator
and writes a passthrough bridge result (:func:`onion.protocol.wrap_results`): one result
per site. If any site (or the server) fails, it writes ``{"error": ...}`` and exits with
status 1. Runs in the nvflare environment.

Simulation only for now; submitting to a real Flare deployment is PLAN.md phase 4.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from nvflare.recipe import SimEnv

from onion.flare.recipe import OnionRecipe, read_output
from onion.protocol import wrap_results


def run(envelope_path: str, n_clients: int, timeout: int = 0) -> dict:
    recipe = OnionRecipe(envelope_path, min_clients=n_clients, timeout=timeout)
    result_dir = recipe.execute(SimEnv(num_clients=n_clients)).get_result()
    if result_dir is None:
        raise RuntimeError("Flare job did not finish")
    output = read_output(result_dir)
    if output["errors"]:
        raise RuntimeError("Flare job failed: " + "; ".join(f"{k}: {v}" for k, v in output["errors"].items()))
    return wrap_results(output["results"], sites=output["sites"])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--envelope", required=True)
    parser.add_argument("--n_clients", required=True, type=int)
    parser.add_argument("--output", required=True)
    parser.add_argument("--timeout", type=int, default=0, help="seconds to wait for the sites; 0 = forever")
    args = parser.parse_args()

    try:
        output, status = run(args.envelope, args.n_clients, args.timeout), 0
    except Exception as e:
        output, status = {"error": f"{type(e).__name__}: {e}"}, 1
        print(output["error"], file=sys.stderr)
    Path(args.output).write_text(json.dumps(output))
    return status


if __name__ == "__main__":
    # flare logs to stdout; keep the caller's stdout clean
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    sys.stdout.flush()
    os._exit(main())  # flare can leave non-daemon threads behind
