"""Hierarchical reduce without Flare: reducers, the server's allowlist, the sub-round
loop, the decorator, and how a bridge node turns a marked method into a reduce envelope.

Run from the repo root (vantage6 env): python -m test.test_reduce
"""
import onion
from onion.protocol import Envelope, Mode
from onion.reduce import fedavg, per_site, reduce_results, resolve, run_sub_rounds, total
from onion.reducible import reduce_settings
from onion.v6.entrypoint import make_envelope, should_forward

SITES = ["site-1", "site-2"]


def expect(exc_type, fn):
    try:
        fn()
    except exc_type as e:
        return e
    raise AssertionError(f"expected {exc_type.__name__}")


def close(a, b, eps=1e-9):
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
    return abs(a - b) < eps


def test_builtin_reducers():
    results = [
        {"model_weights": {"w": [[1.0, 2.0], [3.0]], "b": 0.0}, "sample_size": 1, "metrics": {"acc": 0.5}},
        {"model_weights": {"w": [[5.0, 6.0], [7.0]], "b": 4.0}, "sample_size": 3, "metrics": {"acc": 0.7}},
    ]
    reduced = fedavg(results, SITES)
    assert close(reduced["model_weights"], {"w": [[4.0, 5.0], [6.0]], "b": 3.0}), reduced
    assert reduced["sample_size"] == 4 and isinstance(reduced["sample_size"], int)
    assert reduced["metrics"] == {"site-1": {"acc": 0.5}, "site-2": {"acc": 0.7}}, reduced
    assert set(fedavg(results, SITES, others="drop")) == {"model_weights", "sample_size"}

    assert total([[1, 2], [3, 4]], SITES) == [4, 6]
    assert total(results, SITES, keys=["sample_size"], others="drop") == {"sample_size": 4}
    assert per_site(results, SITES) == dict(zip(SITES, results))

    bad = [{"model_weights": [1.0], "sample_size": 1}, {"model_weights": [1.0, 2.0], "sample_size": 1}]
    assert "shape" in str(expect(ValueError, lambda: fedavg(bad, SITES)))
    expect(TypeError, lambda: fedavg([{"model_weights": "x", "sample_size": 1}] * 2, SITES))
    expect(KeyError, lambda: fedavg([{"model_weights": [1.0]}] * 2, SITES))
    expect(ValueError, lambda: fedavg([{"model_weights": [1.0], "sample_size": 0}] * 2, SITES))
    expect(TypeError, lambda: fedavg([{"model_weights": [1.0], "sample_size": True}] * 2, SITES))
    print("built-in reducers: ok", flush=True)


def test_allowlist():
    assert resolve("onion.reduce:fedavg") is fedavg
    for ref in ("os:system", "onion.reduce:resolve", "onion.reduce:importlib", "subprocess:call"):
        expect(PermissionError, lambda: resolve(ref))
    fn = resolve("test.test_reduce:my_reducer", allowed=["test.test_reduce:*"])
    assert (fn.__module__, fn.__name__) == ("test.test_reduce", "my_reducer")  # (a copy when run as __main__)
    assert reduce_results({"ref": "test.test_reduce:my_reducer"}, [1, 2], SITES,
                          allowed=["test.test_reduce:my_reducer"]) == {"n": 2}
    expect(ValueError, lambda: resolve("test.test_reduce:SITES", allowed=["test.test_reduce:*"]))
    print("reducer allowlist: ok", flush=True)


def my_reducer(results, sites):
    return {"n": len(results)}


def test_sub_rounds():
    """The loop the Flare server runs: reduce after each round, feed back, repeat."""
    env = Envelope(method="step", package="examples.echo", kwargs={"value": 0}, mode=Mode.REDUCE,
                   reducer=onion.fedavg(weights="value", by="n"), feedback={"value": "value"}, sub_rounds=2)
    calls = []

    def run_round(call, sub_round):
        calls.append(call.kwargs["value"])
        return [{"value": call.kwargs["value"] + n, "n": n} for n in (1, 3)], SITES

    reduced, sites = run_sub_rounds(env, run_round)
    # round 1: (1*1 + 3*3)/4 = 2.5; round 2: (1*3.5 + 3*5.5)/4 = 5.0
    assert calls == [0, 2.5] and reduced == {"value": 5.0, "n": 4} and sites == SITES, (calls, reduced)

    bad_feedback = Envelope(**{**env.to_dict(), "feedback": {"nope": "value"}})
    expect(KeyError, lambda: run_sub_rounds(bad_feedback, run_round))
    forbidden = Envelope(**{**env.to_dict(), "reducer": {"ref": "os:system"}})
    calls.clear()
    expect(PermissionError, lambda: run_sub_rounds(forbidden, run_round))
    assert not calls  # refused before any site runs
    print("sub-round loop: ok", flush=True)


def test_decorator_and_envelope():
    import examples.mnist
    import examples.mnist_reduce

    settings = reduce_settings(examples.mnist_reduce.local)
    assert settings["sub_rounds"] == 2 and settings["reducer"]["ref"] == "onion.reduce:fedavg"
    assert reduce_settings(examples.mnist.local) is None  # wrapping doesn't touch the original

    env = make_envelope({"method": "local", "kwargs": {"config": {}}}, "examples.mnist_reduce", "img")
    assert env.mode is Mode.REDUCE and env.sub_rounds == 2 and env.feedback == {"model_weights": "model_weights"}
    assert Envelope.from_dict(env.to_dict()) == env
    assert make_envelope({"method": "local"}, "examples.mnist").mode is Mode.PASSTHROUGH
    # central still runs on the bridge node itself: the markers survive the wrapping
    assert should_forward("examples.mnist_reduce", "local")
    assert not should_forward("examples.mnist_reduce", "central")

    # the decorated function still runs as before
    assert examples_echo_step(value=1.5) == {"value": 2.5, "n": 1, "data_path": None}
    expect(ValueError, lambda: onion.reducible(onion.fedavg(), sub_rounds=0))
    expect(TypeError, lambda: onion.reducible("onion.reduce:fedavg"))
    expect(ValueError, lambda: onion.reducer("no_function_here"))
    print("decorator and envelope: ok", flush=True)


def examples_echo_step(**kwargs):
    from examples.echo import step
    return step(**kwargs)


if __name__ == "__main__":
    test_builtin_reducers()
    test_allowlist()
    test_sub_rounds()
    test_decorator_and_envelope()
