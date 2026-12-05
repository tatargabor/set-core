# set-core's own run image for set-run-heavy (change project-built-run-images): the set-core base
# plus what set-core's tests call. The tree is not in the image — it is synced and bind-mounted;
# the venv is made by the prepare (heavy_runs.prepare) inside the synced tree.
ARG SET_BASE
FROM ${SET_BASE}
# lsof: the fleet's process readers resolve it by absolute path (measured 2026-12-05: a test
# failed on the bare name when it was missing).
RUN apt-get update \
 && apt-get install -y --no-install-recommends jq tmux procps rsync openssh-client xz-utils python3 lsof \
 && rm -rf /var/lib/apt/lists/*
# The tests run node scripts; the latest 24.x release, read from the release's own checksum list.
RUN v=$(curl -fsSL https://nodejs.org/dist/latest-v24.x/SHASUMS256.txt \
        | grep -oE 'node-v[0-9.]+-linux-x64\.tar\.xz' | head -1) \
 && curl -fsSL "https://nodejs.org/dist/latest-v24.x/$v" | tar -xJ -C /opt \
 && ln -s /opt/${v%.tar.xz}/bin/* /usr/local/bin/
# The Python of the developers' venvs, installed for every uid (runs use the caller's uid).
RUN uv python install 3.14 && chmod -R a+rX /opt/uv/python
# The runner mounts the tree at /w and the prepare makes /w/.venv: scripts that call `python3` get
# the venv's interpreter, and the tree's own set-* tools are on PATH — on a developer's machine the
# installed copies are (measured 2026-12-05: 13 leakscan tests wanted `set-leakscan` on PATH).
# Debian's python3 above serves the tests that run a hook with a minimal PATH (/usr/bin:/bin).
ENV PATH=/w/.venv/bin:/w/bin:${PATH}
# The OpenSpec CLI the merger's archive calls, at the version the developers run.
# --prefix /usr/local: npm's own global prefix is node's directory under /opt, which is not on PATH.
RUN npm install -g --prefix /usr/local @fission-ai/openspec@1.14.0 && openspec --version
# Tests make commits; a developer's machine has a global git identity, a container has none. It
# goes into $HOME (HOME=/tmp at run time), not --system: a test that points HOME elsewhere to
# measure a MISSING identity must not see it, as it does not on a developer's machine (measured
# 2026-12-05: the --system identity failed exactly that test). Writable, as a home file is.
RUN git config --file /tmp/.gitconfig user.name "set-run-heavy" \
 && git config --file /tmp/.gitconfig user.email "run@set-run-heavy.invalid" \
 && chmod 666 /tmp/.gitconfig
