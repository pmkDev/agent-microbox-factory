# The controller's image: the `factory` command. Python on Debian slim, not root, with nothing
# to write but /tmp and the state that is mounted. Build from the repository root:
#
#   docker build --file packages/factory/Dockerfile --tag factory \
#     --build-arg COMMIT="$(git rev-parse HEAD)$([ -z "$(git status --porcelain)" ] || echo -dirty)" .
#
# COMMIT is what the controller says about itself. Without it the commit counts as unknown.
#
# How to start it, and with which mounts: docs/controller.md. The App's key is mounted when it
# starts and is no part of the image: Dockerfile.dockerignore lets in only what is named there.

FROM docker.io/astral/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM docker.io/library/python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS build
COPY --from=uv /uv /usr/local/bin/uv
# The locked dependencies, compiled now: nothing is written when it runs.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/factory
WORKDIR /source
COPY . .
RUN uv sync --locked --no-dev --no-editable --package agent-microbox-factory

FROM docker.io/library/python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
# git fetches the commit of a pull request. Debian's package, from the release of the pinned base.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/factory /opt/factory
ARG COMMIT=""
ENV FACTORY_COMMIT=$COMMIT \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    PATH=/opt/factory/bin:$PATH
USER 65532:65532
ENTRYPOINT ["/opt/factory/bin/factory"]
