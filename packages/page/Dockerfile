# The page's image: Python on Debian slim, not root, with the page's own files and nothing else.
# Both containers of compose.yaml are made from it. Build from the repository root:
#
#   docker build --file packages/page/Dockerfile --tag factory-page .
#
# How to start it: docs/page.md.

FROM docker.io/library/python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
# Where the page makes its socket for the door. Docker takes over who may write there when it makes
# the volume, and the containers run as the operator, whose id is not known here and can change.
RUN mkdir -m 777 /run/door
COPY packages/page/src/factory_page /opt/page/factory_page
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/opt/page
USER 65532:65532
ENTRYPOINT ["python", "-m", "factory_page"]
