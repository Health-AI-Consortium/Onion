"""The generic Flare job (OnionRecipe: OnionController + OnionExecutor) in the simulator.

Two sites with different data. Runs in the nvflare env; the algorithms run with the
vantage6 env's interpreter (ONION_V6_PYTHON, default .venv/bin/python), as set in the
site config. Needs the MNIST partitions (python -m test.test_data.load_MNIST).

Also the served job (``--serve``, PLAN.md phase 8): several envelopes, one Flare job.

Run from the repo root: .venv-nvf/bin/python -m test.test_flare_job
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from onion.bridge.flare import DEFAULT_JOB_SCRIPT, ServedJobScript
from onion.flare.job import run
import onion
from onion.protocol import RESULT_KEY, Envelope, Mode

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
            # ECHO_N: examples.echo.step's per-site weight (reduce tests)
            site: {"python": V6_PYTHON, "env": {"DATA_PATH": data_paths[site], "ECHO_N": str(2 * i + 1)}}
            for i, site in enumerate(SITES)
        }}))
        os.environ["ONION_SITE_CONFIG"] = str(site_config)

        def run_raw(envelope: Envelope):
            path = tmp / "envelope.json"
            envelope.dump(path)
            return run(str(path), n_clients=len(SITES))

        def run_envelope(envelope: Envelope) -> dict:
            return run_raw(envelope)[RESULT_KEY]

        out = run_envelope(Envelope(method="echo", kwargs={"x": 1}, package="examples.echo"))
        assert out["sites"] == SITES, out
        assert [r["data_path"] for r in out["results"]] == [data_paths[s] for s in SITES], out
        print(f"echo: {out}", flush=True)

        try:
            run_envelope(Envelope(method="nope", package="examples.echo"))
            raise AssertionError("expected RuntimeError")
        except RuntimeError as e:
            assert all(site in str(e) for site in SITES) and "nope" in str(e), e
            print(f"errors reported: {str(e)[:120]}...", flush=True)

        out = run_envelope(Envelope(method="local", package="examples.mnist",
                                    kwargs={"config": {"seed": 7, "max_samples": 1000}}))
        accs = [r["metrics"]["test_accuracy"] for r in out["results"]]
        assert len(accs) == 2 and accs[0] != accs[1], accs  # different partitions, different results
        print(f"mnist local: per-site test accuracy {dict(zip(out['sites'], accs))}", flush=True)

        # reduce: 2 sub-rounds of FedAvg on the server, ECHO_N = 1 and 3:
        # round 1: (1*1 + 3*3)/4 = 2.5, fed back; round 2: (1*3.5 + 3*5.5)/4 = 5.0
        reduce = dict(mode=Mode.REDUCE, reducer=onion.fedavg(weights="value", by="n"),
                      feedback={"value": "value"}, sub_rounds=2)
        out = run_raw(Envelope(method="step", package="examples.echo", kwargs={"value": 0}, **reduce))
        assert RESULT_KEY not in out, out  # one result, not wrapped per site
        assert out["value"] == 5.0 and out["n"] == 4, out
        assert out["data_path"] == data_paths, out  # other keys: per site
        print(f"echo step, reduce (2 sub-rounds): {out}", flush=True)

        try:
            run_raw(Envelope(method="step", package="examples.echo",
                             **{**reduce, "reducer": onion.reducer("os:system")}))
            raise AssertionError("expected RuntimeError")
        except RuntimeError as e:
            assert "server" in str(e) and "not allowed" in str(e), e
            print("reduce with a reducer the server doesn't allow: refused", flush=True)

        out = run_raw(Envelope(method="local", package="examples.mnist",
                               kwargs={"config": {"seed": 7, "max_samples": 1000}}, mode=Mode.REDUCE,
                               reducer=onion.fedavg(), feedback={"model_weights": "model_weights"},
                               sub_rounds=2))
        assert out["sample_size"] == 2000 and set(out["metrics"]) == set(SITES), out.keys()
        print(f"mnist local, reduce (2 sub-rounds): per-site metrics {out['metrics']}", flush=True)

        # served: one simulator job for several envelopes, as for a sub-central's rounds
        t0 = time.monotonic()
        with ServedJobScript([sys.executable, str(DEFAULT_JOB_SCRIPT)], len(SITES), ["--env", "sim"]) as served:
            times = []
            for i in range(3):
                t = time.monotonic()
                out = served.run(Envelope(method="echo", kwargs={"i": i}, package="examples.echo"))[RESULT_KEY]
                assert out["sites"] == SITES and out["results"][0]["kwargs"] == {"i": i}, out
                times.append(round(time.monotonic() - t, 1))
            try:
                served.run(Envelope(method="nope", package="examples.echo"))
                raise AssertionError("expected RuntimeError")
            except RuntimeError as e:
                assert "nope" in str(e), e
            out = served.run(Envelope(method="step", package="examples.echo", kwargs={"value": 0}, **reduce))
            assert out["value"] == 5.0, out  # reduce works in a served job; a failed round didn't end it
        assert served.proc.returncode == 0, served.proc.returncode
        print(f"served: 5 envelopes (1 failing) in one simulator job, {time.monotonic() - t0:.0f} s in all; "
              f"echo rounds {times} s", flush=True)


if __name__ == "__main__":
    main()
    os._exit(0)  # flare can leave non-daemon threads behind
