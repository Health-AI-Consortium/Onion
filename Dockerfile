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


# Onion entrypoint: wrap_algorithm() on regular nodes; on a Flare bridge node
# (ONION_FLARE_* set) it runs the task on the Flare network below instead.
# It also flattens bridge results in the central container.
CMD ["python", "-m", "onion.v6.entrypoint"]