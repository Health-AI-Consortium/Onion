# syntax=docker/dockerfile:1.4
FROM ghcr.io/vantage6/infrastructure/algorithm-base:4.15

WORKDIR /app

COPY pyproject.toml uv.lock /app/

RUN --mount=from=ghcr.io/astral-sh/uv:0.8,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv export --frozen --extra examples --no-hashes --no-emit-project -o /tmp/requirements.txt && \
    uv pip install --system \
      --index-url https://download.pytorch.org/whl/cpu \
      --extra-index-url https://pypi.org/simple \
      --index-strategy unsafe-best-match \
      -r /tmp/requirements.txt && \
    rm /tmp/requirements.txt

COPY . /app

ARG PKG_NAME="examples.mnist"

# Install your own package without re-resolving/re-downloading dependencies
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-deps /app

ENV PKG_NAME=${PKG_NAME}

# vantage6's UserClient, used when this image runs on a vantage6 bridge node (it logs in
# to the lower server). The base image has all its dependencies but not the client
# itself; install the version that matches the base image's vantage6-common.
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-deps "vantage6-client==$(python -c 'from importlib.metadata import version; print(version("vantage6-common"))')" && \
    python -c "import vantage6.client"

# Second environment with nvflare, used when this image runs on a Flare bridge node
# (vantage6 and nvflare can't share one). Unused on regular nodes; ~200 MB. Exactly the
# locked `nvflare` group of uv.lock, plus onion itself (no deps: the Flare side needs
# only nvflare and the standard library).
RUN --mount=from=ghcr.io/astral-sh/uv:0.8,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv export --frozen --only-group nvflare --no-hashes --no-emit-project -o /tmp/nvflare.txt && \
    uv venv --python python3 /opt/onion-nvf && \
    uv pip install --python /opt/onion-nvf/bin/python -r /tmp/nvflare.txt && \
    uv pip install --python /opt/onion-nvf/bin/python --no-deps /app && \
    /opt/onion-nvf/bin/python -c "import nvflare, onion.flare.recipe" && \
    rm /tmp/nvflare.txt
ENV ONION_NVFLARE_PYTHON=/opt/onion-nvf/bin/python
# ENV TF_USE_LEGACY_KERAS=1
# ENV TF_DISABLE_MLIR_CRASH_REPRODUCER=1
# ENV CUDA_MODULE_LOADING=LAZY


# Onion entrypoint: wrap_algorithm() on regular nodes; on a bridge node (ONION_FLARE_* or
# ONION_V6_* set) it runs the method's sub-central, its rounds on the network below.
CMD ["python", "-m", "onion.v6.entrypoint"]