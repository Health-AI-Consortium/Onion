# Onion: plan for plug-in v6 → Flare interoperability

Scope for now: **vantage6 (v4.x) as the top layer, NVIDIA FLARE as the bottom layer.**
The reverse direction comes later.

## Progress

- [x] Plan written (2026-12-01)
- [x] Phase 0: get the PoC running again (2026-12-01)
- [x] Phase 1: package layout + MNIST example as a plain v6 algorithm (2026-12-01)
- [x] Phase 2: `OnionExecutor` (in-process) + data shim (2026-12-01)
- [x] Phase 3: `OnionController` (passthrough) (2026-12-01)
- [ ] Phase 4: bridge agent + v6 entrypoint + result flattening
- [ ] Phase 5: Docker run mode in the executor
- [ ] Phase 6: hierarchical reduce (opt-in decorator)
- [ ] Phase 7: persistent Flare job across rounds

### Status after phases 0-1 (2026-12-01)

Layout: `onion/protocol.py` (Envelope, wrap/flatten results), `onion/bridge/flare.py`
(runs a Flare job script in `.venv-nvf`; contract: `--envelope --n_clients --output`),
`onion/bridge/v6.py` (v6 → v6, ex-`sub_central`), `onion/v6/mock.py` (`MockClient`),
`examples/mnist/` (plain v6 algorithm) with its hand-written Flare app in
`examples/mnist/flare/`. Old `common/`, `src_v6/`, `src_flare/`, `adapters/`,
`test_v6.py` are gone.

Tests (run from repo root, all passing):
- `python -m test.test_protocol`: envelope format
- `python -m test.test_mnist_flat`: example on flat mocked v6 (in CI)
- `python -m test.test_mnist_v6_flare`: example's `local` via the bridge on Flare SimEnv (~1 min, not in CI)

Findings to carry into the next phases:
- **The nvflare env has no vantage6.** `examples/mnist/__init__.py` skips `central`
  when vantage6 is missing. The in-process executor (phase 2) will hit this for any
  user package, and `@data`/`@algorithm_client` decorators need
  `vantage6-algorithm-tools`. Check whether that package alone fits in the nvflare
  env (the uv conflict is declared against the whole vantage6 group).
- **Per-site data:** all SimEnv sites (and all mocked v6 orgs) read the same
  `DATA_PATH`, so they produce identical results. The data shim needs a per-site
  mapping (e.g. keyed on `flare.get_site_name()`).
- **Config via `train_args`:** nvflare's secret scanner warns about the base64 config
  on the command line. The generic executor should get the envelope from
  `FLModel.meta`, not `train_args`.
- The example's Flare job reads `config['sub_rounds']` (default 1) for the number of
  Flare rounds per bridge call, and returns a `local`-shaped result (REDUCE-like:
  the Flare network looks like one big site).
- `main.py` now runs `central` on one org (the first participating org) instead of
  on all of them, and passes the collaboration id rather than the collaboration dict.

### Status after phase 2 (2026-12-01)

- `onion/flare/executor.py` (`OnionExecutor`): Flare client script. It takes the
  envelope from `FLModel.meta["onion_envelope"]` and runs it **the way a v6 node
  does**: a subprocess calling vantage6's own `wrap_algorithm()` with `PKG_NAME`,
  `INPUT_FILE`/`OUTPUT_FILE`/`TOKEN_FILE` and the database env vars, base32-encoded
  like a node does (except `PKG_NAME`, which vantage6 reads before decoding). It
  replies with `meta["onion_result"]` or `meta["onion_error"]`. `run_envelope()`
  works without Flare.
- This resolves the "nvflare env has no vantage6" finding: the algorithm runs with
  the interpreter from the site config (dev: `.venv/bin/python`), not in the nvflare
  env. Phase 5 swaps the subprocess for `docker run` with the same env/files.
- `onion/flare/site.py`: per-site config via `ONION_SITE_CONFIG` (`python`,
  `allowed_packages`, `databases` → `@data`, `env` e.g. `DATA_PATH`); one file per
  site, or `{"sites": {...}}` for simulation.
- `onion/flare/controller.py` (`OnionController`): minimal passthrough controller,
  needed to test the executor in SimEnv. Reads the envelope from a file at run time
  (so weights don't go into the job config) and writes
  `{"results", "sites", "errors"}` to an output file.
- `examples/echo`: tiny v6 algorithm for plumbing tests.
- Tests: `test.test_executor` (no Flare; in CI) and `test.test_flare_executor`
  (nvflare env, SimEnv, ~40 s: per-site data, errors, MNIST `local` per partition).
- Left for phase 3: a Flare recipe/job script around the controller that satisfies
  the bridge contract and becomes `run_flare_job`'s default (in `onion/flare/`),
  reduce mode and sub-rounds, timeouts, and the harmless "Persistor persistor must
  be a LearnablePersistor" warning (the controller doesn't use a persistor).
- Moved the Flare-on-top experiment to `experiments/flare_top/`.
- **Full-chain acceptance test** `test.test_mnist_v6_central_flare`: top-level v6
  `central` over [regular org, bridge org]; the bridge org runs `run_flare_job`
  (Flare SimEnv, 2 sites) once per top-level round. Bridge orgs are mocked via
  `MockClient(bridges={org: fn})`, which also flattens passthrough results in
  `wait_for_results`; that mock is the behaviour phase 4 must implement for real.
  `--fast` runs only a fake in-process passthrough bridge (in CI). Phases 3-4 must
  keep this test passing. Known gap: the MNIST Flare app reads one `DATA_PATH`, so
  both Flare sites train on the same data (the generic executor fixes this).

### Status after phase 3 (2026-12-01)

- `onion/flare/recipe.py` (`OnionRecipe`): FedJob with `OnionController` on the
  server and `OnionExecutor` (ScriptRunner, `FrameworkType.RAW`) on the clients. The
  envelope is shipped **with the job** (server custom dir) and the controller writes
  `onion_output.json` into its run dir, which comes back with the job result
  (`read_output(result_dir)`). No shared filesystem assumed, so this should carry
  over to a real deployment (phase 4).
- `onion/flare/job.py`: default job script of `run_flare_job` (contract unchanged).
  Runs the recipe in `SimEnv` and returns `wrap_results(results, sites)`. Any site or
  server error → `{"error": ...}` + exit 1 → `RuntimeError` at the bridge, with the
  per-site messages.
- Controller: passthrough only; rejects REDUCE / `sub_rounds != 1` (phase 6).
  `persistor_id=""` removed the persistor warning. Timeout parameter (default: wait
  forever) exists on the recipe/job script but isn't exposed through the bridge
  contract yet.
- Executor: a broken site config no longer crashes the site; every task gets the
  config error back instead.
- `examples/mnist/flare/` stays as an example of a **custom** job script
  (`run_flare_job(..., job_script=...)`), tested by `test.test_mnist_v6_flare`.
- Tests: `test.test_flare_job` (nvflare env, replaces `test_flare_executor`);
  `test.test_mnist_v6_central_flare` now uses the generic job: the central averages
  over org 0 + 2 Flare sites, each on its own MNIST partition (3 distinct results),
  plus an error case. ~1 min.
- Open: every bridge call starts a fresh simulator and `uv sync` (phase 7 for
  persistence); `RESULT_KEY` names exist in both `onion.protocol` (`"__onion__"`)
  and `onion.flare.executor` (`"onion_result"`, FLModel meta), which is easy to mix up.

## Core idea

The bridge does **not** need to know the central logic. In vantage6, the user's
`central` already runs at the top layer and drives every round. All it ever sends
to a bridge node is a **local** task: `{method, kwargs}` plus an image. So the
lower layer only has to answer one question: **"run this v6 function on all my
sites and give back something shaped like a v6 result."**

That leaves one real semantic decision: how to combine N sub-site results into
what the top layer expects. Two modes:

| Mode | What the bridge returns | User code change | Trade-off |
|---|---|---|---|
| **Passthrough** (default) | One result per Flare site, flattened so the top `central` sees them as extra orgs | None | Top layer sees per-site results; one Flare round per top-level round |
| **Hierarchical reduce** (opt-in) | One aggregated result, possibly after several sub-rounds | One decorator on `local` | The user has to declare how to aggregate |

## Architecture

```
User → v6 server → top central (user code, unchanged)
                     └─ task.create(method="local", kwargs) → orgs [A, B, BRIDGE]
                                                                    │
                    BRIDGE v6 node: onion entrypoint sees ONION_BRIDGE=flare
                       └─ forwards envelope {image, method, kwargs, mode} to
                          Onion bridge agent (separate service, own nvflare venv)
                             └─ submits generic Flare job:
                                 server: OnionController (broadcast, collect, passthrough/reduce)
                                 client: OnionExecutor (runs v6 method → FLModel)
```

Three generic pieces, all written once and with no per-application code:

1. **`OnionExecutor` (Flare client script).** Does `flare.receive()`, reads the
   envelope from `FLModel.meta`, runs the v6 function, and sends the result back.
   - **In-process** (sim/dev): `importlib.import_module(pkg).<method>(**kwargs)`,
     like `MockAlgorithmClient` does.
   - **Docker** (prod): run the user's v6 image as a v6 node would (the
     `INPUT_FILE` / `OUTPUT_FILE` / `TOKEN_FILE` env vars and the image's normal
     `wrap_algorithm()` entrypoint). The image runs unmodified, which is what
     makes it plug-in.
   - **Data shim:** v6 `@data` decorators read database info from env vars set by
     the node. The executor needs a per-site config that maps database labels to
     local paths/URIs and sets those env vars.

2. **`OnionController` (Flare server workflow).** A custom `ModelController`
   that replaces `FedAvgRecipe`. Broadcasts the envelope, collects results, and
   either returns them all (passthrough) or applies the declared reducer. Writes
   its output as JSON; it doesn't assume the payload is model weights.

3. **Onion v6 entrypoint, in the user's image.** Replaces `wrap_algorithm()`; the
   only Dockerfile change is `pip install onion` plus a different `CMD`.
   - On a normal node: behaves exactly like v6.
   - On a bridge node (env var injected through the node's algorithm env config):
     forwards the envelope to the bridge agent and returns
     `{"__onion__": {"results": [...]}}`.
   - In the central container: patches `AlgorithmClient.wait_for_results` to
     flatten those envelopes, so the user's result loop sees more entries.

**Why the bridge agent is a separate service:**
- v4 algorithm containers are network-isolated; reaching the Flare admin port
  means whitelisting it in the node config anyway.
- The Flare admin startup kit (credentials) shouldn't live in user images.
- It removes the v6/nvflare dependency clash (currently worked around with
  `.venv-nvf` and `uv sync` at runtime).

## Phases

**Phase 0: get the PoC running again.** Known breakages:
- `adapters/v6_flare.py` passes `--input_path`, but `launch_job.py` requires
  `--config_path --n_clients --num_rounds` and reads a nonexistent `args.model_path`.
- `launch_job.py` passes `--config ...`, but `src_flare/client.py` expects `--config_b64`.
- `src_v6/client.py`: `self.onionTaskTask` typo; `create` calls `super().create`
  positionally.
- The `__main__` in `v6_to_flare.py` uses the old `(config, model_weights)` signature.
- `hub_client.py` imports `encode_config` from `job` instead of `common.util`.

**Phase 1: package layout.** `onion/protocol.py` (envelope schema: image, method,
kwargs, mode, reducer ref, version), plus `onion/v6/`, `onion/flare/`,
`onion/bridge/`. Move the MNIST-specific code into `examples/mnist/` as a plain v6
algorithm with no Onion logic and no `network_depth`. Acceptance test: **the
example runs on a flat v6 network and on v6→Flare without edits.**

**Phase 2:** `OnionExecutor` in-process mode plus the data shim; test in Flare `SimEnv`.

**Phase 3:** `OnionController` in passthrough mode; one-round Flare job per bridge task.
The generic job script lives in `onion/flare/` (not `examples/`) and becomes the
default `job_script` of `onion.bridge.flare.run_flare_job`.

**Phase 4:** bridge agent (SimEnv for dev, Flare API session + job submit for
prod), bridge-node detection in the entrypoint, result flattening in the central.
Test: `MockAlgorithmClient` on top, SimEnv below.

**Phase 5:** Docker run mode in the executor. Flare sites opt in with an image
allowlist (this executes arbitrary v6 images); wire in the site data config.

**Phase 6: hierarchical reduce, opt-in.**
```python
@onion.reducible(
    reduce=onion.fedavg(weights="model_weights", by="sample_size"),
    feedback={"model_weights": "model_weights"},  # result key -> kwarg for next sub-round
    sub_rounds=1,
)
@data(1)
def local(df, config, model_weights): ...
```
The decorator only attaches metadata that the entrypoint serialises into the
envelope. Built-in reducers (FedAvg, sum, concat) plus `"module:function"` refs.

**Phase 7: performance.** A persistent Flare job per top-level session: the
controller waits for the next envelope instead of exiting. Keyed on the parent
task/job id.

**Later:**
- Org ↔ site mapping (which Flare sites take part; site names in the envelope).
- Reverse direction (Flare on top, v6 below). Flare client scripts are
  `receive`/`send` loops, not functions, so running user Flare code on v6 nodes
  needs a Flare client-API shim inside a v6 container. Expect a declared train
  function in that direction.

## What the user ends up changing
- **Passthrough:** the base image / `CMD` in the Dockerfile. Nothing else.
- **Reduce:** that, plus one decorator on `local`.
- **Admins:** a bridge flag on the bridge v6 node, a bridge agent with the Flare
  admin kit, and a data/image config on each Flare site.
