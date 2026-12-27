# The controller's image: the `factory` command. Python on Debian slim, not root, with nothing
# to write but /tmp and the state that is mounted. Build from the repository root:
#
#   docker build --file packages/factory/Dockerfile --tag factory .
#
# How to start it, and with which mounts: docs/controller.md. The App's key is mounted when it
# starts and is no part of the image: Dockerfile.dockerignore lets in only what is named there.

FROM docker.io/astral/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

FROM docker.io/library/python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS build
COPY --from=uv /uv /usr/local/bin/uv
# The locked dependencies, compiled now: nothing is written when it runs.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/factory
WORKDIR /source
COPY . .
RUN uv sync --locked --no-dev --no-editable --package agent-microbox-factory

FROM docker.io/library/python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
# git fetches the commit of a pull request. Debian's package, from the release of the pinned base.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/factory /opt/factory
ENV PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    PATH=/opt/factory/bin:$PATH
USER 65532:65532
ENTRYPOINT ["/opt/factory/bin/factory"]
