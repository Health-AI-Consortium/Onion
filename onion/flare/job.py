"""Default job script for the v6 → Flare bridge (contract: see onion/bridge/flare.py).

    python -m onion.flare.job --envelope <file> --n_clients <n> --output <file> [--timeout <s>]
        [--env sim | --env prod --startup_kit <admin kit dir> [--username <admin>]]

Runs the envelope with :class:`~onion.flare.recipe.OnionRecipe` and writes the bridge
result: in passthrough mode one result per site (:func:`onion.protocol.wrap_results`); in
reduce mode the reduced result as is (the layer above sees one result, as from one
site). If any site (or the server) fails, it writes ``{"error": ...}`` and exits with
status 1. Runs in the nvflare environment.

- ``--env sim`` (default): Flare simulator with ``n_clients`` sites.
- ``--env prod``: submits the job to a running Flare deployment with the admin startup
  kit (``ProdEnv``) and waits for it; ``n_clients`` is the minimum number of sites.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from nvflare.recipe import ProdEnv, SimEnv

from onion.flare.recipe import OnionRecipe, read_output
from onion.protocol import wrap_results


def make_env(env: str, n_clients: int, startup_kit: str | None = None, username: str | None = None):
    if env == "sim":
        return SimEnv(num_clients=n_clients)
    if env == "prod":
        if not startup_kit:
            raise ValueError("--env prod needs --startup_kit")
        return ProdEnv(startup_kit_location=startup_kit, **({"username": username} if username else {}))
    raise ValueError(f"unknown env {env!r}")


def run(envelope_path: str, n_clients: int, timeout: int = 0, env: str = "sim",
        startup_kit: str | None = None, username: str | None = None) -> dict:
    recipe = OnionRecipe(envelope_path, min_clients=n_clients, timeout=timeout)
    result_dir = recipe.execute(make_env(env, n_clients, startup_kit, username)).get_result()
    if result_dir is None:
        raise RuntimeError("Flare job did not finish")
    output = read_output(result_dir)
    if output["errors"]:
        raise RuntimeError("Flare job failed: " + "; ".join(f"{k}: {v}" for k, v in output["errors"].items()))
    if output["mode"] == "reduce":
        return output["reduced"]
    return wrap_results(output["results"], sites=output["sites"])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--envelope", required=True)
    parser.add_argument("--n_clients", required=True, type=int)
    parser.add_argument("--output", required=True)
    parser.add_argument("--timeout", type=int, default=0, help="seconds to wait for the sites; 0 = forever")
    parser.add_argument("--env", choices=["sim", "prod"], default="sim")
    parser.add_argument("--startup_kit", help="admin startup kit of the Flare deployment (--env prod)")
    parser.add_argument("--username", help="Flare admin user (--env prod; default: the kit's admin)")
    args = parser.parse_args()

    try:
        output = run(args.envelope, args.n_clients, args.timeout, args.env, args.startup_kit, args.username)
        status = 0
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
