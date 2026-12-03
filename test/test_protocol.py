"""Unit tests for onion.protocol (no vantage6 / nvflare needed). Run: python -m test.test_protocol"""
from onion.protocol import Envelope, Mode, flatten_results, is_bridge_result, wrap_results


def test_roundtrip_v6_input():
    input_ = {"method": "local", "kwargs": {"config": {"a": 1}, "model_weights": None}}
    env = Envelope.from_v6_input(input_, image="img:dev", package="examples.mnist")
    assert env.to_v6_input() == {"method": "local", "args": [], "kwargs": input_["kwargs"]}
    assert Envelope.from_dict(env.to_dict()) == env
    assert env.to_dict()["mode"] == "passthrough"


def test_validation():
    for bad in (
        lambda: Envelope(method="local", mode=Mode.REDUCE),  # reducer missing
        lambda: Envelope(method="local", sub_rounds=0),
        lambda: Envelope.from_dict({"method": "local", "version": 999}),
        lambda: Envelope.from_dict({"method": "local", "bogus": 1}),
        lambda: Envelope.from_v6_input({"kwargs": {}}),
    ):
        try:
            bad()
        except ValueError:
            continue
        raise AssertionError("expected ValueError")


def test_flatten():
    results = [{"x": 1}, wrap_results([{"x": 2}, {"x": 3}], sites=["site-1", "site-2"]), {"x": 4}]
    assert is_bridge_result(results[1]) and not is_bridge_result(results[0])
    assert flatten_results(results) == [{"x": 1}, {"x": 2}, {"x": 3}, {"x": 4}]


if __name__ == "__main__":
    test_roundtrip_v6_input()
    test_validation()
    test_flatten()
    print("protocol tests passed")
