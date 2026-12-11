# syntax=docker/dockerfile:1.4
# The MNIST algorithm image, built FROM the Onion base image: the template for your own
# algorithm's image. Build context: this directory (examples/mnist), so nothing else of
# the Onion repo ends up in the image.
#
#   docker build -t <image> examples/mnist
#   docker build --build-arg ONION_BASE=onion-base:dev -t onion-mnist:dev examples/mnist
#
# The base image brings Onion, vantage6, its entrypoint (the CMD) and uv, set up to
# install into the system Python. Pin the base version you tested with.
ARG ONION_BASE=ghcr.io/health-ai-consortium/onion/base:latest
FROM ${ONION_BASE}

WORKDIR /app

# Dependencies, exactly as locked (the index URLs come along in the requirements file)
COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-hashes --no-emit-project --emit-index-url -o /tmp/requirements.txt
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install -r /tmp/requirements.txt

# The package itself, without re-resolving dependencies
COPY onion_mnist ./onion_mnist
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --no-deps . && \
    python -c "import onion_mnist"

# The package the entrypoint runs
ENV PKG_NAME=onion_mnist
