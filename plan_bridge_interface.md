# Plan: one `Bridge` base class that `BridgeClient` calls directly

Goal: make the call path from a sub-central to the network below easy to follow.
`BridgeClient.task.create` should visibly call *the bridge* (`FlareBridge`,
`V6Bridge`, ...), the way `AlgorithmClient.task.create` visibly sends a task to the
server. Every bridge subclasses one base class, so `BridgeClient` keeps working with
any lower network.

Behaviour doesn't change. This is a readability and extensibility refactor.

## Where we stand

The call chain today:

```
entrypoint.run_bridge
  with bridge_from_env().rounds() as network:      # FlareBridge / V6Bridge: settings only
      run_sub_central(package, input, network)     # network: ServedJobScript / V6Network
          BridgeClient(package, network)
              task.create  -> self.network.run(envelope)
              organization.list -> self.network.sites()
```

- `BridgeClient` already sends each `task.create` to the lower network
  (`onion/v6/sub_central.py:127`), and it already does this without knowing the
  network's kind. The `LowerNetwork` `Protocol` (`onion/v6/sub_central.py:22`) has two
  methods: `run` and `sites`.
- What makes the chain hard to read is that each bridge kind is split into two objects:
  - a **settings object** (`FlareBridge`, `V6Bridge`): parses `ONION_*`, has
    `configured`, and `rounds()`;
  - a **session object** that `rounds()` yields (`ServedJobScript`, `V6Network`):
    the object `BridgeClient` actually calls.

  Reading `BridgeClient`, you see `self.network.run(...)` and have to trace back
  through the entrypoint to find out it is a `ServedJobScript` from
  `FlareBridge.rounds()`.
- `LowerNetwork` is a structural `Protocol`. Nothing subclasses it, so nothing in
  `FlareBridge` or `V6Bridge` says they belong together. They only share
  `configured` and `rounds()` by convention.

## Constraint: one session per bridge call

`task.create` can't simply start a Flare job, or log in to the lower v6 server, each
time it is called:

- **Flare:** all rounds of one bridge call share one Flare job (archive/PLAN.md
  phase 8). Starting a job costs much more than running a round.
- **v6:** `V6Bridge` logs in once per bridge call.

So the bridge object has to hold that session across `task.create` calls and close it
at the end. Today `rounds()` does that. After the refactor, the bridge does it
itself:
- it opens the session lazily, on the first `run`/`sites`;
- `close()` (or leaving the `with` block) ends it.

Constructing a bridge must stay free of side effects:
- `entrypoint.is_bridge_node()` builds bridges just to see which kind is configured;
- `bridge_from_env()` builds both kinds every time.

The Flare job itself already starts only at the first request (`onion/flare/serve.py`).
So the only real change is when the job script subprocess starts: at the first round
instead of when `rounds()` is entered.

## Design

### `onion/bridge/base.py`: `Bridge`

```python
class Bridge(ABC):
    """The network below a bridge node, as BridgeClient uses it. One instance per
    bridge call: it opens its session (a Flare job, a login) at the first call and
    ends it at close()."""

    @abstractmethod
    def sites(self) -> list[str]: ...          # sorted site names
    @abstractmethod
    def run(self, envelope: Envelope) -> dict: ...  # {"results": [...], "sites": [...]}

    def close(self) -> None: ...               # default: nothing to end
    def __enter__(self): return self
    def __exit__(self, *exc): self.close()
```

It replaces `LowerNetwork`. `configured` and settings parsing stay on the subclasses,
because only `bridge_from_env` uses them.

### `FlareBridge(Bridge)` (`onion/bridge/flare.py`)

- Settings: unchanged (`__init__(getenv)`, `configured`, `job_args()`).
- `self._served: ServedJobScript | None = None`, plus `_session()`, which starts it on
  first use with the same command `rounds()` uses now.
- `run(envelope)` and `sites()` call `self._session().run(...)` / `.sites()`.
- `close()` closes `_served` if it was started. After `close()`, `run`/`sites` raise
  `RuntimeError("bridge call already ended")`, so a bridge can't quietly start a
  second job.
- `rounds()` goes away.
- `ServedJobScript` stays as the transport (the job script protocol). It is still
  tested on its own (`test_served_job_script`, `test_flare_job`).

### `V6Bridge(Bridge)` (`onion/bridge/v6.py`)

- Settings: unchanged.
- `self._network: V6Network | None`, created on first use from `self.connect()`.
  `run`/`sites` call it. `close()` is the default (nothing to end) and marks the bridge
  as closed.
- New `V6Bridge.from_client(client, collaboration, organizations=None, databases=None,
  timeout=None)`. It builds a bridge around an already logged-in client and skips
  env parsing. Tests and `test_v6_prod` currently pass `V6Network(client, ...)`
  straight to `run_sub_central`, so they need this.
- `rounds()` goes away. `V6Network` stays as the per-round logic (its tests are
  unchanged).

### `BridgeClient` and `run_sub_central` (`onion/v6/sub_central.py`)

- `BridgeClient(package, bridge: Bridge, ...)`: `self.bridge` instead of
  `self.network`.
  - `Task.create` calls `client.bridge.run(envelope)`.
  - `sites()` calls `self.bridge.sites()`.
- Optional: raise `TypeError` in `__init__` if `bridge` isn't a `Bridge`. This makes
  the contract nominal. See open questions.
- `run_sub_central(package, input_data, bridge, image=None, client=None)`.
- Delete `LowerNetwork`.
- Update the module docstring.

### Entrypoint (`onion/v6/entrypoint.py`)

```python
with bridge_from_env() as bridge:
    result = run_sub_central(package, input_data, bridge, os.environ.get(IMAGE))
```

### Test helper (`onion/v6/mock.py`)

`InProcessNetwork` becomes `InProcessBridge(Bridge)`. Same behaviour, and it still
records `envelopes`.

## Phases

### Phase 1: base class, bridges adopt it

- Add `onion/bridge/base.py` and export `Bridge` from `onion.bridge`.
- `FlareBridge` and `V6Bridge` subclass `Bridge` with lazy sessions and `close()`.
  Add `V6Bridge.from_client`. Remove `rounds()`.
- `InProcessNetwork` becomes `InProcessBridge`.
- Docstrings in `onion/bridge/__init__.py`, `flare.py`, `v6.py`.

Check:
- `test_bridge_settings` and `test_bridge_selection` pass unchanged. Construction
  doesn't start anything.
- New unit checks:
  - a `FlareBridge` starts no subprocess until `run`/`sites`;
  - `close()` without a start is a no-op;
  - `run` after `close()` raises.

  To test this without nvflare, either give `FlareBridge` a test-only keyword argument
  for the command it starts (not an env var), or patch `ServedJobScript`. Choose during
  implementation.

### Phase 2: `BridgeClient`, `run_sub_central` and the entrypoint take a `Bridge`

- Make the changes listed under Design and delete `LowerNetwork`.
- Update `onion/sub_central.py`'s module docstring, which names `BridgeClient`'s lower
  network.

Check: `test_bridge.test_sub_central`, after renaming `client.network` to
`client.bridge` and `InProcessNetwork` to `InProcessBridge`, and `test_entrypoint`.

### Phase 3: remaining tests and docs

- `test_v6_bridge`: the `rounds()` block becomes `with b as bridge:`. It still
  asserts one login for two rounds.
- `test_mnist_v6_central_v6`, `test_mnist_v6_central_mixed` and `test_v6_prod`:
  `V6Network(lower, COLLABORATION)` becomes `V6Bridge.from_client(lower,
  COLLABORATION)`.
- `test_mnist_v6_central_flare`, `test_mnist_v6_central_mixed`: `InProcessNetwork`
  becomes `InProcessBridge`.
- Update the README (module table, `onion.bridge.v6` section), PLAN.md's "a Flower
  sub-network later is one more bridge kind" note (now: subclass `Bridge`, plus an
  entry in `bridge_from_env`), and the entrypoint docstring.
- Leave the archived plans and `plan_v6_bridge.md` as they are; they are history.
- Overlap with `test_audit.md`: items 1a/1b touch the same test files. Do those
  first, or together with this phase, to avoid editing tests that will be removed.

Check: the CI tests (`.github/workflows/github_actions.yaml`) and, if available, one
manual Flare sim run (`test_mnist_v6_central_flare` without `--fast`). That run
confirms the lazy start still gives one job per bridge call.

## Open questions

1. **Nominal check in `BridgeClient`:** should it `isinstance`-check `Bridge`, or
   rely on duck typing as now? A check catches passing a stale `V6Network`, but it
   forces every test double to subclass `Bridge`. Suggestion: check it, since all
   doubles are in-repo.
2. **`from_client` vs. a settings split:** a cleaner long-term shape separates parsing
   (`FlareBridge.from_env(getenv) -> FlareBridge | None`) from the constructor (plain
   values). That would also remove `configured`. It is a larger change. Suggestion:
   only `V6Bridge.from_client` now, the full split later if a third bridge kind
   arrives.
3. **Reuse after `close()`:** raise (proposed), or allow reopening a new session?
   Raising keeps "one bridge object = one bridge call = one Flare job" explicit.

## Status (2026-12-09): done

Decisions: the open questions above went with the suggestions. `BridgeClient` checks
that it gets a `Bridge` (`TypeError` otherwise). Only `V6Bridge.from_client` was
added; settings parsing stays on the bridges. A bridge raises `RuntimeError` once it
has been closed.

- `onion/bridge/base.py`: `Bridge` is a template. The public `run`/`sites`/`close`/
  `session()` and the context manager are shared. Subclasses implement `_open`,
  `_run` and `_sites`, plus `_close` if their session needs ending. `onion.bridge`
  exports `Bridge`.
- `FlareBridge`: its session is a `ServedJobScript`, started at the first `run`/`sites`
  and closed at `close()`. `rounds()` is gone.
- `V6Bridge`: its session is a `V6Network`, made with `connect()` at first use.
  `from_client` gives a bridge whose session is already set. `rounds()` is gone.
- `BridgeClient(package, bridge)`: `task.create` calls `self.bridge.run(envelope)`.
  `LowerNetwork` is gone. The entrypoint does `with bridge_from_env() as bridge:`.
- `onion.v6.mock.InProcessBridge` (was `InProcessNetwork`). It is a `Bridge` whose
  session is itself. `mock.py` already had a `Bridge` type alias (the callable that
  `MockClient` uses for bridge orgs), so the base class is imported there as
  `BridgeBase`.
- Tests:
  - new `test_bridge.test_flare_bridge_session`: lazy start, one job script for all
    rounds, stopped at the end of the block, unusable after `close()`; uses the
    existing fake nvflare python;
  - `test_v6_bridge`: one login per bridge call, use after `close()`, `from_client`;
  - the `BridgeClient` type check;
  - other tests renamed. `test_v6_prod` still uses `V6Network` directly, but only to
    inspect the lower server, so it is unchanged.
- Docs: README (module table, sub-central and v6 bridge sections), the PLAN.md note
  on adding a bridge kind, and docstrings. The historical phase notes in PLAN.md and
  `plan_v6_bridge.md` still mention `rounds()`, on purpose.

Checks: the 9 CI tests and flake8 pass. The Flare simulator chain
(`python -m test.test_mnist_v6_central_flare`, without `--fast`) passes too.
