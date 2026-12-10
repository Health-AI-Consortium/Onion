"""Unit tests for onion.protocol (no vantage6 / nvflare needed). Run: python -m test.test_protocol"""
from onion.protocol import PROTOCOL_VERSION, Envelope


def test_roundtrip_v6_input():
    input_ = {"method": "local", "kwargs": {"config": {"a": 1}, "model_weights": None}}
    env = Envelope.from_v6_input(input_, image="img:dev", package="examples.mnist")
    assert env.to_v6_input() == {"method": "local", "args": [], "kwargs": input_["kwargs"]}
    assert Envelope.from_dict(env.to_dict()) == env
    assert env.to_dict()["version"] == PROTOCOL_VERSION == 3


def test_validation():
    for bad in (
        lambda: Envelope.from_dict({"method": "local", "version": 2}),  # e.g. with a reduce mode
        lambda: Envelope.from_dict({"method": "local", "version": 999}),
        lambda: Envelope.from_dict({"method": "local", "bogus": 1}),
        lambda: Envelope.from_dict({"method": "local", "mode": "reduce"}),  # gone in version 3
        lambda: Envelope.from_v6_input({"kwargs": {}}),
    ):
        try:
            bad()
        except (ValueError, TypeError):
            continue
        raise AssertionError("expected ValueError or TypeError")


if __name__ == "__main__":
    test_roundtrip_v6_input()
    test_validation()
    print("protocol tests passed")
