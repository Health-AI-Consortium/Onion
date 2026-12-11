# Onion: development history

The plans, reviews and status notes of Onion's development so far, merged into one
file (2026-12-10) once their work was done. Each part is an earlier file, unchanged
except that its headings are one level lower. References to those files point to the
parts below; `PLAN.md` is part 2 in parts 1–4 (it was the root plan then) and part 6
from part 5 on. Code they mention may have changed since. Open items are in the root
`TODO.md`.

| Part | Was | Content |
| --- | --- | --- |
| 1 | `# Onion: design document.md` | Initial design notes (before 2026-12-01) |
| 2 | `archive/PLAN.md` | First plan, phases 0–8 (from 2026-12-01) |
| 3 | `archive/concern_review.md` | Security and deploy concerns: review |
| 4 | `archive/concern_review_response.md` | Responses to the concern review (P1–P9) |
| 5 | `next_phase_planning.md` | Priorities for the next phases |
| 6 | `PLAN.md` | Plan for the next phases, P1–P7 (2026-12-07) |
| 7 | `plan_v6_bridge.md` | v6 → v6 bridge (2026-12-08) |
| 8 | `review_followups.md` | Conciseness review follow-ups (2026-12-07 – 2026-12-10) |
| 9 | `plan_bridge_interface.md` | One Bridge base class (2026-12-09) |

---

# Part 1: Initial design notes (before 2026-12-01)

*Was `# Onion: design document.md`.*

## Onion: design document

### Where we stand:
- Some very rudimentary proof-of-concept; can launch a (simulated) flare job on a (simulated) vantage6 node
- a lot is hardcoded, and/or very specific to the one experiment I'm currently running

### Goals
have the interface with a user's code be as minimal as possible:
    - this interface is going to be different depending on the top-level framework
    - create more of a 'package' instead of a singular PoC experiment
    - need to detect somehow what the underlying framework is

### Major TODOs
#### Vantage6 (as top package)
- extend the AlgorithmClient class, reimplement the task.create() function
- this way, we can use the "input_" argument to read what the user's code would be, and we can put the adapter in between to route it to a different framework

#### Flare
- launch_job: now uses fedAvgRecipe, ideally this is a more barebones recipe
- If we launch a central on the servernode (from a V6 node), then the flare application shouldn't have to run an averaging either? 
- train script needs to be a file, whereas vantage6 uses 


#### General
- mapping of clients
- detecting the underlying framework
- figure out where the averaging is supposed to happen: upper level or lower level


---

# Part 2: First plan, phases 0–8 (from 2026-12-01)

*Was `archive/PLAN.md`.*

## Onion: plan for plug-in v6 → Flare interoperability

Scope for now: **vantage6 (v4.x) as the top layer, NVIDIA FLARE as the bottom layer.**
The reverse direction comes later.

### Progress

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

#### Status after phases 0-1 (2026-12-01)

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

#### Status after phase 2 (2026-12-01)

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

#### Status after phase 3 (2026-12-01)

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

#### Status after phase 4 (2026-12-03)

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

#### Status after phase 5 (2026-12-03)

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

#### Status after phase 6 (2026-12-03)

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

#### Phase 7: tried and dropped (2026-12-04)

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

#### Status after phase 8 (2026-12-04)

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

### Concerns to review

To go over once the full setup runs in simulation. Not decided or fixed yet.

#### Security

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

#### Deployment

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

### Core idea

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

### Architecture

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

### Phases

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

### What the user ends up changing
- **Passthrough:** the Dockerfile (install Onion and its nvflare venv, `CMD`). Nothing else.
- **Reduce:** that, plus one decorator on `local`.
- **Own logic one layer down:** that, plus `@onion.sub_central(central)` on `local`.
- **Admins:** Flare settings (`ONION_FLARE_*`) and a Flare startup kit on the bridge
  v6 node, and a data/image config on each Flare site.


---

# Part 3: Security and deploy concerns: review

*Was `archive/concern_review.md`.*

## Onion security and deploy concerns: review

### Security
1. Flare has an allowlist mechanism. Is there a way we could use that? of course, node admins have to add to their allowlist, and code being allowed in (part of) the vantage6 network doesn't automatically mean it should be allowed in flare nodes. But it would be useful if we can ensure that both see the same 'package' as something to add on their allowlist.
2. This is an issue at a node admin site. using SHA digests (which mitigates this problem I believe) is best practice, but tag-based allowlisting is also allowed by vantage6, doesn't seem like an added risk by onion to me.
3. This would only be possible if the error log has something like `print(data)`, right? That is something a good node dev should never allow in the first place.
4. In a later phase I think we should drop passthrough mode in favor of always relying on a user-defined function (which could then be passthrough, but then it is baked into the image, and therefore must be allowed by nodes, which then inherently accept this outcome)
5. so does the `allowed_images` check happen before we read the image name from the token? if so, that's expected behavior, because then the node config blocks non-allowed images. If not, we might have to figure out how to pull in the allowlist
6. in earlier phases, we had a dockerless mode. is that still an option? at the tradeoff of not being 'exactly' like how a vantage6 node would run the algorithm, it could be an alternative if installing docker is a problem for a specific node
7. this is a vantage6 limitation as far as im aware. for v6 docker images running on flare nodes it might be a problem however, since those don't have a v6 installation.
8. is there a quick, small addition we can make to mitigate this? otherwise its a rather minor issue in my opinion; a node should run on a dedicated machine with no other local user accessing it anyway. or setting up the node on a shared machine is the node admin's responsibility - though we could make his life easier by keeping the directory in the same place as the node itself
9. similarly to 1, is there a way to use flare's allowlist system for this? alternatively, if the code that's running was allowlisted before, I don't think this would be a problem

### Deployment
1. indeed, planned for later
2. need to be verified when we do a real v6 node run
3. we should indeed probably create an onion base image at some point. only need to make sure it doesn't blow up once we start adding more federated learning platforms, but these are considerations for the next stage of development
4. this is fine
5. do this already, probably call the extra 'examples' or something
6. acceptable limitation, grounded in flare's own limitations
7. I believe we should drop the flattening/passthrough modes and expect the user to always bring his own central logic, now that we support that through the decorator. this is probably the next step of development
8. see point 1
9. also solved when we drop the flatten/passthrough/reduce, because then it is on the user to solve this if they deem it an issue
10. is this specifically with our reducer definition? that seems like a duplicate functionality with simply letting a user bring in their own central function. would also be resolved by dropping the flatten/reduce options
11. fine, nobody is using this yet anyway
12. remove the deploy pyproject and set up everything in the main pyproject. I believe the deploy pyproject was made early on during some testing, I think we can group everything properly in the top-level pyproject.
13. why would those fail? doesn't it use the inherited functions from its inheritance? with regards to picking sites, this should definitely be on the agenda for the next step of development


---

# Part 4: Responses to the concern review (P1–P9)

*Was `archive/concern_review_response.md`.*

## Onion concerns: responses to the review

Each point from `concern_review.md` (numbered as in PLAN.md's "Concerns to review") is
handled one of three ways:

- **Direct action**: a small change to make now.
- **Response**: an answer to a question in the review.
- **Plan**: to-do work for a later phase, collected at the end ("Next phases").

Some points get both a response and a plan item.

### Security

#### S1. Flare admin kit in the bridge container / Flare's allowlist: Response + Plan

Flare's own allowlist is its **federated authorization**. Each site has a
`local/authorization.json` that maps roles to rights, such as `submit_job`,
`manage_job` and `byoc` (bring your own code). A site can also add **custom security
handlers**: components that listen for `AUTHORIZE_COMMAND_CHECK` and can refuse a
job based on its metadata. In 2.9.1 this lives in
`nvflare/private/fed/utils/app_authz.py` and `.../server/site_security.py`.

These rules decide *who* may submit and *whether* a job may bring its own code. They
don't decide *which* code or image runs. Flare has no notion of "image X is allowed".
Its fit for Onion is the mitigation the concern already names: a non-admin (`lead`)
kit for the bridge, and sites that refuse BYOC. That removes the admin kit risk but
needs the executor installed on the sites instead of shipped in `custom/` (Plan P5).

You can still have both sides see the same "package". The envelope's image is exactly
the string the vantage6 bridge node checked before it started the container. So if
Onion's site allowlist used **the same format as a vantage6 node's
`policies.allowed_algorithms`** (regular expressions), a Flare site admin could copy
the relevant entries from a v6 node's config and both would allow exactly the same
images. Today Onion uses `fnmatch`, which has the pitfalls listed in S2. Plan P6.

#### S2. Tags vs digests: Response

Agreed: tag-based allowlisting is a node admin's choice, and vantage6 allows it too.
Onion adds no new risk there. The only Onion-specific issue in S2 is the `fnmatch`
pitfall (`*` matching `/` and `.`), which goes away with the v6-compatible pattern
format (P6). I'll trim this concern to that.

#### S3. Error text travels up: Response + small Plan item

It's not only `print(data)`. Exception messages often contain data values, and
`wrap_algorithm` logs the whole traceback. Some examples:
- pandas `KeyError: 'John Doe'`
- `ValueError: could not convert string to float: '1985-03-02'`
- a failing `assert x > 0, x`

A careful developer can avoid these, but they come from libraries, not from code the
developer wrote.

It isn't new with Onion either: a vantage6 4 node already sends an algorithm's log to
the v6 server along with its run. What Onion changes is *whose* log goes up: a Flare
site's log ends up on a vantage6 server that the site's admin never agreed to. A
cheap fix is a per-site `error_log_lines` setting (default 20; 0 sends only "failed,
exit code N"). Plan P9, low priority.

#### S4. Passthrough exposes per-site results: Plan

Agreed: drop passthrough and reduce, and always use a user-defined sub-central (P1).
A user who wants passthrough writes a sub-central that returns the per-site results.
That code is then in the image the nodes allowed, so they've accepted that outcome.

#### S5. Unverified token claim / when is `allowed_images` checked: Response

The order is:
1. The **v6 bridge node** checks its own allowed algorithms before it starts the
   bridge container at all.
2. The **bridge container** reads the image from the token (`image_from_token`, or
   `ONION_IMAGE`) and puts it in the envelope.
3. **Each Flare site** checks `allowed_images` against the envelope's image before
   `docker run` (`onion/flare/executor.py:146`). An image that isn't allowed never
   starts.

So the check comes *after* the image is read, at the site, which is the behaviour you
describe as expected: the site's config blocks images it doesn't allow. One nuance
makes this the right place: the code that builds the envelope is the *user's image
itself* (Onion runs inside it). A malicious image could put any image name in the
envelope, whatever its token says. The site's check doesn't depend on that, so no
v6 allowlist needs to be pulled in. P6 only makes both lists share a format.

#### S6. Docker access on Flare clients / dockerless mode: Response + Plan

Yes, the dockerless mode still exists. The `python` runner is a per-site
`"runner": "python"` setting, and it is still **the default**. It runs
`wrap_algorithm()` in the site's own interpreter. The costs:
- The algorithm package and its dependencies must be installed on the site, so the
  site isn't running "the image" anymore.
- There's no isolation (filesystem or network).
- `allowed_packages` is optional and means "any package" when it's left out.

It's usable as a fallback but needs hardening before production use (P7):
- Make `docker` the default runner.
- Make `allowed_packages` required for the python runner (default-deny, like
  `allowed_images`).

A middle option worth checking, also P7: an **Apptainer/Podman runner**. Both run the
same image without a root daemon, and Apptainer is often available on HPC systems
where docker isn't.

#### S7. Container limits: Response + Plan

Agreed that vantage6 4 sets no limits by default either. On Flare sites, though,
Onion's docker runner is in charge, so it's cheap to do better (P8):
- A per-site `docker.timeout` (kill the container after N seconds).
- Named containers (`--name onion-<job>-<site>`), killed when the Flare job is
  aborted or times out, so a hanging container doesn't outlive its job.
- Documented `--memory`/`--cpus` examples in `docker.args`.

v6 images have no v6 installation inside Flare, but that isn't a problem here: the
limits come from the docker command line, not from inside the image.

#### S8. Run dir permissions: Response + Direct action

This turns out to be already mitigated; the concern overstates it. The `0o733` run dir
is created *inside* a `tempfile.TemporaryDirectory`, which is `0o700` and owned by
the Flare client user (checked). Other local users can't enter that parent, so they
can't read or write the run dir whatever its own mode. The docker daemon (root) does
the bind mount, so the container only needs the run dir's own permissions.

**Action:** correct S8's text in PLAN.md, and add a comment at
`onion/flare/executor.py:153` saying that the private parent directory is what keeps
other users out. Optionally, for your "next to the node" idea: put run dirs under the
Flare client's workspace instead of the system temp dir (`workdir=` already exists,
just not wired to a site setting). Not needed for safety.

#### S9. Custom reducers on the Flare server: Response

Flare's allowlist doesn't cover this. Reducers are functions that Onion's controller
imports inside the server process, and Flare's BYOC check only looks at the job's
`custom/` folder. `ONION_ALLOWED_REDUCERS` is the only gate. Agreed that a reducer an
admin explicitly allowed is fine. The point goes away entirely when reduce mode is
dropped (P1), so no separate work is needed.

### Deployment

#### D1. Not run against a real vantage6 node: Plan
Planned for later (P2).

#### D2. vantage6 4 node config, unverified: Plan
Verify during the real v6 node run (P2). The checklist is in P2.

#### D3. Every image carries the nvflare venv: Plan
An Onion base image (P4). To keep it from growing with every new platform, build
**one base image variant per lower platform** (e.g. `onion-base:4.15-nvflare2.9`)
rather than one image with every platform's venv. A user picks the variant that
matches the network below their bridge nodes.

#### D4. Flare sites need Onion installed: no action
Fine as is.

#### D5. torch and kagglehub are core dependencies: Direct action
- Move `torch` and `kagglehub` from `[project] dependencies` to
  `[project.optional-dependencies] examples`.
- The `[tool.uv.sources]` torch CPU index entry stays.
- Then update the callers:
  - **Dockerfile:** `uv export --frozen --extra examples ...`. The example image
    needs them.
  - **CI:** `uv sync --frozen --group vantage6 --group dev --extra examples`, which
    then also covers the `--with kagglehub` line.
  - Regenerate `uv.lock`.
  - **README:** add a line saying the MNIST examples need `onion[examples]`.

#### D6. One Flare job per top-level round: no action
Acceptable limitation, grounded in Flare's own job model.

#### D7. Flattening drops the org ↔ result mapping: Plan
Resolved by dropping flatten/passthrough/reduce (P1). That's the next development step.

#### D8. Docker on the Flare simulator only: Plan
As with D1: the multi-host docker test is part of the real deployment run (P2).
`test.test_flare_prod --docker` on POC would be a cheap step before that (P2).

#### D9. Reduce is pure Python on JSON: no action
Resolved by P1. It becomes the user's concern: their sub-central uses whatever its
image has (numpy, torch).

#### D10. Reduce usability: Response
Yes, this is specifically about `@onion.reducible`'s reducers: the built-in
`fedavg`/`total`/`per_site`, plus `"module:function"` refs the server allowed. It does
duplicate the sub-central, with **one property that would be lost** when it's dropped:
- **Reduce:** runs on the Flare server, so per-site results never leave the Flare
  network.
- **Sub-central:** sees the per-site results in the bridge container, on the v6
  bridge node.

The bridge node belongs to the network below too: it holds a Flare kit. So it's
probably acceptable, but a Flare network that requires "no per-site result leaves
our server" would lose its only option. Worth a conscious yes when doing P1. If it's
ever needed again, it could come back as a sub-central helper that asks the Flare
server to reduce, without a separate decorator mode.

#### D11. Protocol version 2 is incompatible with 1: no action
Fine, since nobody uses it yet. P1 will bump it again (to 3) anyway.

#### D12. nvflare pinned twice, venv not locked: Direct action
Remove `deploy/nvflare-env/` (including its stale `build/` and `egg-info/`) and build
the nvflare venv from the main `pyproject.toml`/`uv.lock`. The main pyproject already
has the `nvflare` dependency group, declared as conflicting with `vantage6`, so
nothing new is needed there:
- Pin `nvflare==2.9.1` in the `nvflare` group (now `>=2.9.1`).
- Replace `install.sh` with a step that exports the group from the lock file and
  installs it:
  ```sh
  uv export --frozen --only-group nvflare --no-emit-project --no-hashes -o /tmp/nvf.txt
  uv venv /opt/onion-nvf && uv pip install --python /opt/onion-nvf/bin/python -r /tmp/nvf.txt
  uv pip install --python /opt/onion-nvf/bin/python --no-deps /app
  ```
  Either inline it in the Dockerfile or keep it as a small script, e.g.
  `scripts/install-nvflare-env.sh`. This also fixes "transitive deps aren't locked":
  the nvflare venv is then exactly the locked `nvflare` group.
  - Trade-off: this needs uv. The current script's pip-only fallback goes, unless we
    commit the exported requirements file.
- Update the references: Dockerfile line 32, README (lines 63, 107, 215),
  `onion/bridge/flare.py` (lines 19, 38), PLAN.md.
- While in the Dockerfile: its last comment still mentions `ONION_BRIDGE_URL` (the
  phase 0 bridge agent). Fix it.

#### D13. Sub-central details: Response + Plan

`BridgeClient` doesn't inherit from `AlgorithmClient`. It's a standalone stand-in that
gets passed in through `mock_client=`, so there are no inherited functions to fall
back on. That's deliberate. Inheriting would *work* for the other calls: the bridge
container has a real token, so `client.organization.list()` would get an answer from
the v6 server. But that answer describes the **top** layer: its collaboration, its
orgs, its runs. A sub-central would then pick organizations that aren't below it, or
read results of the wrong layer. So the unsupported calls fail loudly instead of
quietly giving the wrong layer's answer.

Site picking goes on the agenda (P3). It needs:
- `organization.list()` on the stand-in to return the Flare sites as pseudo-orgs
  (stable ids ↔ site names).
- `task.create(organizations=[...])` mapped to site names in the envelope.
- The controller sending only to those sites.

The same mapping could then also serve the top layer.

### Next phases (to-do list for PLAN.md)

- **P1. Sub-central only (next step).** Drop passthrough, flattening and reduce. A
  bridge node always runs the method's sub-central and errors clearly if there isn't
  one.
  - Remove: `install_flattening`, `Mode.PASSTHROUGH`/`REDUCE` and the controller's
    reduce path, `onion/reducible.py`, `onion/reduce.py`, `ONION_ALLOWED_REDUCERS`,
    `examples/mnist_reduce`, `echo.step`, and the related tests.
  - The envelope becomes "run this method on these sites" (protocol 3).
  - Decide first: D10's "per-site results never leave the Flare server" property.
  - Covers S4, S9, D7, D9, D10.
  - "What the user ends up changing" becomes: the Dockerfile plus
    `@onion.sub_central` on `local`.
- **P2. Real deployment run.** A real vantage6 4 bridge node over a multi-host Flare
  deployment with docker sites. Verify:
  - how `ONION_FLARE_*` reaches the container (`algorithm_env`?);
  - how the kit gets in;
  - network access to the Flare admin port;
  - the token's `image` claim location, and that a digest survives unchanged.

  Do `test.test_flare_prod --docker` on POC first. Covers D1, D2, D8.
- **P3. Site selection in the stand-in client.** `organization.list()` returns the
  sites; `organizations=` maps to sites; the controller supports a subset of sites.
  Covers D13 and the "Org ↔ site mapping" item under Later.
- **P4. Onion base image(s).** One variant per lower platform/version; users change
  only `FROM` and `CMD`. Covers D3.
- **P5. Non-admin bridge kit, no BYOC.** Install the executor on the sites as a module
  and send the envelope outside `custom/`, so sites can refuse BYOC and the bridge
  uses a `lead` kit. Covers S1.
- **P6. v6-compatible image allowlist.** Use the same regex format as a vantage6
  node's `policies.allowed_algorithms`, so admins can copy entries and the `fnmatch`
  pitfalls disappear. Covers S1, S2.
- **P7. Runner hardening.** Make `docker` the default; make `allowed_packages`
  required for the python runner; consider an Apptainer/Podman runner. Covers S6.
- **P8. Container limits.** Per-site `docker.timeout`; named containers killed on
  timeout and on Flare job abort; document resource limits. Covers S7.
- **P9 (low priority). Per-site `error_log_lines`.** Lets a site limit how much of its
  algorithm log goes up. Covers S3.


---

# Part 5: Priorities for the next phases

*Was `next_phase_planning.md`.*

## planning, next phase
Points here are based on the P1-P9 notation in archive/concern_review_response.md
I first describe any modifications I want from the way the do-do's are written, and then a priority list

### modifications
P1. : None
P2. : None
P3. : inherit `AlgorithmClient` for now, use those functions; it is okay that it only describes the top layer. we come back to this if it turns out to be a problem.
P4. : None
P5. : None
P6. : None
P7. : don't consider apptainer/podman for now. no other changes
P8. : None
P9. : None

### Priority
P1. : 1
P2. : backlog
P3. : 2
P4. : backlog
P5. : backlog
P6. : 3
P7. : 4
P8. : backlog
P9. : backlog


---

# Part 6: Plan for the next phases, P1–P7 (2026-12-07)

*Was `PLAN.md`.*

## Onion: plan for the next phases

Scope is unchanged: **vantage6 (v4.x) on top, NVIDIA FLARE below.** The earlier plan
(phases 0–8), the concern review and the responses to it are in `archive/`. This plan
picks up from there. The numbers P1–P9 refer to the to-do list in
`archive/concern_review_response.md`. Priorities and changes to that list come from
`next_phase_planning.md`.

### Progress

- [x] Plan written (2026-12-07)
- [x] Phase 0: leftover direct actions from the concern review (S8, D5, D12); one Flare job path (2026-12-07)
- [x] Phase 1: sub-central only (P1) (2026-12-07)
- [x] Phase 2: site selection in the stand-in client (P3) (2026-12-07)
- [x] Phase 3: v6-compatible allowlists (P6) (2026-12-07)
- [x] Phase 4: runner hardening (P7) (2026-12-07)
- [x] v6 → v6 bridge, for testing (2026-12-08; plan and status: `plan_v6_bridge.md`)

Backlog, in no particular order: P2, P4, P5, P8, P9 (see "Backlog").

### Decided before phase 1

**D10 (2026-12-07): per-site results may leave the Flare server.** Once reduce mode is
gone, a sub-central sees every site's result in the bridge container, on the v6 bridge
node. That is accepted, and the README says so: a Flare network that requires "no
per-site result leaves our server" can't join this way.

### Phase 0: leftover direct actions

These were marked "Direct action" in the review but haven't been done yet:

- **S8:** add a comment at `onion/flare/executor.py` (`run_dir.chmod(0o733)`). It
  should say that the `0o700` `TemporaryDirectory` parent is what keeps other local
  users out.
- **D5:** move `torch` and `kagglehub` to `[project.optional-dependencies] examples`.
  Then:
  - use `--extra examples` in the Dockerfile's `uv export` and in the CI sync;
  - regenerate `uv.lock`;
  - add a README line saying the MNIST examples need `onion[examples]`.
- **D12:** remove `deploy/nvflare-env/` and pin `nvflare==2.9.1` in the `nvflare`
  group. Build `/opt/onion-nvf` from the locked group with `uv export --only-group
  nvflare` (inline in the Dockerfile or in `scripts/install-nvflare-env.sh`). Then
  update the references:
  - Dockerfile;
  - README;
  - `onion/bridge/flare.py`;
  - the stale `ONION_BRIDGE_URL` comment in the Dockerfile.
- **One Flare job path (decided 2026-12-07).** The bridge only uses the served job
  (`FlareBridge.rounds()`: one Flare job per bridge call, one envelope per round).
  Remove the one-envelope path:
  - `FlareBridge.run`, `run_job_script`, `run_flare_job`;
  - custom job scripts (`ONION_FLARE_JOB_SCRIPT`);
  - `job.py`'s `--envelope`/`--output` mode;
  - `OnionController(envelope_file=...)`;
  - `examples/mnist/flare/` and `test.test_mnist_v6_flare`.

  Until phase 1 removes them, passthrough and reduce run as a served job with one
  round.

Check: CI tests pass; the example image builds; `test.test_docker_executor` passes.

#### Status after phase 0 (2026-12-07)

- Done as planned. The nvflare venv is built inline in the Dockerfile (no script).
  `uv.lock` was regenerated: same packages and versions.
- The bridge now always runs `onion/flare/job.py` as a served job (no `--serve` flag
  any more). Passthrough and reduce are a served job with one round. `OnionRecipe` and
  `OnionController` lost their envelope arguments.
- `test_bridge` fakes the Flare side with a fake `ONION_NVFLARE_PYTHON` that runs a
  fake serve script, so there is no test hook in the bridge. `test_flare_job` runs all
  its cases in one served simulator job.
- All tests pass:
  - CI tests and lint;
  - `test_flare_job` (8 envelopes in one simulator job, 45 s);
  - full `test_mnist_v6_central_flare`;
  - `test_docker_executor` (image rebuilt; nvflare 2.9.1 in `/opt/onion-nvf`);
  - `test_flare_prod`: a one-round bridge call takes 16.4 s on the local
    deployment, close to the earlier one-shot job (~15 s).

### Phase 1: sub-central only (P1)

Covers S4, S9, D7, D9, D10. A bridge node always runs the method's sub-central. A
method without one fails with a clear error, for example: "`pkg.local` has no
`@onion.sub_central`; a bridge node only runs sub-centrals".

**Remove:**
- `onion/reducible.py`, `onion/reduce.py`, `ONION_ALLOWED_REDUCERS`;
- `Mode` (`PASSTHROUGH`/`REDUCE`) and the envelope fields `mode`, `reducer`,
  `feedback`, `sub_rounds`;
- `wrap_results`, `is_bridge_result`, `flatten_results` and `RESULT_KEY`. Bridge results no
  longer travel up wrapped: the sub-central's return value *is* the bridge's result.
- `install_flattening` in the entrypoint (the central container then just runs
  `wrap_algorithm()`), and `forward()` / `make_envelope`'s reduce branch;
- the reduce path in `OnionController` (`_run_reduce`, `"mode"` in its output);
- `examples/mnist_reduce`, `echo.step`, `test/test_reduce.py`, and the reduce and
  flattening cases in `test_protocol`, `test_bridge`, `test_flare_job` and
  `test_mnist_v6_central_flare`;

**Change:**
- **Protocol 3:** `Envelope{method, args, kwargs, image, package, version}`, meaning
  "run this method on these sites". Phase 2 adds `sites` before anyone uses version
  3, so both changes go into the same version.
- **Served job output per round:** `{"results": [...], "sites": [...], "errors":
  {...}}`, consumed by `BridgeClient` directly (no `flatten_results`).
- **`onion.sub_central`:** drop the `REDUCE_ATTR` exclusivity check.
- **`MockClient(bridges=...)`:** a bridge org returns one result (the sub-central's
  return value) instead of a wrapped list.
- **Docs:** update the README sections on modes, the file table and "What the user ends
  up changing", plus the module docstrings that mention passthrough or reduce.

**Tests:**
- `test_bridge` (CI): entrypoint with a sub-central, the error for a method without
  one, and the stand-in client;
- `test_flare_job`: served job with echo rounds and a failing round;
- `test_mnist_v6_central_flare`: full chain in SimEnv;
- `test_flare_prod`: walk and MNIST central on a local deployment.

#### Status after phase 1 (2026-12-07)

- Done as planned. Protocol 3: `Envelope{method, args, kwargs, image, package,
  version}`. A served round's result is `{"results": [...], "sites": [...]}`, and only
  the stand-in client reads it.
- A bridge node runs only sub-centrals. Anything else, including a `central` sent to
  the bridge org, fails before a Flare job starts, with an error that says to add
  `@onion.sub_central`. The central container runs plain `wrap_algorithm()`.
- Removed: `onion/reduce.py`, `onion/reducible.py`, `Mode`, the bridge-result
  helpers, flattening (entrypoint and `MockClient`), the controller's reduce path,
  `examples/mnist_reduce`, `echo.step` and `test/test_reduce.py`. The failing-round
  tests now use `walk` with a non-numeric `value`.
- `onion` now only exports `Envelope` and `sub_central`.
- Tests pass:
  - CI tests and lint;
  - `test_flare_job` (5 envelopes in one simulator job, 29 s);
  - full `test_mnist_v6_central_flare`;
  - `test_flare_prod`: walk takes 23 s for 2 rounds in one job; a failing round is
    reported; a method without a sub-central is refused before any job; the 3-round
    MNIST central uses 3 jobs.
  - `test_mnist_v6_central_flare --docker`: the full chain with docker on the sites,
    run with a sub-central for the first time.

### Phase 2: site selection in the stand-in client (P3)

Covers D13 and the "Org ↔ site mapping" item from the earlier plan. **Change from
P3:** `BridgeClient` now *inherits* from `AlgorithmClient` and overrides only what a
sub-central needs to drive the network below. Inherited calls go to the real v6
server and describe the **top** layer. We accept that for now and revisit it if it
causes problems.

- **Construction:** `AlgorithmClient(token, host, port, path)` decodes the token without
  verifying it and doesn't contact the server on init (to check). The bridge
  container has `TOKEN_FILE`, `HOST`, `PORT` and `API_PATH`, as `@algorithm_client`
  uses them. Tests use an unsigned dummy JWT.
- **Overridden:**
  - `task.create(input_, organizations, ...)`: one round, on the sites that
    `organizations` maps to;
  - `task.get`, `wait_for_results` and `result.from_task`: as now;
  - `organization.list()` / `organization.get(id)`: the Flare sites as pseudo-orgs
    `{"id", "name"}`.

  Everything else is inherited. The `_Unsupported` class goes.
- **Site list:**
  - the served job reports its sites: a new `onion.sites` app command, or the
    sites included in the job's first reply;
  - the simulator inbox gets the same thing as a file.
- **Pseudo-org ids:** stable over a bridge call: 1..n in sorted site-name order.
  These can collide with real top-layer org ids from inherited calls. That is a
  known limitation, to note in the docs.
- **Envelope:** `sites: list[str] | None` (None means all sites).
  - `task.create` maps ids to names and errors on an unknown id.
  - `OnionController` sends to `envelope.sites` (it already passes
    `targets=` to `send_model`) and errors if a named site isn't connected.
- **Tests:**
  - CI: `organization.list()`, a subset round, an unknown id, and an inherited call
    reaching the (mocked) top-layer client;
  - SimEnv: a sub-central that uses only one of two sites.

#### Status after phase 2 (2026-12-07)

- `BridgeClient` is an `AlgorithmClient` (`onion/v6/sub_central.py`). It overrides
  `task.create`/`get`, `result.from_task`, `wait_for_results` and
  `organization.list`/`get`; everything else is inherited.
  - It is built from the container's `TOKEN_FILE`, `HOST`, `PORT` and `API_PATH`.
  - Without a server (no `HOST`), inherited calls raise a `RuntimeError` saying so.
    Without a token, it uses an unsigned placeholder token. Construction doesn't
    contact the server (checked).
  - Organization ids are 1..n in site-name order. `task.create` needs a non-empty
    `organizations` list of those ids, and an unknown id is an error that lists the
    sites. `task.get`/`result.from_task` for other ids go to the server.
- **Lower network:** `FlareBridge.rounds()` now yields the served job, which has
  `run(envelope)` and `sites()`.
  - The controller records `sample_clients()` once, when the job starts.
  - It reports the sites through a new `onion.sites` app command (deployments) or an
    inbox `sites.json` (simulator).
  - The job script protocol has a `{"sites": true}` request.
- **Envelope:** `sites: list[str] | None`, still protocol 3. The controller refuses
  names that aren't sites of the job.
- **Examples:** the top layer's org ids mean nothing below.
  - The MNIST `central` now uses `client.organization.list()` when
    `participating_orgs` isn't given, and `mnist_sub_central` overrides it to `None`.
  - `echo.walk_central` takes `org_ids` (default: all).
- **Test helper:** `onion.v6.mock.InProcessNetwork` is a pretend lower network for
  in-process tests.
- **Tests pass:**
  - CI tests and lint. They cover `organization.list()`, a subset, an unknown or
    missing id, and inherited calls reaching a stubbed server or failing without one.
  - `test_flare_job`: the job's sites, a one-site round, an unknown site.
  - Full `test_mnist_v6_central_flare`, including `walk` on one of two simulator
    sites.
  - `test_flare_prod`, including `walk` on site-2 only.

### Phase 3: v6-compatible allowlists (P6)

Covers S1 and S2. Replace `fnmatch` in `SiteConfig.check_allowed_image` with the
matching rules of a vantage6 node's `policies.allowed_algorithms`, so that a Flare
site admin can copy entries from a v6 node config.

- First read the vantage6-node 4.15.3 source (`DockerManager.is_docker_image_allowed`
  and its helpers; the node package isn't in our venv) and copy its rules exactly:
  - which entries count as a regex and which as an exact string;
  - `match` or `fullmatch`;
  - how tags and digests are handled.

  Then pin these rules in a test that uses examples from the v6 docs.
- `allowed_images` keeps its name. Its entries are now in v6 format. There is no
  `fnmatch` fallback: nobody uses Onion yet, so the change is announced in the
  README and the module docs.
- Put the matcher in one function, which phase 4 reuses for `allowed_packages`.

Check: `test_executor` and `test_docker_executor` use the new patterns.

#### Status after phase 3 (2026-12-07)

- `onion/allowlist.py` follows the rules of vantage6-node 4.15.3's
  `DockerManager.is_docker_image_allowed`, read from the vantage6-node 4.15.3 wheel:
  - An entry with any of `* \ ? $ ^ [ ] ( ) { } | +` is a regex, applied with
    `re.match` (anchored at the start only, as in vantage6).
  - Any other entry is an image name. It allows that exact image, or if it has no
    tag, any tag or digest of it. Image names are parsed with docker-py 7.1.0, as
    vantage6 does (declared in the `nvflare` group; vantage6 itself can't be imported
    there, and `DockerManager` needs a whole node). A CI test checks it against
    vantage6's `get_image_name_wo_tag`.
- **Differences from a vantage6 node, all fail-closed:**
  - No registry digest comparison. A vantage6 node allows `img@sha256:X` for an entry
    `img:1.0` if their registry digests are equal; Onion doesn't.
  - An empty list allows nothing.
  - Invalid regexes are a config error. That includes the old fnmatch-style `"*"`;
    `".*"` allows anything.
- `SiteConfig` validates `allowed_images` on load and uses `image_allowed`;
  `fnmatch` is gone. `name_allowed` (same format, exact names) is ready for phase 4's
  `allowed_packages`.
- Tests pass:
  - new `test_allowlist` (in CI);
  - CI tests and lint;
  - `test_docker_executor` and `test_mnist_v6_central_flare --docker`, with configs
    now in v6 format (`onion-mnist`, `^onion-echo:dev$`).

### Phase 4: runner hardening (P7)

Covers S6. **Change from P7:** no Apptainer/Podman runner for now.

- **Docker becomes the default runner.** A site with no config file can't run
  anything. Today `load_site_config` returns a python runner with any package
  allowed.
- **`allowed_packages` becomes required for the python runner** (default-deny, as
  with `allowed_images`). It uses the phase 3 pattern format; `[".*"]` allows any
  package, but only if the site writes that explicitly.
- **Simulator and tests:** the sim job and the test configs set `"runner":
  "python"` and an explicit `allowed_packages`.
- **Errors:** a missing or incomplete config gives a clear error in the round's
  `errors` that names the site and says what to add.

Check: every test that runs sites (sim, POC, docker) passes with explicit configs.
One test shows that a site without a config refuses to run anything.

#### Status after phase 4 (2026-12-07)

- **Docker is the default runner.**
- **A site opts in explicitly.** Without `ONION_SITE_CONFIG`, `load_site_config`
  raises an error that says what to set.
  - The executor already turned a config error into a per-round error. It now reads
    `invalid site config for <site>: ...` on every round, so the bridge sees which
    site to fix.
- **`allowed_packages` is required for the python runner.** It uses
  `onion.allowlist.name_allowed`: exact names, or regexes matched at the start.
  `[".*"]` allows anything. Both allowlists are validated on load.
- **Configs:** the test configs now set `"runner": "python"` and
  `"allowed_packages"` (`["^examples\\."]` or the exact packages). The simulator has
  no built-in config: the bridge's `ONION_SITE_CONFIG` is what the simulated sites
  use, as before.
- **Tests pass:**
  - CI tests (new `test_opt_in`: defaults, missing allowlists, package patterns, no
    config file) and lint;
  - `test_flare_job`, which also runs a job whose sites have no config: every round
    fails, naming both sites and `ONION_SITE_CONFIG`;
  - full `test_mnist_v6_central_flare`, plus `--docker`;
  - `test_flare_prod`;
  - `test_docker_executor`.

### v6 → v6 bridge (2026-12-08)

For testing, a bridge node can run its sub-central's rounds on a lower **vantage6**
network instead of Flare. Phases, decisions and status notes are in
`plan_v6_bridge.md`. In short:
- the entrypoint picks the bridge from the node's settings
  (`onion.bridge.bridge_from_env`; `ONION_FLARE_*` or `ONION_V6_*`, not both);
- mixed sub-networks: the choice is per node, so one top-level collaboration can have
  a v6 bridge org and a Flare bridge org side by side (`test_mnist_v6_central_mixed`;
  `--fast` in CI). A Flower sub-network later is one more bridge kind
  (`onion/bridge/flower.py`: a subclass of `onion.bridge.Bridge` with `configured`,
  plus an entry in `bridge_from_env`; see `plan_bridge_interface.md`); nothing else
  needs to change;
- `onion/bridge/v6.py` (`V6Bridge`, `V6Network`): each round is one task on the
  lower server, as a user of it;
- the image includes `vantage6-client`;
- tests:
  - `test_v6_bridge` and `test_mnist_v6_central_v6` run in CI, against a fake lower
    server (`FakeUserClient`);
  - `test_v6_prod` is the manual test on two real servers. Not run yet.

### Backlog

Each item is described in `archive/concern_review_response.md`.

- **P2:** real deployment run: a v6 4 bridge node over a multi-host Flare network
  with docker sites. Run `test.test_flare_prod --docker` on POC first.
- **P4:** Onion base images, one per lower platform version.
- **P5:** non-admin bridge kit, no BYOC, with the executor installed on the sites.
- **P8:** container limits: `docker.timeout`, named containers killed on abort,
  and documented `--memory`/`--cpus`.
- **P9:** per-site `error_log_lines`.
- **Later:** the reverse direction (Flare on top, v6 below).

### What the user ends up changing (after phase 1)

- **Algorithm developer:**
  - the Dockerfile (install Onion and its nvflare venv, and the `CMD`);
  - `@onion.sub_central(central)` on `local`.
- **v6 bridge node admin:** `ONION_FLARE_*` settings and a Flare startup kit, or
  (v6 → v6) `ONION_V6_*` settings with a user on the lower vantage6 server.
- **Flare site admin:** a site config with `runner`, an allowlist (in v6 format
  after phase 3) and data.


---

# Part 7: v6 → v6 bridge (2026-12-08)

*Was `plan_v6_bridge.md`.*

## Plan: v6 → v6 bridge (for testing)

Goal: besides v6 → Flare, let a vantage6 bridge node run its sub-central's rounds on a
**lower vantage6 network**. This makes it possible to test the Onion layering (top v6
central → bridge node → sub-central → lower nodes) on vantage6 infrastructure alone,
without Flare. The user's algorithm doesn't change: same `@onion.sub_central`, same
image, same entrypoint.

### Where we stand

The sub-central design (P1/P3) already has the right abstraction. `run_sub_central`
takes a `LowerNetwork` (`onion/v6/sub_central.py`):

- `sites() -> list[str]`: the names of the sites below, sorted;
- `run(envelope) -> {"results": [...], "sites": [...]}`: one round on `envelope.sites`
  (None: all), one result per site in site-name order.

Today only Flare implements it (`FlareBridge.rounds()` yields a `ServedJobScript`), and
in tests `InProcessNetwork`. A v6 → v6 bridge is one more `LowerNetwork`, plus a way
for the entrypoint to choose it.

#### What is outdated in `onion/bridge/v6.py`

`connect_from_env` and `run_on_v6` come from before the sub-central design, when the
bridge forwarded the top layer's task as-is. Nothing calls or tests them
(`review_followups.md`, "Dead / stale code").

1. **Not a `LowerNetwork`.** No `sites()`, and `run_on_v6` returns the raw
   `UserClient` results, not `{"results", "sites"}` in site order.
2. **Organizations are ids supplied by the caller.** Now each round names its sites
   (`envelope.sites`, from `BridgeClient.sites_of`), so names have to map to
   lower-server organization ids.
3. **Not wired in.** `entrypoint.is_bridge_node()` and `run_bridge()` assume Flare
   (`FlareBridge`).
4. **Generic env var names** (`SERVER_URL`, `USERNAME`, `PASSWORD`, ...). On a node
   they come from the node config's `algorithm_env`, next to vantage6's own
   (`HOST`, `PORT`, ...). Every other Onion setting is `ONION_*`, which also keeps
   `run_as_node` in the tests clean.
5. **Missing pieces for a real lower server:**
   - no `databases` argument (the lower `local` is `@data(1)`, so a task without a
     database fails there);
   - `collaboration` is optional, but the server needs it;
   - no check for failed runs and no timeout;
   - results aren't mapped back to organizations: `result.from_task` doesn't
     reliably say which org a result came from, so use `run.from_task`, which has
     `organization` and `status`.
6. **The algorithm image has no `vantage6-client`.** I checked: `algorithm-base:4.15`
   fails on `import vantage6.client`, and the Dockerfile installs only the project's
   dependencies, not the `vantage6` group. `UserClient` won't import on a real bridge
   node.
7. Docs that describe it as working: README (two places), `.env.example`,
   `onion/bridge/__init__.py`, and the `MockClient` docstring.

### Phase 1: choosing the bridge in the entrypoint

- `onion/bridge/__init__.py`: add `bridge_from_env(getenv)`. It returns the
  configured bridge (`FlareBridge` or `V6Bridge`, both with `configured` and
  `rounds()`), or None on a regular node. If both are configured, raise
  `ValueError`, so a misconfigured node fails loudly.
- `entrypoint.is_bridge_node()` and `run_bridge()` use it. They no longer name
  `FlareBridge`. Change the "Flare network" wording in log lines and docstrings to
  "network below".
- `FlareBridge` and its tests don't change.

Check: `test_bridge` still passes; a new case checks that both bridges configured is
an error.

#### Status after phase 1 (2026-12-08)

- Done as planned. `onion/bridge/v6.py` has a minimal `V6Bridge`: a node is a v6
  bridge node if `ONION_V6_SERVER_URL` is set. Its `rounds()` raises
  `NotImplementedError` until phase 2. The old `connect_from_env` and `run_on_v6`
  are still there; phase 2 replaces them.
- `test_bridge` has a new `test_bridge_selection` and an entrypoint case for a node
  configured as both kinds of bridge.
- Passing: CI lint, `test_bridge`, `test_protocol`, `test_mnist_flat`,
  `test_mnist_v6_central_flare --fast`.

### Phase 2: `V6Bridge` and `V6Network` (`onion/bridge/v6.py`, rewritten)

**`V6Bridge(getenv=os.environ.get)`** reads its settings, mirroring `FlareBridge`:

| Variable | Meaning |
| --- | --- |
| `ONION_V6_SERVER_URL` | lower server, e.g. `https://v6.example.org` (setting it makes the node a v6 bridge node) |
| `ONION_V6_SERVER_PORT`, `ONION_V6_API_PATH` | default `443`, `/api` |
| `ONION_V6_USERNAME`, `ONION_V6_PASSWORD` | lower-layer user |
| `ONION_V6_COLLABORATION` | lower collaboration id (required) |
| `ONION_V6_ORGANIZATIONS` | optional comma-separated subset of its orgs (default: all) |
| `ONION_V6_DATABASES` | JSON list for `task.create(databases=...)`, default `[{"label": "default"}]` |
| `ONION_V6_PRIVATE_KEY` | only if the lower collaboration is encrypted |
| `ONION_V6_TIMEOUT` | seconds per round (default: no timeout) |

`rounds()` is a context manager. It logs in once for the whole bridge call and yields
a `V6Network`.

**`V6Network(client, collaboration, organizations, databases, timeout)`** is a
`LowerNetwork`:

- `sites()`: `client.organization.list(collaboration=...)`, optionally filtered, as
  names. Keep a name → id map. Org names are unique per server, so the names are
  the site names `BridgeClient` shows as pseudo-orgs 1..n.
- `run(envelope)`:
  - fail if `envelope.image` is None (a v6 network can only run images);
  - map `envelope.sites` (None: all) to org ids;
  - `task.create(input_=envelope.to_v6_input(), organizations=ids, collaboration=...,
    image=envelope.image, databases=..., name=f"onion_{method}", ...)`;
  - wait for completion, with the timeout;
  - `run.from_task(task_id)`: if any run isn't `completed`, raise `RuntimeError` with
    its org and the tail of its log;
  - return `{"results": [...], "sites": [...]}`, ordered by site name via each run's
    `organization.id`.
- Keep `client` narrow (`organization.list`, `task.create`, `run.from_task`, a
  wait), so tests can pass a fake.

Notes:

- The image in the envelope is the top layer's image (the token's `image` claim, or
  `ONION_IMAGE`). The lower nodes run it with the same entrypoint and no `ONION_*`
  bridge settings, so it does a plain `wrap_algorithm()`. If a lower node is itself
  configured as a bridge, you get a third layer without any extra code.
- **Dockerfile:** install `vantage6-client==4.15.3` into the image's main env. Either
  add a small `bridge-v6` dependency group and export it alongside `--extra
  examples`, or use one `pip install` line. First check that it resolves together
  with the base image's `vantage6-algorithm-tools` 4.15. Unlike nvflare, it doesn't
  conflict, so no second venv.

Check: unit tests with a fake client (next phase); `docker run ... python -c "import
vantage6.client"` works in the built image.

#### Status after phase 2 (2026-12-08)

- `onion/bridge/v6.py` rewritten: `V6Bridge` (settings as in the table above) and
  `V6Network`. `connect_from_env` and `run_on_v6` are gone.
- Findings from the vantage6 4.15 client source:
  - `task.create` asserts a cryptor, so `setup_encryption(None)` is needed even
    without encryption.
  - List endpoints are paginated `{"data": [...]}`, so `V6Network` pages through them
    itself.
  - Results come back decrypted but still as JSON text, so `V6Network` parses them.
  - `UserClient.wait_for_results` has no timeout and no failure check, so
    `V6Network` polls `task/<id>/status` itself, then reads the runs (`run?task_id=`:
    status, log, organization, result).
- Unverified against a real server: that `run` items carry `result`, `log` and
  `organization.id`. The phase 3 fake should follow the same shape, and the real
  deployment test settles it.
- Dockerfile: `pip install --no-deps vantage6-client==<the base image's
  vantage6-common version>` (4.15.4 now). The base image has all its dependencies.
  Checked in a build of that layer on `algorithm-base:4.15`.
- `test_bridge` uses complete `ONION_V6_*` settings: a v6 bridge node with missing
  settings now fails with a `ValueError`. Checked `V6Network` with a throwaway fake
  client: site mapping, subsets, result order, failed run, missing image, settings
  errors. The real tests come in phase 3.

### Phase 3: tests

1. **Unit** (`test/test_v6_bridge.py`, CI):
   - settings parsing and errors, as in `test_bridge.test_bridge_settings`;
   - `V6Network` with a fake `UserClient`: site/id mapping, subset rounds,
     result order, failed run → error with the log tail, missing image → error,
     `databases` passed through.

   The fake goes in `onion/v6/mock.py` (`FakeUserClient`, built on `MockClient`). It
   must return what the **real** 4.15 `UserClient` returns, and that is what's most
   likely to go wrong. Check it against `vantage6/client/__init__.py`: are
   `organization.list` and `run.from_task` paginated `{"data": ...}` or plain lists,
   is `result` already deserialized, and what are the status strings.
2. **Full chain without servers** (`test/test_mnist_v6_central_v6.py`, CI-able,
   seconds). Mocked top v6 (`MockClient` with `bridges=`). The bridge org runs
   `run_sub_central(..., V6Network(FakeUserClient(...)))` in-process, so its rounds
   run `examples.mnist.local` on the fake lower orgs. Same assertions as
   `test_mnist_v6_central_flare`. Reuse its `run_central` helper by moving it to a
   shared place, not by copying it.
3. **Real deployment** (`test/test_v6_prod.py`, manual, like `test_flare_prod`).
   This mirrors the real situation, with **two** vantage6 servers:
   - top server: orgs A and B; B's node is the bridge node;
   - lower server: its own collaboration with orgs C and D.

   B's node config has `algorithm_env` with the `ONION_V6_*` settings, pointing at the
   lower server and its collaboration. Run `main.py` against the top server (central
   on A, `participating_orgs` [A, B]). Check that:
   - the lower tasks show up on the lower server;
   - the final result has both top orgs' metrics.

#### Status after phase 3 (2026-12-08)

- **Change to phase 2:** the vantage6 mock client's run records link to their result
  instead of including it, and results name their run. `V6Network` now reads the
  `result` list and joins it to the runs by run id. It no longer expects `result` on
  a run.
- `FakeUserClient` (`onion/v6/mock.py`): a fake lower server with the real 4.x client's
  response shapes:
  - paginated lists;
  - runs with `status`, `log` and `organization`, linking to their result;
  - results naming their run.

  It runs each task in-process per organization, with per-organization env such as
  `DATA_PATH` or `ECHO_N`, and can refuse a task or get stuck.
- `test/test_v6_bridge.py` (CI) covers:
  - settings, and `rounds()` logging in once;
  - the site ↔ organization mapping, with ids out of name order;
  - subsets and result order;
  - an unknown site, a missing image, a crashing run with its log, a refused task;
  - a timeout, which kills the task;
  - the organization filter and a wrong collaboration;
  - pagination;
  - the sub-central over a `V6Network`, including the pseudo-org ids.
- `test/test_mnist_v6_central_v6.py` (CI, ~6 s): the MNIST chain with a fake lower
  v6 server, with the same checks as the Flare chain test. Its shared helpers are now
  in `test/mnist_chain.py`, used by both chain tests.
- `test/test_v6_prod.py` (manual): two real servers, `examples.echo` `walk` on the
  top server's bridge org. It checks the bridge's result and the `onion_walk` tasks
  on the lower server. Not run yet: there are no servers here.
- Passing: all CI tests and lint, plus the full `test_mnist_v6_central_flare`
  (Flare simulator, 1.5 min) after the helper move.

### Phase 4: cleanup and docs

- README:
  - status: "v6 on top of Flare **or** vantage6 (for testing)";
  - the `onion.bridge.v6` line and the layout table;
  - a short "v6 bridge node" section with the env table;
  - the test list.
- `.env.example`: rename the variables to `ONION_V6_*`, and fix the
  `ONION_NVFLARE_ENV` vs `ONION_NVFLARE_PYTHON` note while there.
- Docstrings: `onion/bridge/__init__.py`, the entrypoint module, `MockClient`, and the
  Dockerfile's CMD comment.
- `review_followups.md`: mark the `onion/bridge/v6.py` item as resolved (revived, not
  deleted).
- `PLAN.md`: add this as a phase with a progress line and a "Status after" note, as
  for phases 0–4.

#### Status after phase 4 (2026-12-08)

- README:
  - status;
  - entrypoint bullet, with both bridge kinds;
  - sub-central bullet;
  - `onion.bridge.v6`;
  - layout table;
  - new "v6 bridge node" section with the `ONION_V6_*` table;
  - test list and the list of CI tests.

  The old `SERVER_URL`... rows are gone from the "Configure" table.
- `.env.example`: `ONION_V6_*` (commented out); the `ONION_NVFLARE_ENV` note fixed.
- Dockerfile CMD comment; `review_followups.md`: two items marked resolved; `PLAN.md`:
  progress line, a short section, and the bridge node admin's changes.
- Left: run `test.test_v6_prod` once two servers are set up. That also confirms the
  server's response shapes (see phase 2).

### Decisions (2026-12-08)

1. Env vars are named `ONION_V6_*`.
2. Credentials: username and password of a lower-layer user.
3. No mock lower network inside the bridge container. The in-process chain test
   (phase 3, test 2) and the real-server test cover it.
4. Testing: everything local is mocked (unit and chain tests). The real
   deployment test uses two separate vantage6 servers, as in a real setup.

Out of scope: deployment concerns such as network whitelisting, 2FA, image allowlists,
encryption keys and timeouts. They are ordinary node and network admin setup, and
vantage6 already supports them.


---

# Part 8: Conciseness review follow-ups (2026-12-07 – 2026-12-10)

*Was `review_followups.md`.*

## Review follow-ups (2026-12-07)

Open points from a codebase review, focused on conciseness, with some security and
functionality notes. Items 1–4 of the review are already done: `.dockerignore`,
`image_from_token`, `make_envelope`, and the duplicate sub-central check.
Each item: what, where, suggested change. Decide per item.

### Conciseness / simplification

#### ~~A. Inline envelopes and results in the bridge ↔ job-script protocol~~
~~`onion/bridge/flare.py` (`ServedJobScript.run`), `onion/flare/serve.py` (`serve`).
Today: the bridge writes an envelope file, the job script reads it, the simulator path
writes it again as an inbox file, and the result comes back through an output file
read by the bridge. Suggest putting the envelope dict in the stdin request and the
result in the reply line: `{"envelope": {...}}` → `{"ok": true, "result": {...}}`.
This drops the temp dir, the counter and the file paths in `ServedJobScript`, plus the
`"output"` handling in `serve()`. JSON lines of a few MB (model weights) are fine.~~
Resolved (2026-12-10): requests carry the envelope dict, replies the result; the temp
dir, counter and output files are gone.

#### ~~B. Untangle `job.py` ↔ `serve.py`~~
~~`serve.py` imports `bridge_result` and `default_username` from `job.py` lazily, and
`job.py` imports `serve`. Move both helpers into `serve.py`; `job.py` becomes argparse
only. The `--env prod needs --startup_kit` check exists in both `FlareBridge.__init__`
and `job.py`; keep one.~~
Resolved (2026-12-10): both helpers are in `serve.py`; only `FlareBridge.__init__`
checks for the startup kit.

#### ~~C. Simpler inbox bookkeeping in the controller~~
~~`onion/flare/controller.py`. In inbox mode, round ids stay in `_rounds` forever so the
same envelope file isn't picked up twice, which forces the special case in `_prune`.
Renaming or deleting `<id>.envelope.json` when it's picked up removes the need for
`_rounds` in inbox mode, and `_prune` then only covers app-command mode.
`_write_output` / `OUTPUT_FILE` (`onion_output.json`) is never read by anything: remove.~~
Resolved (2026-12-10): the controller deletes envelope files when it picks them up;
`_prune` drops old rounds in both modes; `_write_output`/`OUTPUT_FILE` are gone.

#### ~~D. Site list cached and sorted three times~~
~~The controller sorts it, `ServedJobScript.sites()` caches it, and `BridgeClient.sites()`
caches and sorts again. Keep only the `BridgeClient` cache.~~
Resolved (2026-12-10): only `BridgeClient.sites()` caches and sorts; `Bridge.sites()`
returns the names in any order (controller, `ServedJobScript` and `V6Network` no longer
sort or cache).

#### ~~E. `sub_central` decorator wraps for no reason~~
~~`onion/sub_central.py:50-57`: the wrapper only calls `fn`. Setting the attribute on
`fn` and returning it does the same. The `callable` / `isinstance` checks on the
decorator arguments are also more defence than needed.~~
Resolved (2026-12-10): the decorator sets the attribute on `fn` and returns it; no
argument checks.

#### F. Small items
- ~~`Envelope.from_dict`: the unknown-field check repeats what `cls(**d)` already raises
  (as a `TypeError`). Keep it only for the `ValueError` type.~~ Resolved (2026-12-10):
  removed; unknown fields now raise `TypeError`.
- ~~`FlareBridge.rounds()` checks `configured` again; its only caller already checked.~~
  Resolved (2026-12-10): `rounds()` is gone (`Bridge` base class).
- ~~`allowlist.REGEX_CHARS`: `r"\."` can never matter because `"\\"` is already listed.~~
  Resolved (2026-12-10): removed.
- ~~`entrypoint.main()`: the comment says a bridge node "only bridges", but with no
  `method` it falls back to `wrap_algorithm()`. Make the code or the comment match.~~
  Resolved (2026-12-10): a bridge node always runs the bridge; a task without a method
  fails there (`run_sub_central`: "task input has no method").
- ~~`examples/mnist/model.py`: `get_model(config)` is a pass-through that ignores
  `config`; `models.py` / `model.py` could be one module.~~ Resolved (2026-12-10):
  `base_NN` is in `model.py`, `get_model` and `models.py` are gone.
- `examples/mnist/serialization.encode_config` is only used by `experiments/`. Decide
  together with `experiments/flare_top/` below: if that goes, remove this too.

### Dead / stale code and files
- ~~`onion/bridge/v6.py` (`connect_from_env`, `run_on_v6`): only mentioned in
  docstrings, never called or tested. Delete it, or mark it as unfinished.~~
  Resolved (2026-12-08): rewritten as the v6 → v6 bridge (`V6Bridge`, `V6Network`),
  wired into the entrypoint and tested; see `plan_v6_bridge.md`.
- `experiments/flare_top/`: broken. It refers to a `client.py` that doesn't exist and
  has unused imports.
- `model.pt`, `config.json` (keys like `network_depth`, `encryption`) at the repo root:
  not referenced by anything.
- ~~`.env.example` documents `ONION_NVFLARE_ENV` as the bridge's nvflare env; the code
  reads `ONION_NVFLARE_PYTHON` (the tests use `ONION_NVFLARE_ENV`).~~ Resolved
  (2026-12-08): `.env.example` and the README now say `ONION_NVFLARE_ENV` is for the
  tests and the bridge uses `ONION_NVFLARE_PYTHON`.
- `.gitignore` mentions `deploy/nvflare-env/install.sh`, which doesn't exist.
- `pyproject.toml`: the description is "Add your description here";
  `vantage6-algorithm-store` is probably not needed; `kagglehub` (via the `examples`
  extra) ends up in the example image (`Dockerfile.example`; no longer in the base
  image).
- ~~`Dockerfile`: commented-out TensorFlow env lines.~~ Resolved (2026-12-10).

### Tests
Each test file has its own runner (`expect()` copied three times, `__main__` blocks,
argparse at import time in `test_bridge.py`, a `--fast` flag). With pytest:
`pytest.raises` replaces `expect`, markers for the nvflare/docker tests replace
`--fast`, and CI becomes a single `pytest -m "not flare"`. A new test can then no
longer silently not run because it was left out of the `__main__` block.

### Security / hardening
- **CI permissions**: `permissions: packages: write` is set for the whole workflow,
  so the lint/test job (which runs on pull requests) gets it too. Move it under
  `build-and-push`.
- **Docker runner** (`onion/flare/executor.py`, `docker_command`): add
  `--security-opt no-new-privileges`, `--cap-drop ALL` and memory/pids limits as
  defaults (overridable via `docker.args`). A vantage6 node doesn't set these either.
- **Logs leave the site**: on failure, the last 20 lines of the algorithm log go to
  the Flare server and up to the bridge (`run_envelope`). This matches vantage6, which
  ships logs to its server, but site admins should know.
- **Trust model**: anyone who can send app commands to the Onion Flare job can submit
  any envelope; the site allowlist is the only gate. Say so in the docs.

### Functional edge cases
- Duplicate database labels are only rejected by the docker runner
  (`container_databases`). Moving the check into `SiteConfig.__post_init__` covers
  the python runner too.
- `{**mounts, **site.mounts}` in `docker_command`: an entry in `site.mounts` on the
  same host path as a database silently overrides the database mount, so the
  database URI points to the wrong container path.


---

# Part 9: One Bridge base class (2026-12-09)

*Was `plan_bridge_interface.md`.*

## Plan: one `Bridge` base class that `BridgeClient` calls directly

Goal: make the call path from a sub-central to the network below easy to follow.
`BridgeClient.task.create` should visibly call *the bridge* (`FlareBridge`,
`V6Bridge`, ...), the way `AlgorithmClient.task.create` visibly sends a task to the
server. Every bridge subclasses one base class, so `BridgeClient` keeps working with
any lower network.

Behaviour doesn't change. This is a readability and extensibility refactor.

### Where we stand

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

### Constraint: one session per bridge call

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

### Design

#### `onion/bridge/base.py`: `Bridge`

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

#### `FlareBridge(Bridge)` (`onion/bridge/flare.py`)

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

#### `V6Bridge(Bridge)` (`onion/bridge/v6.py`)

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

#### `BridgeClient` and `run_sub_central` (`onion/v6/sub_central.py`)

- `BridgeClient(package, bridge: Bridge, ...)`: `self.bridge` instead of
  `self.network`.
  - `Task.create` calls `client.bridge.run(envelope)`.
  - `sites()` calls `self.bridge.sites()`.
- Optional: raise `TypeError` in `__init__` if `bridge` isn't a `Bridge`. This makes
  the contract nominal. See open questions.
- `run_sub_central(package, input_data, bridge, image=None, client=None)`.
- Delete `LowerNetwork`.
- Update the module docstring.

#### Entrypoint (`onion/v6/entrypoint.py`)

```python
with bridge_from_env() as bridge:
    result = run_sub_central(package, input_data, bridge, os.environ.get(IMAGE))
```

#### Test helper (`onion/v6/mock.py`)

`InProcessNetwork` becomes `InProcessBridge(Bridge)`. Same behaviour, and it still
records `envelopes`.

### Phases

#### Phase 1: base class, bridges adopt it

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

#### Phase 2: `BridgeClient`, `run_sub_central` and the entrypoint take a `Bridge`

- Make the changes listed under Design and delete `LowerNetwork`.
- Update `onion/sub_central.py`'s module docstring, which names `BridgeClient`'s lower
  network.

Check: `test_bridge.test_sub_central`, after renaming `client.network` to
`client.bridge` and `InProcessNetwork` to `InProcessBridge`, and `test_entrypoint`.

#### Phase 3: remaining tests and docs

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

### Open questions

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

### Status (2026-12-09): done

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
