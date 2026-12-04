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

``--serve`` (instead of ``--envelope``/``--output``): one Flare job for several
envelopes, read from stdin, with replies on ``--reply_fd`` (:mod:`onion.flare.serve`).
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


def default_username(startup_kit: str) -> str:
    """A Flare admin kit's directory is named after its user, e.g. ``lead@nvidia.com``."""
    name = Path(startup_kit).resolve().name
    return name if "@" in name else "admin@nvidia.com"


def bridge_result(output: dict):
    """The controller's output as the bridge's result (or ``RuntimeError``)."""
    if output["errors"]:
        raise RuntimeError("Flare job failed: " + "; ".join(f"{k}: {v}" for k, v in output["errors"].items()))
    if output["mode"] == "reduce":
        return output["reduced"]
    return wrap_results(output["results"], sites=output["sites"])


def run(envelope_path: str, n_clients: int, timeout: int = 0, env: str = "sim",
        startup_kit: str | None = None, username: str | None = None) -> dict:
    recipe = OnionRecipe(envelope_path, min_clients=n_clients, timeout=timeout)
    result_dir = recipe.execute(make_env(env, n_clients, startup_kit, username)).get_result()
    if result_dir is None:
        raise RuntimeError("Flare job did not finish")
    return bridge_result(read_output(result_dir))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--envelope")
    parser.add_argument("--n_clients", required=True, type=int)
    parser.add_argument("--output")
    parser.add_argument("--timeout", type=int, default=0, help="seconds to wait for the sites; 0 = forever")
    parser.add_argument("--env", choices=["sim", "prod"], default="sim")
    parser.add_argument("--startup_kit", help="admin startup kit of the Flare deployment (--env prod)")
    parser.add_argument("--username", help="Flare admin user (--env prod; default: the kit's admin)")
    parser.add_argument("--serve", action="store_true", help="one job for envelopes read from stdin")
    parser.add_argument("--reply_fd", type=int, help="--serve: file descriptor for the replies")
    parser.add_argument("--idle_timeout", type=int, default=600,
                        help="--serve: seconds the job waits for the next envelope before ending")
    args = parser.parse_args()

    if args.serve:
        from onion.flare.serve import ProdServedJob, SimServedJob, serve

        if args.reply_fd is None:
            parser.error("--serve needs --reply_fd")
        if args.env == "prod":
            if not args.startup_kit:
                parser.error("--env prod needs --startup_kit")
            job = ProdServedJob(args.n_clients, args.startup_kit, args.username, args.timeout, args.idle_timeout)
        else:
            job = SimServedJob(args.n_clients, args.timeout, args.idle_timeout)
        with os.fdopen(args.reply_fd, "w") as replies:
            return serve(job, sys.stdin, replies)
    if not args.envelope or not args.output:
        parser.error("--envelope and --output are required (or --serve)")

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
