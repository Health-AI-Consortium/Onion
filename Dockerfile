# syntax=docker/dockerfile:1.4
FROM ghcr.io/vantage6/infrastructure/algorithm-base:4.15

WORKDIR /app

COPY pyproject.toml uv.lock /app/

RUN --mount=from=ghcr.io/astral-sh/uv:0.8,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv export --frozen --no-hashes --no-emit-project -o /tmp/requirements.txt && \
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
# (vantage6 and nvflare can't share one). Unused on regular nodes; ~200 MB.
RUN --mount=from=ghcr.io/astral-sh/uv:0.8,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    sh /app/deploy/nvflare-env/install.sh /opt/onion-nvf /app
ENV ONION_NVFLARE_PYTHON=/opt/onion-nvf/bin/python
# ENV TF_USE_LEGACY_KERAS=1
# ENV TF_DISABLE_MLIR_CRASH_REPRODUCER=1
# ENV CUDA_MODULE_LOADING=LAZY


# Onion entrypoint: wrap_algorithm() on regular nodes, forwards to the bridge agent on a
# bridge node (ONION_BRIDGE_URL), and flattens bridge results in the central container.
CMD ["python", "-m", "onion.v6.entrypoint"]