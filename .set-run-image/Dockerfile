# set-core's own run image for set-run-heavy (change project-built-run-images): the set-core base
# plus what set-core's tests call. The tree is not in the image — it is synced and bind-mounted;
# the venv is made by the prepare (heavy_runs.prepare) inside the synced tree.
ARG SET_BASE
FROM ${SET_BASE}
RUN apt-get update \
 && apt-get install -y --no-install-recommends jq tmux procps rsync openssh-client xz-utils \
 && rm -rf /var/lib/apt/lists/*
# The tests run node scripts; the latest 24.x release, read from the release's own checksum list.
RUN v=$(curl -fsSL https://nodejs.org/dist/latest-v24.x/SHASUMS256.txt \
        | grep -oE 'node-v[0-9.]+-linux-x64\.tar\.xz' | head -1) \
 && curl -fsSL "https://nodejs.org/dist/latest-v24.x/$v" | tar -xJ -C /opt \
 && ln -s /opt/${v%.tar.xz}/bin/* /usr/local/bin/
# The Python of the developers' venvs, installed for every uid (runs use the caller's uid).
RUN uv python install 3.14 && chmod -R a+rX /opt/uv/python
# The runner mounts the tree at /w and the prepare makes /w/.venv: scripts that call `python3` (the
# bin/ tools under test) get the venv's interpreter, as they do on a developer's machine.
ENV PATH=/w/.venv/bin:${PATH}
