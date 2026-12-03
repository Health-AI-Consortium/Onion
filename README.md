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
2. A regular node just runs `local` on its own data. A bridge doesn't need to know the
   top layer's `central` logic: it receives a plain function call (an Onion
   **envelope**: method, arguments, image/package), runs it on every site of its own
   network using that network's platform, and returns the results up.
3. The top-level `central` collects the results, aggregates them, and starts the next round.

The goal is that the user's algorithm needs no Onion-specific code at all; see
[`PLAN.md`](PLAN.md) for the design and phases.

## Current status

Onion is in **early development**, currently focused on **vantage6 (v4.x) on top of
NVIDIA FLARE**:

- `examples/mnist`: a plain vantage6 algorithm (FedAvg on a small PyTorch CNN on MNIST),
  free of Onion-specific code. Runs on a flat (mocked) vantage6 network.
- `onion.protocol`: the envelope format passed between layers.
- `onion.bridge.flare`: runs an envelope as a Flare job (simulated with `SimEnv`) in a
  separate nvflare environment, by default with the generic Onion job.
- `onion.flare`: the generic Flare side, with nothing application-specific in it.
  `OnionExecutor` runs any v6 algorithm on a Flare site, with per-site data configured
  like a v6 node's databases. `OnionController` sends an envelope to all sites and
  collects one result per site (passthrough), which the top-level `central` sees as
  extra organisations.
- `onion.bridge.v6`: forwards an envelope to a lower vantage6 network.

Not wired up yet: detecting bridge nodes inside vantage6 and routing to the bridge,
and running against a real (non-simulated) Flare deployment (`PLAN.md`, phase 4). The
tests mock the bridge node.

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
| `PLAN.md` | Design and phased plan (with progress). |
| `onion/protocol.py` | `Envelope` (the function call passed between layers) and helpers to wrap/flatten bridge results. |
| `onion/bridge/flare.py` | v6 → Flare bridge: runs a Flare job script (default `onion/flare/job.py`) in the nvflare environment (`.venv-nvf`). |
| `onion/bridge/v6.py` | v6 → v6 bridge: forwards an envelope to a lower vantage6 server. |
| `onion/v6/mock.py` | `MockClient`: vantage6's `MockAlgorithmClient` with the `UserClient` `task.create` signature, optional bridge orgs, and flattening of passthrough bridge results. |
| `onion/flare/executor.py` | `OnionExecutor`: generic Flare client script; runs the envelope's v6 function per site the way a v6 node does (`wrap_algorithm()` in a subprocess). |
| `onion/flare/site.py` | Per-site config (`ONION_SITE_CONFIG`): interpreter, allowed packages, databases, extra env. |
| `onion/flare/controller.py` | `OnionController`: Flare server workflow that sends an envelope to all sites and collects one result per site (passthrough). |
| `onion/flare/recipe.py` | `OnionRecipe`: the Flare job (controller + executor, envelope shipped with the job). |
| `onion/flare/job.py` | Default bridge job script: runs `OnionRecipe` in the simulator, returns a passthrough bridge result. |
| `examples/mnist/` | The MNIST example algorithm (`central`, `local`, model, training, data loading). |
| `examples/mnist/flare/` | Hand-written FedAvg Flare app for the example, as an example of a custom bridge job script. |
| `examples/echo/` | Tiny v6 algorithm (`echo`, `@data`-based `describe`) for testing the plumbing. |
| `experiments/flare_top/` | Earlier Flare-on-top experiment; unmaintained. |
| `main.py` | Runs the example's `central` on a real vantage6 server (reads `credentials.py`). |
| `Dockerfile` | Standard vantage6 algorithm image (based on `algorithm-base:4.15`), wrapping `examples.mnist`. |
| `test/` | Tests (see below), plus MNIST download and partitioning utilities in `test/test_data/`. |
| `.github/workflows/github_actions.yaml` | CI: lint, tests, and Docker image build/push on release tags. |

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
uv sync --group vantage6 --group dev
```

vantage6 and nvflare have conflicting dependencies, so they live in separate
environments: `.venv` (vantage6) and `.venv-nvf` (nvflare). The v6 → Flare bridge creates
`.venv-nvf` itself (`uv sync --group nvflare`) on first use.

### Download the test data

The proof of concept trains on MNIST, which is not committed to the repository
(`test/test_data/MNIST/` is gitignored). Download it once before running the test:

```bash
uv add --dev kagglehub
python test/test_data/download_MNIST.py
```

### Configure

Copy the example environment file and adjust it for your setup:

```bash
cp .env.example .env
```

| Variable | Description |
| --- | --- |
| `DATA_PATH` | Directory with this node's MNIST IDX files (example only). Defaults to `test/test_data/MNIST`. |
| `ONION_NVFLARE_ENV` | Location of the nvflare environment for the v6 → Flare bridge. Defaults to `.venv-nvf`. |
| `SERVER_URL` | URL of the lower vantage6 server (v6 → v6 bridge). |
| `SERVER_PORT` | Port of the (sub-)server. |
| `SERVER_API` | API path, e.g. `/api`. |
| `USERNAME` | Username for authenticating against the server. |
| `PASSWORD` | Password for authenticating against the server. |
| `PRIVATE_KEY` | Path to a private key, used when the collaboration has encryption enabled. |

### Run the tests

Run from the repository root:

```bash
uv run python -m test.test_protocol       # envelope format, no platforms needed
uv run python -m test.test_executor       # OnionExecutor without Flare
uv run python -m test.test_mnist_flat     # example on a flat mocked vantage6 network
uv run python -m test.test_mnist_v6_flare # example's `local` through the v6 -> Flare bridge (SimEnv)
uv run python -m test.test_mnist_v6_central_flare  # full chain: v6 central -> v6 local + bridge org -> Flare (SimEnv)
.venv-nvf/bin/python -m test.test_flare_executor  # OnionExecutor + OnionController in the Flare simulator
```

The first three run in CI, plus `test_mnist_v6_central_flare --fast` (fake in-process bridge, no Flare). `test_flare_executor` needs the MNIST partitions
(`python -m test.test_data.load_MNIST`).

The tests subsample the data (`max_samples`) to keep them quick.

### Running against real servers

The algorithm is deployed as a standard Vantage6 algorithm: the `Dockerfile` is based on
Vantage6's `algorithm-base` image, and its entrypoint wraps the `examples.mnist` package with
`wrap_algorithm()`. CI builds the image and pushes it to GitHub Container Registry when
you create a release tag (`release/vX.Y.Z`, or `dev`); you then point a Vantage6
algorithm configuration at that image. Exact multi-node deployment steps will be
documented once the deployment flow is finalized.

## Contributing

Pull requests are welcome. The repo uses `uv` for dependency management and a pre-commit
setup; CI runs flake8 and the protocol and flat mock tests on every push to `main`.

Onion is developed by the [Health AI Consortium](https://github.com/Health-AI-Consortium).
