# The base run image of set-run-heavy (change project-built-run-images).
# A userland and uv — nothing of any one project's stack. A project's own Dockerfile starts
#     ARG SET_BASE
#     FROM ${SET_BASE}
# and adds its language version, system libraries and tools. Runs happen as the caller's uid with
# HOME=/tmp, so anything installed for every user goes to a fixed path, never under a home.
FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends bash ca-certificates curl git \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /usr/local/bin/
ENV UV_PYTHON_INSTALL_DIR=/opt/uv/python \
    UV_CACHE_DIR=/tmp/uv-cache \
    UV_LINK_MODE=copy
# A tree synced from another machine is owned by the caller's uid; git must not call it dubious.
RUN git config --system --add safe.directory '*'
