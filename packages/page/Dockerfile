# The page's image: Python on Debian slim, not root, with the page's own files and nothing else.
# Both containers of compose.yaml are made from it. Build from the repository root:
#
#   docker build --file packages/page/Dockerfile --tag factory-page .
#
# How to start it: docs/page.md.

FROM docker.io/library/python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
# Where the page makes its socket for the door. Docker takes over who may write there when it makes
# the volume, and the containers run as the operator, whose id is not known here and can change.
RUN mkdir -m 777 /run/door
COPY packages/page/src/factory_page /opt/page/factory_page
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/opt/page
USER 65532:65532
ENTRYPOINT ["python", "-m", "factory_page"]
