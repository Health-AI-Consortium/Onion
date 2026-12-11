# syntax=docker/dockerfile:1.4
# Onion base image: vantage6's algorithm-base plus Onion, its entrypoint, the vantage6
# client and the nvflare venv for Flare bridge nodes. No algorithm in it: build your
# algorithm's image FROM this one (see examples/mnist/Dockerfile).
FROM ghcr.io/vantage6/infrastructure/algorithm-base:4.15

# uv for every install below, and for the algorithm images built on this one. System
# Python by default; copy (not hardlink) out of the cache mount; torch's +cpu wheels
# (and other packages on extra indexes) may only exist on one index, so let uv pick
# the best match across indexes instead of stopping at the first that has the package.
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /bin/
ENV UV_SYSTEM_PYTHON=1 \
    UV_LINK_MODE=copy \
    UV_INDEX_STRATEGY=unsafe-best-match

# vantage6's UserClient, used when the image runs on a vantage6 bridge node (it logs in
# to the lower server). algorithm-base has all its dependencies but not the client
# itself; install the version that matches its vantage6-common.
RUN --mount=type=cache,target=/root/.cache/uv \
    V6=$(python -c 'from importlib.metadata import version; print(version("vantage6-common"))') && \
    uv pip install --no-deps "vantage6-client==$V6"
RUN python -c "import vantage6.client"

WORKDIR /opt/onion
COPY pyproject.toml uv.lock README.md ./

# Second environment with nvflare, used when the image runs on a Flare bridge node
# (vantage6 and nvflare can't share one). Unused on regular nodes; ~200 MB. Exactly the
# locked `nvflare` group of uv.lock, plus Onion itself (below).
ENV ONION_NVFLARE_PYTHON=/opt/onion-nvf/bin/python
RUN uv export --frozen --only-group nvflare --no-hashes --no-emit-project -o /tmp/nvflare.txt
RUN uv venv --python python3 /opt/onion-nvf
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --python $ONION_NVFLARE_PYTHON -r /tmp/nvflare.txt

# Onion, into both environments. No deps: it has none, and the Flare side needs only
# nvflare and the standard library. Only onion/ is copied, so no examples.
COPY onion ./onion
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --no-deps . && \
    uv pip install --python $ONION_NVFLARE_PYTHON --no-deps .
RUN python -c "import onion.v6.entrypoint" && \
    $ONION_NVFLARE_PYTHON -c "import nvflare, onion.flare.recipe"

# Onion entrypoint: wrap_algorithm() on regular nodes; on a bridge node (ONION_FLARE_* or
# ONION_V6_* set) it runs the method's sub-central, its rounds on the network below.
# The algorithm image sets PKG_NAME, the package it runs.
CMD ["python", "-m", "onion.v6.entrypoint"]
