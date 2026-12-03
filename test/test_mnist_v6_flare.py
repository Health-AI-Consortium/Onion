"""v6 → Flare bridge with a *custom* job script: the hand-written MNIST FedAvg app.

The bridge's default is the generic Onion job (see test_mnist_v6_central_flare); this
checks that a site can still plug in its own Flare app through ``job_script``. Needs
``uv``; the nvflare environment (.venv-nvf) is created on first run.

Run from the repo root: python -m test.test_mnist_v6_flare
"""
from pathlib import Path

from examples.mnist.model import get_model
from examples.mnist.serialization import pt_to_dict
from onion.bridge.flare import run_flare_job
from onion.protocol import Envelope

N_CLIENTS = 2
JOB_SCRIPT = Path(__file__).resolve().parents[1] / "examples" / "mnist" / "flare" / "bridge_job.py"
CONFIG = {"seed": 7, "sub_rounds": 1, "max_samples": 2000}


def main():
    # the task the top-layer central would send to the bridge node
    local_input = {
        "method": "local",
        "kwargs": {"config": CONFIG, "model_weights": pt_to_dict(get_model().get_weights())},
    }
    envelope = Envelope.from_v6_input(local_input, package="examples.mnist")

    result = run_flare_job(envelope, N_CLIENTS, JOB_SCRIPT)

    assert set(result) == {"model_weights", "sample_size", "metrics"}, result.keys()
    assert result["sample_size"] == N_CLIENTS * CONFIG["max_samples"], result["sample_size"]
    assert len(result["metrics"]) == N_CLIENTS, result["metrics"]
    print(f"v6 -> flare: per-site metrics {result['metrics']}")


if __name__ == "__main__":
    main()
