"""The generic Flare job (OnionRecipe: OnionController + OnionExecutor) in the simulator.

Two sites with different data. Runs in the nvflare env; the algorithms run with the
vantage6 env's interpreter (ONION_V6_PYTHON, default .venv/bin/python), as set in the
site config. Needs the MNIST partitions (python -m test.test_data.load_MNIST).

All envelopes go to one served job, as the rounds of one bridge call do, through the
real job script (:mod:`onion.flare.job`).

Run from the repo root: .venv-nvf/bin/python -m test.test_flare_job
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from onion.bridge.flare import JOB_SCRIPT, ServedJobScript
from onion.protocol import Envelope

ROOT = Path(__file__).resolve().parents[1]
V6_PYTHON = os.environ.get("ONION_V6_PYTHON", str(ROOT / ".venv" / "bin" / "python"))
PARTITIONS = ROOT / "test" / "test_data" / "MNIST" / "partitions"
SITES = ["site-1", "site-2"]


def main():
    with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
        tmp = Path(tmp)
        data_paths = {site: str(PARTITIONS / f"partition_{i}") for i, site in enumerate(SITES)}
        site_config = tmp / "sites.json"
        site_config.write_text(json.dumps({"sites": {
            site: {"runner": "python", "python": V6_PYTHON, "allowed_packages": ["examples.echo", "examples.mnist"],
                   "env": {"DATA_PATH": data_paths[site]}} for site in SITES
        }}))
        os.environ["ONION_SITE_CONFIG"] = str(site_config)

        t0 = time.monotonic()
        with ServedJobScript([sys.executable, str(JOB_SCRIPT)], len(SITES), ["--env", "sim"]) as served:
            assert sorted(served.sites()) == SITES, served.sites()
            times = []
            for i in range(3):
                t = time.monotonic()
                out = served.run(Envelope(method="echo", kwargs={"i": i}, package="examples.echo"))
                assert out["sites"] == SITES and out["results"][0]["kwargs"] == {"i": i}, out
                assert [r["data_path"] for r in out["results"]] == [data_paths[s] for s in SITES], out
                times.append(round(time.monotonic() - t, 1))
            print(f"echo: 3 rounds, {times} s", flush=True)

            try:
                served.run(Envelope(method="nope", package="examples.echo"))
                raise AssertionError("expected RuntimeError")
            except RuntimeError as e:
                assert all(site in str(e) for site in SITES) and "nope" in str(e), e
                print(f"errors reported: {str(e)[:120]}...", flush=True)

            out = served.run(Envelope(method="echo", kwargs={"x": 1}, package="examples.echo", sites=["site-2"]))
            assert out["sites"] == ["site-2"] and out["results"][0]["data_path"] == data_paths["site-2"], out
            print("one of two sites: ok", flush=True)

            try:
                served.run(Envelope(method="echo", package="examples.echo", sites=["site-9"]))
                raise AssertionError("expected RuntimeError")
            except RuntimeError as e:
                assert "site-9" in str(e) and "not sites of this job" in str(e), e
                print("unknown site: refused", flush=True)

            out = served.run(Envelope(method="local", package="examples.mnist",
                                      kwargs={"config": {"seed": 7, "max_samples": 1000}}))
            accs = [r["metrics"]["test_accuracy"] for r in out["results"]]
            assert len(accs) == 2 and accs[0] != accs[1], accs  # different partitions, different results
            print(f"mnist local: per-site test accuracy {dict(zip(out['sites'], accs))}", flush=True)
        assert served.proc.returncode == 0, served.proc.returncode
        print(f"served: 7 envelopes (2 failing) in one simulator job, {time.monotonic() - t0:.0f} s in all",
              flush=True)

        # sites without a site config run nothing, and say why
        env = {k: v for k, v in os.environ.items() if k != "ONION_SITE_CONFIG"}
        with ServedJobScript([sys.executable, str(JOB_SCRIPT)], len(SITES), ["--env", "sim"], env=env) as served:
            try:
                served.run(Envelope(method="echo", package="examples.echo"))
                raise AssertionError("expected RuntimeError")
            except RuntimeError as e:
                assert all(f"invalid site config for {site}" in str(e) for site in SITES), e
                assert "ONION_SITE_CONFIG" in str(e), e
        print("sites without a site config: refused", flush=True)


if __name__ == "__main__":
    main()
    os._exit(0)  # flare can leave non-daemon threads behind
