# Onion: Other Networks In One Network

![Vantage6 Algorithm CI](https://github.com/Health-AI-Consortium/Onion/actions/workflows/github_actions.yaml/badge.svg)

Onion is an experiment in **interoperability between federated learning (FL) platforms**.

Today, an FL study lives inside a single platform: Vantage6, nvFlare, Flower, or another.
Participants on different platforms cannot join the same study, even when they all want to
collaborate on the same model. Onion's answer is a **hierarchical architecture**: two
networks running their own (different) platforms become interoperable by having their
**aggregation servers act as regular nodes in a network one layer above**. Raw data never
leaves the bottom layer; only model updates travel up and down the hierarchy.

## How it works

In Onion, a network's aggregation server can be plugged into the network one level up
as if it were an ordinary participating node:

```
             ┌─────────────────────────────────────────────────────┐
             │                  Top-level network                  │
             │                                                     │
             │  ┌───────────────┐               ┌───────────────┐  │
             │  │  Aggregator A │               │  Aggregator B │  │
             │  └───────┬───────┘               └───────┬───────┘  │
             └──────────┼───────────────────────────────┼──────────┘
                        │                               │
             ┌──────────┴──────────┐         ┌──────────┴──────────┐
             │      Network A      │         │      Network B      │
             │   (its platform)    │         │   (its platform)    │
             │                     │         │                     │
             │  ┌─────┐  ┌─────┐   │         │  ┌─────┐  ┌─────┐   │
             │  │ org │  │ org │   │         │  │ org │  │ org │   │
             │  └─────┘  └─────┘   │         │  └─────┘  └─────┘   │
             └─────────────────────┘         └─────────────────────┘
```

Training runs as a loop of tasks across the layers:

1. The top-level network runs the user's **`central`** task, which dispatches a
   **`local`** task to the participating nodes. Some of those nodes are **bridges**: the
   aggregator of a lower network.
2. A regular node just runs `local` on its own data. A bridge runs the user's
   **sub-central** instead: their own orchestration one layer down, usually the same
   `central`. Each of its rounds is a plain function call (an Onion **envelope**:
   method, arguments, image/package) that runs on every site of the bridge's own
   network, using that network's platform. The sub-central combines its sites'
   results, and its return value goes up as the bridge's result, as from one node.
3. The top-level `central` collects the results, aggregates them, and starts the next round.

The Onion-specific code in the user's algorithm is one decorator,
`@onion.sub_central(central)` on `local`, plus an image built `FROM` the Onion base image
(see `examples/mnist/Dockerfile`). See
[`TODO.md`](TODO.md) for the open items, and [`archive/HISTORY.md`](archive/HISTORY.md)
for the earlier plans, reviews and phases.

## Current status

Onion is in **early development**, currently focused on **vantage6 (v4.x) on top of
NVIDIA FLARE**. For testing the layering on vantage6 infrastructure alone, the network
below a bridge can also be **another vantage6 network** (v6 → v6):

- `examples/mnist`: the MNIST example (FedAvg on a small PyTorch CNN), laid out as a
  user's own algorithm project: package `onion_mnist` with its own `pyproject.toml`,
  `uv.lock` and `Dockerfile` (`FROM` the Onion base image). Its only Onion-specific
  code is `@onion.sub_central(central)` on `local`, so one image serves every role:
  regular nodes, bridge nodes and Flare sites. On a flat vantage6 network it is a plain
  vantage6 algorithm.
- `onion.protocol`: the envelope format passed between layers.
- `onion.v6.entrypoint`: replaces `wrap_algorithm()` in the algorithm image. On a bridge
  node it runs the method's sub-central, with each of its rounds on the lower network.
  An `@algorithm_client` method without one (e.g. the top-level `central`) runs there as
  on any node, so the bridge node can also host the top layer's central; any other
  method without a sub-central fails on a bridge node. Each node's own settings decide
  its kind of bridge, so one collaboration can have bridge orgs of different kinds
  (e.g. one to a v6 network and one to a Flare network; `test_mnist_v6_central_mixed`).
  A single node configured as both fails:
  - Flare (`ONION_FLARE_STARTUP_KIT` or `ONION_FLARE_ENV` set): rounds run in `SimEnv`,
    or on a real deployment through the admin startup kit. It uses a second venv in
    the image that has nvflare (the `nvflare` dependency group). One bridge call is
    one Flare job, however many rounds it runs.
  - vantage6 (`ONION_V6_SERVER_URL` set): each round is a task on a lower vantage6
    server, see "v6 bridge node" below.
- `onion.flare`: the generic Flare side, with nothing application-specific in it.
  `OnionExecutor` runs any v6 algorithm on a Flare site: the unmodified v6 image with
  `docker run` (sites allowlist images in the format of a vantage6 node's
  `allowed_algorithms`, so entries can be copied), or a local package in dev (the
  `python` runner, which needs an explicit package allowlist). A site runs nothing
  until it has a site config. Per-site data is
  configured like a v6 node's databases. `OnionController` sends each round's envelope
  to all sites and collects one result per site.
- Sub-central: mark `local` with `@onion.sub_central(central, overrides=...)` and the
  bridge node runs your own `central` one layer down. Its client is vantage6's
  `AlgorithmClient`, except for the network below:
  - `organization.list()` gives the sites below (Flare sites, or the lower v6
    collaboration's organizations, by name) as organizations 1..n, in site-name
    order;
  - `task.create(organizations=...)` is one round on those sites: it calls the node's
    bridge (`onion.bridge.Bridge`: `FlareBridge` or `V6Bridge`), `bridge.run(envelope)`;
  - `wait_for_results` gives one result per site.

  Its return value goes up as one org's result. `overrides` changes the kwargs one
  layer down, e.g. fewer rounds, or no top-layer organization ids. Other client calls
  go to the top layer's vantage6 server, so they describe the top layer, and their
  ids can collide with the sites' pseudo-ids.
- Where per-site results go: the sub-central sees every Flare site's result, in the
  bridge container on the vantage6 bridge node. Only its return value goes to the top
  layer. The Flare server doesn't combine results itself, so a Flare network that
  requires that no per-site result ever leaves its server can't join this way.
- `onion.bridge.v6`: the v6 → v6 bridge. `V6Bridge` logs in to the lower server as a
  user, once per bridge call; each round is one task (`V6Network`) on the organizations
  of that round's sites, with the bridge's own image, and returns their results in
  site-name order.

Not tested yet: a real vantage6 bridge node. The tests run the entrypoint as a
subprocess the way a node would, and the full chain with a mocked top-level vantage6,
the real entrypoint as a bridge node, and the Flare simulator or a local Flare
deployment (`nvflare poc`). The v6 → v6 chain runs against a fake lower server;
`test.test_v6_prod` is the manual test on two real servers.

## Roadmap

The design goal is a platform-agnostic layering rule: *each platform's aggregator server
implements the same "node in the upper network" interface.* Adding a platform then means
writing one adapter that lets that platform's aggregator participate as a node (and expose
its own sub-network underneath).

- [ ] **Vantage6** — proof of concept (this repository)
- [ ] **nvFlare** adapter
- [ ] **Flower** adapter
- [ ] Additional platforms as needed
- [ ] More than two hierarchy levels, driven by an explicit architecture definition

## Project layout

| Path | Description |
| --- | --- |
| `TODO.md` | Open items: backlog, cleanup, hardening. |
| `archive/HISTORY.md` | The earlier plans, reviews and status notes, merged. |
| `onion/protocol.py` | `Envelope`: the function call (one round) a bridge sends to the network below. |
| `onion/v6/entrypoint.py` | Entrypoint for algorithm images (replaces `wrap_algorithm()`): runs sub-centrals on bridge nodes. |
| `onion/bridge/base.py` | `Bridge`: base class of every bridge, the network below as `BridgeClient` calls it (`run`, `sites`, `close`); one session per bridge call, opened at the first round. |
| `onion/bridge/flare.py` | `FlareBridge`: runs Onion's Flare job script (`onion/flare/job.py`) in the nvflare venv, one job per bridge call, configured by `ONION_FLARE_*` env vars. |
| `onion/bridge/__init__.py` | `bridge_from_env`: which bridge (if any) this node is configured as. |
| `onion/bridge/v6.py` | `V6Bridge` (with `V6Network`, its session): v6 → v6 bridge, each round a task on a lower vantage6 server (`ONION_V6_*` settings, or `V6Bridge.from_client`). |
| `onion/v6/mock.py` | `MockClient`: vantage6's `MockAlgorithmClient` with the `UserClient` `task.create` signature, and optional bridge orgs; `InProcessBridge`, a pretend bridge; `FakeUserClient`, a pretend lower vantage6 server. |
| `onion/flare/executor.py` | `OnionExecutor`: generic Flare client script; runs the envelope's v6 function per site the way a v6 node does: `docker run` of the unmodified image, or `wrap_algorithm()` in a subprocess (dev). |
| `onion/flare/site.py` | Per-site config (`ONION_SITE_CONFIG`, required: without one a site runs nothing): runner (docker, the default, or python for dev), the runner's allowlist (`allowed_images` or `allowed_packages`, both required), databases, mounts, extra env. |
| `onion/allowlist.py` | Allowlists in the format of a vantage6 node's `allowed_algorithms` (regexes or image names), so site admins can copy entries from a v6 node config. |
| `onion/flare/controller.py` | `OnionController`: Flare server workflow that runs envelopes as they arrive (app commands or an inbox dir): sends each to all sites and collects one result per site. |
| `onion/flare/recipe.py` | `OnionRecipe`: the Flare job (controller + executor). |
| `onion/flare/job.py` | The bridge's job script: one Flare job per bridge call, in the simulator or on a deployment (`--env prod`); envelopes on stdin, one round each. |
| `onion/flare/serve.py` | Runs that served Flare job and relays the bridge's envelopes to it (simulator or deployment). |
| `examples/mnist/` | The MNIST example as a standalone algorithm project (package `onion_mnist`: `central`, `local` with its sub-central, model, training, data loading), with its own `pyproject.toml`, `uv.lock` and `Dockerfile`; the template for your own. |
| `examples/echo/` | Tiny v6 algorithm (`echo`, `@data`-based `describe`, `walk` with a sub-central) for testing the plumbing (image: `test/Dockerfile.echo`). |
| `onion/sub_central.py` | `@onion.sub_central`. |
| `onion/v6/sub_central.py` | Runs a sub-central on a bridge node with `BridgeClient`, an `AlgorithmClient` whose organizations are the sites below (`task.create` = one round on them). |
| `experiments/flare_top/` | Earlier Flare-on-top experiment; unmaintained. |
| `main.py` | Runs the example's `central` on a real vantage6 server (reads `credentials.py`). |
| `Dockerfile` | Onion base image (based on `algorithm-base:4.15`): Onion, its entrypoint, the vantage6 client, the nvflare venv and uv. No algorithm. |
| `test/` | Tests (see below), plus MNIST download and partitioning utilities in `test/test_data/`. |
| `.github/workflows/github_actions.yaml` | CI: lint, tests, and Docker image build/push, one tag prefix per image (`base/v*`, `mnist/v*`, `dev`). |

## Getting started

> This is a work in progress. The documented flow below is the **mock and simulation
> tests**. Deploying to real multi-server networks isn't supported yet.

### Prerequisites

- Python ≥ 3.12
- [uv](https://docs.astral.sh/uv/) for environment and dependency management

### Install

```bash
git clone git@github.com:Health-AI-Consortium/Onion.git
cd Onion
uv sync --group vantage6 --group dev --extra examples
```

The `examples` extra (`onion[examples]`: the MNIST example `onion_mnist` from
`examples/mnist`, installed editable, and kagglehub) is only needed for the MNIST tests.

vantage6 and nvflare have conflicting dependencies, so they live in separate
environments: `.venv` (vantage6) and `.venv-nvf` (nvflare). Create the latter with
`UV_PROJECT_ENVIRONMENT=.venv-nvf uv sync --group nvflare`.

### Download the test data

The proof of concept trains on MNIST, which is not committed to the repository
(`test/test_data/MNIST/` is gitignored). Download it once before running the test:

```bash
uv run python test/test_data/download_MNIST.py   # needs the examples extra (kagglehub)
```

### Configure

Copy the example environment file and adjust it for your setup:

```bash
cp .env.example .env
```

| Variable | Description |
| --- | --- |
| `DATA_PATH` | Directory with this node's MNIST IDX files (example only). Defaults to `test/test_data/MNIST`. |
| `ONION_NVFLARE_ENV` | Location of the nvflare environment for the Flare tests. Defaults to `.venv-nvf`. (A bridge node itself uses `ONION_NVFLARE_PYTHON`, set in the image.) |

The bridge settings (`ONION_FLARE_*`, `ONION_V6_*`) are per bridge node, in its node
config; see "Running against real servers".

### Run the tests

Run from the repository root:

```bash
uv run python -m test.test_protocol       # envelope format, no platforms needed
uv run python -m test.test_allowlist      # site allowlists in the vantage6 node format
uv run python -m test.test_executor       # OnionExecutor without Flare
uv run python -m test.test_bridge         # entrypoint on regular/bridge nodes (fake Flare job), sub-central
uv run python -m test.test_v6_bridge      # v6 -> v6 bridge against a fake lower vantage6 server
uv run python -m test.test_docker_executor  # executor's docker runner (needs docker; builds the images)
uv run python -m test.test_flare_prod     # bridge in prod mode on a local Flare deployment (nvflare poc; ~5 min)
uv run python -m test.test_mnist_flat     # example on a flat mocked vantage6 network
uv run python -m test.test_mnist_v6_central_flare  # full chain: v6 central -> v6 local + bridge node -> Flare (SimEnv); add --docker for docker on the sites
uv run python -m test.test_mnist_v6_central_v6     # full chain, all vantage6: bridge node -> fake lower v6 server
uv run python -m test.test_mnist_v6_central_mixed  # one v6 top layer over a v6 bridge org and a Flare bridge org (SimEnv); --fast: no Flare
uv run python -m test.test_v6_prod <config.json>   # v6 -> v6 on two real vantage6 servers (manual; see its docstring)
.venv-nvf/bin/python -m test.test_flare_job  # the bridge's Flare job (OnionController + OnionExecutor) in the simulator
```

`test_protocol`, `test_allowlist`, `test_executor`, `test_bridge`, `test_v6_bridge`,
`test_mnist_flat` and `test_mnist_v6_central_v6` run in CI, plus
`test_mnist_v6_central_flare --fast` (fake in-process bridge, no Flare) and
`test_mnist_v6_central_mixed --fast`. The Flare tests need `.venv-nvf` and the MNIST partitions
(`python -m test.test_data.load_MNIST`).

The tests subsample the data (`max_samples`) to keep them quick.

### Running against real servers

The algorithm is deployed as a standard Vantage6 algorithm, in two images:

- the **base image** (`Dockerfile`): Vantage6's `algorithm-base` plus Onion, with the
  Onion entrypoint (`python -m onion.v6.entrypoint`) as its `CMD`;
- the **algorithm image** (`examples/mnist/Dockerfile`, build context `examples/mnist`),
  `FROM` the base image: the algorithm's locked dependencies and package, and
  `PKG_NAME`, the package the entrypoint runs like `wrap_algorithm()` does (here
  `onion_mnist`).

```bash
docker build -t onion-base:dev .
docker build --build-arg ONION_BASE=onion-base:dev -t onion-mnist:dev examples/mnist
```

CI builds and pushes them to GitHub Container Registry, one tag prefix per image:

| Tag | Builds | Pushed as |
| --- | --- | --- |
| `base/vX.Y.Z` | `Dockerfile` | `ghcr.io/<repo>/base:X.Y.Z` and `:latest` |
| `mnist/vX.Y.Z` | `examples/mnist/Dockerfile`, `FROM` the base version it pins (`ONION_BASE`) | `ghcr.io/<repo>/mnist:X.Y.Z` and `:latest` |
| `dev` | both, the example `FROM` `base:dev` | `ghcr.io/<repo>/base:dev`, `ghcr.io/<repo>/mnist:dev` |

To release a new base and use it in the example: tag `base/vX.Y.Z`, set `ONION_BASE`
in `examples/mnist/Dockerfile` to that version, then tag `mnist/vA.B.C`. You then
point a vantage6 algorithm configuration at the algorithm image (and allow it on the
nodes and Flare sites, preferably by digest).

The base image also contains a second venv with nvflare (`/opt/onion-nvf`, built from the
locked `nvflare` dependency group). It's only used on a **bridge node**: a vantage6 node
whose algorithms get `ONION_FLARE_STARTUP_KIT` (path to a Flare admin startup kit inside
the container) or, for testing, `ONION_FLARE_ENV=sim` + `ONION_FLARE_N_CLIENTS`. See
`onion/bridge/flare.py` (`FlareBridge`) for all settings. Exact multi-node deployment
steps will be documented once the deployment flow is finalized; open points are in
`TODO.md` (the backlog, e.g. P2: a real deployment run).

### v6 bridge node

For testing, a bridge node can also run its sub-central's rounds on a **lower vantage6
network**: a collaboration on another vantage6 server. The bridge logs in there as a
user and runs each round as a task on the organizations of that round's sites, with
the same image; the lower nodes run it like any other task. Set these in the bridge
node's `algorithm_env` (see `onion/bridge/v6.py`, `V6Bridge`):

| Variable | Description |
| --- | --- |
| `ONION_V6_SERVER_URL` | URL of the lower server. Setting it makes the node a v6 bridge node. |
| `ONION_V6_SERVER_PORT`, `ONION_V6_API_PATH` | Port and API path. Default `443`, `/api`. |
| `ONION_V6_USERNAME`, `ONION_V6_PASSWORD` | The bridge's user on the lower server (required). It needs to create tasks in the collaboration and see its organizations and runs. |
| `ONION_V6_COLLABORATION` | Id of the lower collaboration (required). |
| `ONION_V6_ORGANIZATIONS` | Comma-separated organization ids of that collaboration that are sites below this bridge. Default: all. |
| `ONION_V6_DATABASES` | JSON list of databases for the lower tasks. Default `[{"label": "default"}]`. |
| `ONION_V6_PRIVATE_KEY` | Path (in the container) to the private key, if the lower collaboration is encrypted. |
| `ONION_V6_TIMEOUT` | Seconds a round may take; then its task is killed and the bridge call fails. Default: no limit. |

The image includes `vantage6-client` for this. The lower nodes must allow the image,
and the bridge node must be able to reach the lower server.

## Contributing

Pull requests are welcome. The repo uses `uv` for dependency management and a pre-commit
setup; CI runs flake8 and the protocol and flat mock tests on every push to `main`.

Onion is developed by the [Health AI Consortium](https://github.com/Health-AI-Consortium).
