"""Full chain with two kinds of sub-network side by side: one v6 top layer over a regular
org, a v6 bridge org and a Flare bridge org.

    user task ──> examples.mnist.central (top layer, mocked v6)
                    ├─ org 0: examples.mnist.local      (regular v6 node)
                    ├─ org 1: v6 bridge node: examples.mnist.central as sub-central
                    │           └─ each round ──> task on the lower v6 server (V6Network)
                    │                               ├─ org-c: examples.mnist.local
                    │                               └─ org-d: examples.mnist.local
                    └─ org 2: Flare bridge node: examples.mnist.central as sub-central
                                └─ each round ──> OnionController (Flare SimEnv)
                                                    ├─ site-1: examples.mnist.local
                                                    └─ site-2: examples.mnist.local

The kind of bridge is a node's own setting (``onion.bridge.bridge_from_env`` reads that
node's env), so one collaboration can have bridge orgs of different kinds; only a single
node can't be both. The top-level central sees each sub-network as one org.

The v6 bridge org runs in this process against a fake lower server (``FakeUserClient``),
as in ``test.test_mnist_v6_central_v6``. The Flare bridge org runs the real entrypoint as
a bridge node (``ONION_FLARE_ENV=sim``, the nvflare venv), as in
``test.test_mnist_v6_central_flare``.

Run from the repo root: python -m test.test_mnist_v6_central_mixed
(add --fast to replace Flare with an in-process network: no nvflare needed, runs in CI)
"""
import os
import sys
import tempfile
from pathlib import Path

from onion.bridge.v6 import V6Bridge
from onion.protocol import Envelope
from onion.v6.mock import FakeUserClient, InProcessBridge, MockClient, mock_datasets, node_bridge
from onion.v6.sub_central import run_sub_central
from test.mnist_chain import PARTITIONS, REGULAR_ORG, check_sub_central_result, run_central
from test.test_mnist_v6_central_flare import N_FLARE_SITES, bridge_node_env
from test.test_mnist_v6_central_v6 import COLLABORATION, IMAGE, LOWER_ORGS, lower_env

V6_ORG, FLARE_ORG = 1, 2
FLARE_SITES = [f"site-{i + 1}" for i in range(N_FLARE_SITES)]


def v6_bridge(package: str, lower: FakeUserClient):
    """The v6 bridge org: its sub-central's rounds are tasks on the lower v6 server."""
    def bridge(envelope: Envelope):
        return run_sub_central(package, envelope.to_v6_input(), V6Bridge.from_client(lower, COLLABORATION), IMAGE)
    return bridge


def in_process_bridge(package: str, network: InProcessBridge):
    """A stand-in for the Flare bridge org: its sub-central's rounds run on pretend sites."""
    def bridge(envelope: Envelope):
        return run_sub_central(package, envelope.to_v6_input(), network, IMAGE)
    return bridge


def test_mixed_walk():
    """Known numbers (examples.echo.walk): a regular org, a v6 sub-network of 2 orgs and
    a Flare-like sub-network of 3 sites, each returning one result to the top layer."""
    package = "examples.echo"
    lower = FakeUserClient(package, {10: "org-c", 11: "org-d"}, COLLABORATION)
    network = InProcessBridge(["site-1", "site-2", "site-3"])
    client = MockClient(mock_datasets(3), package, bridges={
        V6_ORG: v6_bridge(package, lower), FLARE_ORG: in_process_bridge(package, network)})
    task = client.task.create(input_={"method": "walk", "kwargs": {"value": 0}},
                              organizations=[REGULAR_ORG, V6_ORG, FLARE_ORG])
    results = [{k: v for k, v in r.items() if k != "data_path"} for r in client.wait_for_results(task["id"])]
    assert results == [{"value": 1, "n": 1},
                       {"value": 2.0, "n": 2, "rounds": 2, "sites": 2},
                       {"value": 2.0, "n": 3, "rounds": 2, "sites": 3}], results
    assert len(lower.tasks) == 2 and len(network.envelopes) == 2, (len(lower.tasks), len(network.envelopes))
    print("mixed sub-networks (walk): ok", flush=True)


def run_mnist(flare_bridge) -> dict:
    """MNIST: the top-level central over org 0, the v6 bridge org and the Flare bridge org."""
    package = "examples.mnist_sub_central"
    lower = FakeUserClient(package, LOWER_ORGS, COLLABORATION, lower_env())
    v6_calls, flare_calls = [], []

    def v6(envelope: Envelope):
        v6_calls.append(envelope)
        return v6_bridge(package, lower)(envelope)

    def flare(envelope: Envelope):
        flare_calls.append(envelope)
        return flare_bridge(envelope)

    result = run_central({V6_ORG: v6, FLARE_ORG: flare}, num_rounds=2, package=package)
    assert len(v6_calls) == 2 and len(flare_calls) == 2, (len(v6_calls), len(flare_calls))
    assert len(lower.tasks) == 4, len(lower.tasks)  # 2 sub-rounds per top-level round
    check_sub_central_result(result, {V6_ORG: len(LOWER_ORGS), FLARE_ORG: N_FLARE_SITES})
    return result


def test_mixed_mnist_fast():
    network = InProcessBridge(FLARE_SITES)
    run_mnist(in_process_bridge("examples.mnist_sub_central", network))
    assert len(network.envelopes) == 4, len(network.envelopes)
    print("mixed sub-networks (MNIST, v6 + in-process): ok", flush=True)


def test_mixed_mnist_flare(node_env: dict):
    old = os.environ.get("DATA_PATH")
    if PARTITIONS.exists():
        os.environ["DATA_PATH"] = str(PARTITIONS / "partition_2")  # org 0's own partition
    try:
        result = run_mnist(node_bridge(node_env))
    finally:
        os.environ.pop("DATA_PATH") if old is None else os.environ.__setitem__("DATA_PATH", old)
    final = result["metrics"]["round 1"]
    print(f"v6 central -> v6 bridge + Flare bridge: final round metrics {final['client 0']}, "
          f"v6 network: {final['client 1']['round 1']}, Flare network: {final['client 2']['round 1']}",
          flush=True)


if __name__ == "__main__":
    test_mixed_walk()
    test_mixed_mnist_fast()
    if "--fast" not in sys.argv:
        with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
            test_mixed_mnist_flare(bridge_node_env(Path(tmp), FLARE_SITES))
