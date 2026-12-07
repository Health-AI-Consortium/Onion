"""Onion's Flare job script, run by the v6 → Flare bridge (protocol: see onion/bridge/flare.py).

    python -m onion.flare.job --n_clients <n> --reply_fd <fd> [--timeout <s>] [--idle_timeout <s>]
        [--env sim | --env prod --startup_kit <admin kit dir> [--username <admin>]]

Starts one Flare job (:mod:`onion.flare.serve`) on the first request read from stdin and
runs every envelope sent to it as one round, until EOF. Each round's bridge result: in
passthrough mode one result per site (:func:`onion.protocol.wrap_results`); in reduce
mode the reduced result as is (the layer above sees one result, as from one site). If
any site (or the server) fails, that round's reply is ``{"error": ...}``. Runs in the
nvflare environment.

- ``--env sim`` (default): Flare simulator with ``n_clients`` sites.
- ``--env prod``: submits the job to a running Flare deployment with the admin startup
  kit (``ProdEnv``); ``n_clients`` is the minimum number of sites.
"""
import argparse
import os
import sys
from pathlib import Path

from onion.protocol import wrap_results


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


def main() -> int:
    from onion.flare.serve import ProdServedJob, SimServedJob, serve

    parser = argparse.ArgumentParser()
    parser.add_argument("--n_clients", required=True, type=int)
    parser.add_argument("--reply_fd", required=True, type=int, help="file descriptor for the replies")
    parser.add_argument("--timeout", type=int, default=0, help="seconds to wait for the sites; 0 = forever")
    parser.add_argument("--idle_timeout", type=int, default=600,
                        help="seconds the job waits for the next envelope before ending")
    parser.add_argument("--env", choices=["sim", "prod"], default="sim")
    parser.add_argument("--startup_kit", help="admin startup kit of the Flare deployment (--env prod)")
    parser.add_argument("--username", help="Flare admin user (--env prod; default: the kit's admin)")
    args = parser.parse_args()

    if args.n_clients < 1:
        parser.error("--n_clients must be at least 1")
    if args.env == "prod":
        if not args.startup_kit:
            parser.error("--env prod needs --startup_kit")
        job = ProdServedJob(args.n_clients, args.startup_kit, args.username, args.timeout, args.idle_timeout)
    else:
        job = SimServedJob(args.n_clients, args.timeout, args.idle_timeout)
    with os.fdopen(args.reply_fd, "w") as replies:
        return serve(job, sys.stdin, replies)


if __name__ == "__main__":
    # flare logs to stdout; keep the caller's stdout clean
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    sys.stdout.flush()
    os._exit(main())  # flare can leave non-daemon threads behind
