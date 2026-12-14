"""Full chain, all vantage6: v6 central → v6 local + bridge org → lower v6 server → its orgs.

    user task ──> onion_mnist.central (top layer, mocked v6)
                    ├─ org 0: onion_mnist.local      (regular v6 node)
                    └─ org 1: bridge node: onion_mnist.central as sub-central
                                └─ each round ──> task on the lower v6 server (V6Network)
                                                    ├─ org-c: onion_mnist.local
                                                    └─ org-d: onion_mnist.local

Everything is mocked and runs in this process: the top layer is ``MockClient``; the
bridge org runs the sub-central with a ``V6Bridge`` on a ``FakeUserClient`` (the lower
server), whose orgs train on MNIST partitions 0 and 1 if they exist
(``python -m test.test_data.load_MNIST``), else on the default MNIST data. Same
assertions as ``test.test_mnist_v6_central_flare``. A real lower server is
``test.test_v6_prod``.

Run from the repo root: python -m test.test_mnist_v6_central_v6
"""
from onion.bridge.v6 import V6Bridge
from onion.protocol import Envelope
from onion.v6.mock import FakeUserClient
from onion.v6.sub_central import run_sub_central
from test.mnist_chain import BRIDGE_ORG, PARTITIONS, check_sub_central_result, run_central

IMAGE = "registry.example.org/onion/mnist:dev"
COLLABORATION = 2
LOWER_ORGS = {11: "org-d", 10: "org-c"}


def lower_env() -> dict[int, dict[str, str]]:
    if not PARTITIONS.exists():
        return {}
    return {org: {"DATA_PATH": str(PARTITIONS / f"partition_{i}")} for i, org in enumerate(sorted(LOWER_ORGS))}


def test_v6_bridge_sub_central():
    lower = FakeUserClient("onion_mnist", LOWER_ORGS, COLLABORATION, lower_env())
    calls = []

    def bridge(envelope: Envelope):
        calls.append(envelope)
        # the bridge node's image (on a real node: its token's image claim)
        return run_sub_central(envelope.package, envelope.to_v6_input(), V6Bridge.from_client(lower, COLLABORATION), IMAGE)

    result = run_central({BRIDGE_ORG: bridge}, num_rounds=2, sub_rounds=3)  # sub_rounds: not the default
    assert len(calls) == 2 and len(lower.tasks) == 6, (len(calls), len(lower.tasks))  # 3 rounds per call
    assert all(sorted(t["organizations"]) == sorted(LOWER_ORGS) and t["image"] == IMAGE for t in lower.tasks)
    assert all(t["input_"]["method"] == "local" for t in lower.tasks)
    check_sub_central_result(result, {BRIDGE_ORG: len(LOWER_ORGS)}, sub_rounds=3)
    print(f"v6 central -> bridge node (sub-central) -> lower v6: final round metrics "
          f"{result['metrics']['round 1']['client 0']}, lower network: "
          f"{result['metrics']['round 1']['client 1']['round 2']}", flush=True)


if __name__ == "__main__":
    test_v6_bridge_sub_central()
