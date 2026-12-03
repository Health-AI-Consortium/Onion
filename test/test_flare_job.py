"""The generic Flare job (OnionRecipe: OnionController + OnionExecutor) in the simulator.

Two sites with different data. Runs in the nvflare env; the algorithms run with the
vantage6 env's interpreter (ONION_V6_PYTHON, default .venv/bin/python), as set in the
site config. Needs the MNIST partitions (python -m test.test_data.load_MNIST).

Run from the repo root: .venv-nvf/bin/python -m test.test_flare_job
"""
import json
import os
import tempfile
from pathlib import Path

from onion.flare.job import run
from onion.protocol import RESULT_KEY, Envelope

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
            site: {"python": V6_PYTHON, "env": {"DATA_PATH": data_paths[site]}} for site in SITES
        }}))
        os.environ["ONION_SITE_CONFIG"] = str(site_config)

        def run_envelope(envelope: Envelope) -> dict:
            path = tmp / "envelope.json"
            envelope.dump(path)
            return run(str(path), n_clients=len(SITES))[RESULT_KEY]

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


if __name__ == "__main__":
    main()
    os._exit(0)  # flare can leave non-daemon threads behind
