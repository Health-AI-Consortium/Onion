# Onion: plan for plug-in v6 → Flare interoperability

Scope for now: **vantage6 (v4.x) as the top layer, NVIDIA FLARE as the bottom layer.**
The reverse direction comes later.

## Progress

- [x] Plan written (2026-12-01)
- [x] Phase 0: get the PoC running again (2026-12-01)
- [x] Phase 1: package layout + MNIST example as a plain v6 algorithm (2026-12-01)
- [x] Phase 2: `OnionExecutor` (in-process) + data shim (2026-12-01)
- [x] Phase 3: `OnionController` (passthrough) (2026-12-01)
- [x] Phase 4: v6 entrypoint (bridge node runs the Flare job itself) + result flattening (2026-12-03)
- [x] Phase 5: Docker run mode in the executor (2026-12-03)
- [x] Phase 6: hierarchical reduce (opt-in decorator) (2026-12-03)
- [-] Phase 7: persistent Flare job across rounds: tried and dropped (2026-12-04)
- [x] Phase 8: user logic on the bridge node (sub-central) (2026-12-04)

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

### Status after phase 4 (2026-12-03)

- `onion/v6/entrypoint.py`: `CMD ["python", "-m", "onion.v6.entrypoint"]` replaces
  `wrap_algorithm()` (the repo's `Dockerfile` uses it).
  - Regular node / central container: `wrap_algorithm()`, plus flattening: patches
    `AlgorithmClient.Result.from_task`, so both `wait_for_results` and direct
    `result.from_task` calls see per-site results.
  - Bridge node = `ONION_FLARE_STARTUP_KIT` (prod) or `ONION_FLARE_ENV` (`sim` for
    tests) is set. The entrypoint decodes the node's env vars, turns the task input
    into an envelope and runs the Flare job script itself, with the image's second
    venv (`ONION_NVFLARE_PYTHON`, default `/opt/onion-nvf/bin/python`). Settings:
    `FlareBridge` in `onion/bridge/flare.py` (`ONION_FLARE_N_CLIENTS`,
    `ONION_FLARE_TIMEOUT`, `ONION_FLARE_USERNAME`, `ONION_FLARE_JOB_SCRIPT`).
  - What a bridge node forwards: every method **except** `@algorithm_client`
    functions (vantage6 marks them with `wrapped_in_algorithm_client_decorator`), so
    a `central` landing on the bridge org still runs there. `ONION_BRIDGE_METHODS`
    overrides this. `MockClient` applies the same rule. (Removed after phase 8: a
    bridge node only bridges, so it takes over every task.)
  - Envelope `image`: `ONION_IMAGE`, otherwise the `image` claim of the container
    token (JWT, read without verifying). `package` = `PKG_NAME`.
- **No bridge agent.** A first version had a separate HTTP service in the nvflare env.
  Dropped: Flare already queues jobs and reports status/results, and the two things
  the agent solved are handled otherwise. The dependency clash
  (`vantage6-algorithm-tools==4.15.3` pins `sqlalchemy==1.4.46`, `nvflare==2.9.1` needs
  `>=2.0.16`; checked with `uv pip compile`) by a second venv in the image; the
  credentials question is under "Concerns to review".
- `deploy/nvflare-env/`: sample `pyproject.toml` (nvflare only) + `install.sh` (uv, or
  venv + pip) that builds the second venv and installs `onion` into it with
  `--no-deps`. ~200 MB. The `Dockerfile` runs it. Verified: the full-chain test passes
  with a venv made by `install.sh` (non-editable `onion`).
- `onion/flare/job.py`: `--env prod --startup_kit ... [--username ...]` submits to a
  running deployment through `ProdEnv`; `n_clients` is then the minimum number of
  sites. `--timeout` is now reachable from the bridge (`ONION_FLARE_TIMEOUT`).
- `onion/bridge/flare.py`: `run_job_script` (shared by `FlareBridge` and the dev
  shortcut `run_flare_job`). No `uv sync` per bridge call on a bridge node.
- `onion/v6/mock.py`: `run_as_node()` runs the entrypoint as a subprocess the way a v6
  node starts an algorithm (files + base32-encoded env); `node_bridge(env)` makes that
  a `MockClient` bridge.
- Renamed the executor's FLModel meta keys to `ENVELOPE_META_KEY` / `RESULT_META_KEY`
  / `ERROR_META_KEY` (no more clash with `onion.protocol.RESULT_KEY`).
- Tests: `test.test_bridge` (in CI, no nvflare): the entrypoint on a regular node and on
  a bridge node with a fake job script (method override, failing job, misconfigured
  node), `FlareBridge` settings, `should_forward`, flattening.
  `test.test_mnist_v6_central_flare`: the bridge org is now the real entrypoint as a
  subprocess running Flare SimEnv (~55 s); needs `.venv-nvf` (or `ONION_NVFLARE_ENV`).
- Decision: the executor reports algorithm errors in `FLModel.meta` instead of
  failing the Flare task. This keeps the error text and the other sites' results,
  but Flare's own `ignore_result_error` / `min_responses` handling doesn't apply.
  "Continue with N-1 sites" (phase 6 or later) has to be built in Onion.
- Not a concern, just noted: `test_mnist_flat` accuracies vary a little between runs
  despite the seed (pre-existing; e.g. 0.69-0.71).

### Status after phase 5 (2026-12-03)

- `OnionExecutor` has two runners, chosen per site (`runner` in the site config):
  - `docker` (production): `docker run --rm` of the envelope's image, **unmodified**,
    with the image's own entrypoint (`wrap_algorithm()` or the Onion entrypoint,
    which acts as a regular node there). Same interface as a v6 node: run files
    mounted at `/mnt/onion` (`INPUT_FILE`/`OUTPUT_FILE`/`TOKEN_FILE`), env vars
    base32-encoded and passed through an `--env-file` (not the command line).
  - `python` (dev/sim, the default): the subprocess runner from phase 2.
- Site config additions (`onion/flare/site.py`): `allowed_images` (fnmatch
  patterns; **required** for the docker runner, `["*"]` to allow any), `mounts`
  (host → container, read-only), `docker` (`network`, default `none`; `pull`,
  default `missing`; extra `args`, e.g. GPUs).
- Data: file databases (a URI that is an existing host path) are mounted read-only at
  `/mnt/data/<label>/<name>` and their URI rewritten; other URIs pass through.
  `env` values are container-side (e.g. `DATA_PATH=/mnt/mnist` + a mount).
- The run dir is `0o733` so images running as a non-root user can write their output.
- Tests: `test.test_docker_executor` (needs docker; builds `onion-echo:dev` and
  `onion-mnist:dev` from the repo's Dockerfile, ~35 s cached): env encoding, mounts,
  `@data` with a mounted csv, MNIST `local`, allowlist, `--network none`, errors.
  `test.test_mnist_v6_central_flare --docker` (~75 s): the full chain with both Flare
  sites running `onion-mnist:dev` in docker; same metrics as the python runner. Not
  in CI (image builds).

### Status after phase 6 (2026-12-03)

- `@onion.reducible(reduce=..., feedback={...}, sub_rounds=n)` (`onion/reducible.py`)
  marks a v6 function; it wraps (doesn't mutate) the function and keeps other
  decorators' markers. On a bridge node, `make_envelope` (`onion/v6/entrypoint.py`)
  turns a marked method into a `Mode.REDUCE` envelope; `MockClient` does the same.
- **The reduce runs on the Flare server** (`OnionController`), so per-site results
  stay in the Flare network and only the reduced result goes up. `job.py` returns it
  unwrapped: the top layer sees the whole Flare network as one org (no flattening,
  so the org ↔ result mapping is kept). `sub_rounds` rounds, reducing after each;
  `feedback` maps reduced-result keys to the next round's kwargs. Strict: a failing
  site stops the job.
- Reducers (`onion/reduce.py`, stdlib only, JSON values): `fedavg` (weighted mean of
  one key by another, which is summed), `total` (element-wise sum), `per_site`
  (`{site: result}`); keys a reducer doesn't combine become `{site: value}`
  (`others="per_site"`, default) or are dropped (`"drop"`). Spec builders with the
  same names in `onion` (`onion.fedavg(...)`); `onion.reducer("module:function",
  **kwargs)` for others. The plan's "concat" became `per_site`.
- **Server-side reducer allowlist**: the server only runs the built-ins plus fnmatch
  patterns in `ONION_ALLOWED_REDUCERS` (its own env). The envelope comes from the
  layer above, so it can't name arbitrary functions (`os:system` is refused before
  any site runs). User reducers in the user's package can't run there (the server
  doesn't have it), only ones a server admin installed and allowed.
- Envelope: `reducer` is now a spec `{"ref", "kwargs"}`, new `feedback`; passthrough
  rejects `reducer`/`feedback`/`sub_rounds > 1`. `PROTOCOL_VERSION` 1 → 2.
- Controller output now has a `mode`; reduce output: `{"mode", "reduced", "sites",
  "sub_rounds", "errors"}`.
- Examples: `examples/mnist_reduce` (the MNIST example plus the decorator, 2
  sub-rounds; `examples/mnist` stays free of Onion code), `examples.echo.step`
  (reducible, numbers that are easy to check).
- Tests: `test.test_reduce` (in CI): reducers, shape/type errors, allowlist, sub-round
  loop with feedback, decorator, envelope building. `test.test_flare_job`: reduce on
  Flare (echo: exact value after 2 sub-rounds; forbidden reducer refused; MNIST 2
  sub-rounds). `test.test_mnist_v6_central_flare`: fake reduce bridge (`--fast`, CI)
  and the full chain in reduce mode (also with `--docker`); ~2 min without docker.

### Phase 7: tried and dropped (2026-12-04)

- Built: one persistent Flare job per top-level session (the vantage6 job id) on a
  deployment. `OnionController` without an envelope served envelopes sent as Flare
  app commands (submit, then poll status: app commands time out after ~5 s), and
  ended after an idle timeout.
- Measured on a local Flare deployment (`nvflare poc`): ~5 s per round in a session
  vs ~15 s for a job per round; a 3-round MNIST central ran in one Flare job.
- Dropped: nothing needs it to work (passthrough rounds are separate top-level
  rounds anyway; reduce sub-rounds already run in one job), it only saves ~10 s of
  job start-up per top-level round, which is noise next to real training. It cost:
  idle session jobs holding the server's limited job slots (`max_jobs`, 4 by
  default) until an idle timeout we'd have to guess (the bridge can't tell when a
  top-level run is over), a session key derived from the vantage6 token (untested
  against a real server), a find-or-submit race, model payloads through admin
  commands, and polling.
- Revisit if job start-up turns out slow on a real deployment (e.g. jobs needing
  admin approval), or for phase 8: there a sub-central's rounds all happen within one
  bridge call, so a job that lives exactly as long as that call (ended by the bridge:
  no session key, no idle timeout) would avoid most of the costs above.
- Kept: `test.test_flare_prod` (~3 min then, ~5 min since phase 8, not in CI) starts a local Flare deployment
  (server + 2 clients as processes) and runs the bridge in prod mode (`ProdEnv`, admin
  startup kit): passthrough, reduce, a failing round, and the full chain (3-round MNIST
  central, passthrough and reduce; one Flare job per round). This is the first test
  of the `--env prod` path. Once, `nvflare poc start` hung (no ports in use, no
  leftovers); a rerun worked.

### Status after phase 8 (2026-12-04)

- **`@onion.sub_central(central, overrides=...)`** on `local` (`onion/sub_central.py`;
  exclusive with `@onion.reducible`). On a bridge node the entrypoint runs `central`
  in the bridge container instead of forwarding `local`, with the kwargs the top layer
  sent to `local`, deep-merged with `overrides` (e.g. `{"config": {"num_rounds": 2}}`).
  Its return value is the bridge's result: the top layer sees one org.
- **Stand-in client** (`onion/v6/sub_central.py`, `BridgeClient`): `task.create` = one
  round on all sites below (organizations ignored; envelopes made as for the top
  layer, so a reducible function is reduced on the Flare server), `wait_for_results`
  / `result.from_task` = one result per site, `task.get`; anything else raises
  `NotImplementedError`. Works with plain and `@algorithm_client` centrals
  (`mock_client=`).
- **A bridge node only bridges:** it takes over every task (forward, reduce or
  sub-central), whatever the method's decorators. `should_forward()` (no
  `@algorithm_client`) and `ONION_BRIDGE_METHODS` are gone: a local function may well
  use `@algorithm_client`, and a `central` sent to the bridge org now goes below too.
- **One Flare job per bridge call** (the phase 7 follow-up): `FlareBridge.rounds()`
  starts the default job script with `--serve` (`onion/flare/serve.py`) for the whole
  call: requests on stdin, replies on a pipe (`--reply_fd`), results in files. The
  script starts one *served* job (`OnionController` without an envelope) and stops it
  when the bridge closes stdin; the job's idle timeout (`ONION_FLARE_IDLE_TIMEOUT`,
  default 600 s) only covers a bridge that died. Envelopes reach the job as app
  commands on a deployment (submit, then poll status), and through an inbox directory
  in the simulator (no admin interface there; the simulator runs in a background
  thread of the job script). A failing round fails that `task.create`, not the job.
  Custom job scripts (`ONION_FLARE_JOB_SCRIPT`) keep one job per round.
- Examples: `examples/mnist_sub_central` (the MNIST `central` as sub-central, 2
  rounds), `examples.echo.walk` (a plain-function sub-central, easy numbers).
- Tests: `test.test_bridge` (CI: entrypoint with a sub-central, stand-in client, the
  `--serve` protocol with a fake script); `test.test_flare_job` (served job in the
  simulator: 5 envelopes incl. a failing one and a reduce, one job, ~2.5 s per echo
  round after the first); `test.test_mnist_v6_central_flare` (fake sub-central bridge
  in `--fast`; full chain in SimEnv: 2 top-level rounds, each one Flare job with 2
  rounds; per-site metrics equal the reduce mode's, as they should: same FedAvg);
  `test.test_flare_prod` (local deployment: `walk` 2 rounds in one job, 19.5 s vs
  ~15 s for a one-round job, job stopped by the bridge; 3-round MNIST central with a
  sub-central). The `--docker` variant of the chain wasn't run for the sub-central.

## Concerns to review

To go over once the full setup runs in simulation. Not decided or fixed yet.

### Security

1. **Flare admin kit inside the bridge node's algorithm container.** Any algorithm
   that runs on the bridge node can read it (it has to be mounted or passed in
   through the node config). With an admin kit that means full control over the
   Flare deployment: submit any code to every site, abort or download other jobs.
   - Mitigation in Flare itself (the POC deployment of `test.test_flare_prod` also
     provisions a `lead@nvidia.com` kit to try this with): give the bridge a non-admin user (e.g. role `lead`:
     submit and manage its own jobs) and have sites refuse "bring your own code"
     (BYOC) jobs, so they only run pre-installed code (`OnionExecutor` + its
     allowlist).
   - Blocker: Flare marks a job as BYOC if an app has **any** `custom/` folder
     (`DefaultAppValidator`). `OnionRecipe` ships `executor.py` (ScriptRunner) and the
     envelope file there. Needs: executor referenced as an installed module on the
     sites, and the envelope sent another way (job config, or `FLModel.meta` from
     the controller after loading it from somewhere outside `custom/`).
2. **Allowlists.** The docker runner is default-deny (`allowed_images` required).
   The python runner (dev) still runs any package when `allowed_packages` is
   omitted. Image patterns use `fnmatch`, where `*` also matches `/` and `.`:
   `registry.org/onion/*` allows sub-repositories, and `registry.org*` would match
   `registry.org.evil.com/...`. Tags are mutable: a site that wants to pin code
   should allow digests (`image@sha256:...`).
3. **Error text travels up.** Site errors include the last 20 lines of the algorithm
   log (`wrap_algorithm` logs tracebacks), which end up in the bridge run's log on
   the top-level v6 server. Could leak data values from a lower site.
4. **Passthrough exposes per-site results to the top layer.** The top `central` sees
   each Flare site's update individually, not an aggregate of the Flare network.
   Reduce mode (phase 6) is the answer where that matters, but by default its
   `fedavg` still passes the keys it doesn't average up per site (e.g. metrics;
   `others="drop"` prevents that), and `per_site` passes everything up. A
   sub-central (phase 8) sees per-site results in the bridge container; what it
   passes up is its own choice.
5. **Unverified token claim.** The envelope's `image` comes from the container token
   read without verifying it. Since phase 5 the sites run that image; the sites'
   `allowed_images` is the check, not the claim.
6. **Docker access on Flare clients.** The Flare client process needs to run
   `docker`, which is root-equivalent on that host. Rootless docker or podman would
   limit this; not tried.
7. **Container limits.** No CPU/memory/time limits on algorithm containers by
   default (sites can add them through `docker.args`, except a time limit). A
   container that hangs blocks the Flare job until its timeout, and isn't killed
   when a Flare job is aborted.
8. **Run dir permissions.** `0o733` lets other local users on the Flare client
   write into the run dir, and read `input.json` (model weights, arguments) if they
   guess the random directory name.
9. **Custom reducers run on the Flare server with all sites' results.** Only ones the
   server allows (`ONION_ALLOWED_REDUCERS`); patterns there are fnmatch, so the same
   care as image patterns applies. In `SimEnv` the "server" runs inside the bridge
   node's container, so there the bridge node's env decides.

### Deployment

1. **Not run against a real vantage6 node yet.** The Flare side has run on a real
   (local, POC) deployment (`test.test_flare_prod`), with the admin startup kit; the bridge node
   side is still the entrypoint started the way a node would, not a real v6 node.
2. **vantage6 4 node config, unverified:** how a node passes `ONION_FLARE_*` to
   algorithm containers (`algorithm_env`?), how the admin kit gets into the container
   (mounted file? the kit's few files in env vars?), and how the container reaches the
   Flare server's admin port (network isolation / whitelist). The docs found so far
   describe vantage6 5 (Kubernetes).
   Also unverified: whether a digest reference the user submits (`repo@sha256:...`)
   reaches the envelope unchanged through the container token's `image` claim. Sites
   that allowlist by digest depend on it (exact string match, see Security 2);
   `ONION_IMAGE` on the bridge node is the fallback.
3. **Every algorithm image carries the nvflare venv** (~200 MB), because vantage6 runs
   the same image on every node, bridge or not. An Onion base image with both envs
   would hide this from users (they'd change `FROM` + `CMD` only).
4. **Flare sites need Onion installed** (the executor imports `onion.flare.site` and
   `onion.protocol`), a site config (`ONION_SITE_CONFIG`), docker, and access to the
   registry the images come from (`docker login` on the site; private registries
   are not handled by Onion).
5. **`pip install onion` pulls torch and kagglehub**: they're core dependencies in
   `pyproject.toml` but only the MNIST example needs them. Move to an extra.
6. **One new Flare job (and admin login) per top-level round**: ~15 s overhead per
   round on a local deployment (persistent jobs were tried and dropped, see phase 7),
   and a bridge run blocks its v6 node slot for the whole Flare job. A sub-central's
   rounds share one job per bridge call, which holds a Flare job slot for the whole
   call (incl. the sub-central's own computing between rounds).
7. **Flattening drops the org ↔ result mapping.** A `central` that looks at
   `organization` ids in results sees the bridge org's sites without one (see "Org ↔
   site mapping" under Later).
8. **Docker on the Flare simulator only so far.** In `SimEnv` all sites run on one
   host and share its docker daemon and image cache; on real sites each pulls the
   image itself (`docker.pull`).
9. **Reduce is pure Python on JSON values.** Fine for the MNIST model (~5k
   parameters); slow and memory-hungry for models with millions of parameters
   (consider numpy in the nvflare env, or a binary payload instead of JSON).
10. **Reduce usability:** user-written reducers can't run on the Flare server unless
   its admin installs them; with `others="per_site"` non-averaged keys change shape
   (`metrics` becomes `{site: metrics}`), which the top `central` has to cope with;
   one failing site fails the whole reduce.
11. **Protocol version 2** (phase 6) is incompatible with 1: all layers need the same
   Onion version.
12. The nvflare version is pinned in two places (`pyproject.toml` group and
   `deploy/nvflare-env/pyproject.toml`); transitive deps of the image's venv aren't
   locked.
13. **Sub-central details.** The stand-in client covers what a typical `central` uses
   (`task.create`, `wait_for_results`); anything else (organization lists, runs,
   ...) fails. Organization ids are ignored, so a sub-central can't pick sites. In a
   served job, envelopes (model weights) travel as admin app commands: fine for small
   models, untested for large ones. If the bridge container is killed, its served job
   holds a job slot until the idle timeout (600 s by default).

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
                    BRIDGE v6 node: onion entrypoint sees ONION_FLARE_STARTUP_KIT
                       └─ runs the generic Flare job with the image's nvflare venv
                          (envelope {image, package, method, kwargs, mode}):
                                 server: OnionController (broadcast, collect, passthrough/reduce)
                                 client: OnionExecutor (runs v6 method → FLModel)
```

Three generic pieces, all written once and with no per-application code:

1. **`OnionExecutor` (Flare client script).** Does `flare.receive()`, reads the
   envelope from `FLModel.meta`, runs the v6 function, and sends the result back.
   - **Subprocess** (sim/dev): runs vantage6's `wrap_algorithm()` with the site's
     interpreter, with the same files and env vars a v6 node sets.
   - **Docker** (prod, phase 5): run the user's v6 image as a v6 node would (the
     `INPUT_FILE` / `OUTPUT_FILE` / `TOKEN_FILE` env vars and the image's normal
     entrypoint). The image runs unmodified, which is what makes it plug-in.
   - **Data shim:** v6 `@data` decorators read database info from env vars set by
     the node. A per-site config maps database labels to local paths/URIs and sets
     those env vars.

2. **`OnionController` (Flare server workflow).** A custom `ModelController`
   that replaces `FedAvgRecipe`. Broadcasts the envelope, collects results, and
   either returns them all (passthrough) or applies the declared reducer. Writes
   its output as JSON; it doesn't assume the payload is model weights.

3. **Onion v6 entrypoint, in the user's image.** Replaces `wrap_algorithm()`; the
   Dockerfile changes are `pip install onion`, the nvflare venv and a different `CMD`.
   - On a normal node: behaves exactly like v6.
   - On a bridge node (`ONION_FLARE_*`, injected through the node's algorithm env
     config): runs the envelope as a Flare job and returns
     `{"__onion__": {"results": [...]}}`.
   - In the central container: patches `AlgorithmClient.Result.from_task` to
     flatten those results, so the user's result loop sees more entries.

**Why there's no separate bridge service:** Flare already submits, queues and
reports jobs. The bridge node needs nvflare (a second venv in the image, because of
the dependency clash with vantage6 4) and Flare credentials (see "Concerns to review").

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

**Phase 4:** bridge-node detection in the entrypoint, which runs the Flare job itself
(SimEnv for dev, `ProdEnv` + admin startup kit for prod), result flattening in the
central. Test: `MockAlgorithmClient` on top, SimEnv below.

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
envelope. Built-in reducers (FedAvg, sum, per-site) plus `"module:function"` refs
that the lower network's server allows.

**Phase 7: performance (tried and dropped, see its status).** A persistent Flare job per top-level session: the
controller waits for the next envelope instead of exiting. Keyed on the vantage6
job id. Sent to the running job as Flare app commands.

**Phase 8: user logic on the bridge node ("sub-central").** Decided 2026-12-03, done
2026-12-04 (see its status; all rounds of a bridge call share one Flare job).

Goal: users can run their own reduce logic, up to their own `central`, one layer down,
without a Flare admin installing anything.

- The bridge node runs the user's whole image, so every function of the package
  (including `central`) is importable there; nothing has to be "passed along" by the
  top-level central. The bridge only needs to know *which* function to run instead of
  forwarding `local`: recorded by the decorator on `local`, e.g.
  `@onion.reducible(sub_central=central)` (name to be decided). Functions are passed
  as objects and recorded as `module:qualname`.
- On the bridge node, Onion calls that function with an Onion stand-in for
  `AlgorithmClient`: `task.create(input_={"method": ...}, organizations=...)` = one
  Flare round on all Flare sites (org ids ignored), `wait_for_results` /
  `result.from_task` = one result per Flare site. Other client calls fail with a clear
  error. Its return value is the bridge's result for the top layer. This generalises
  `MockClient(bridges=...)`.
- The sub-central is called with the kwargs the top layer sent to `local`, and must
  return something `local`-shaped (the MNIST example's `central` already fits both).
  The decorator may take config overrides for the bridge level (e.g. `num_rounds`).
- Built-in reducers stay on the Flare server (phase 6): that is the mode a Flare
  network can require, since its server never runs user code. With a sub-central the
  user's code sees per-site results in the bridge container (no weaker than
  passthrough, which already sends them to the top layer).
- Possible small extension of phase 6 instead/as well: a user reducer function
  (`reduce=my_avg`) and `next_kwargs(reduced, kwargs) -> kwargs | None` (early stop),
  run on the bridge node in the same way.

**Later:**
- Org ↔ site mapping (which Flare sites take part; site names in the envelope).
- Reverse direction (Flare on top, v6 below). Flare client scripts are
  `receive`/`send` loops, not functions, so running user Flare code on v6 nodes
  needs a Flare client-API shim inside a v6 container. Expect a declared train
  function in that direction.

## What the user ends up changing
- **Passthrough:** the Dockerfile (install Onion and its nvflare venv, `CMD`). Nothing else.
- **Reduce:** that, plus one decorator on `local`.
- **Own logic one layer down:** that, plus `@onion.sub_central(central)` on `local`.
- **Admins:** Flare settings (`ONION_FLARE_*`) and a Flare startup kit on the bridge
  v6 node, and a data/image config on each Flare site.
