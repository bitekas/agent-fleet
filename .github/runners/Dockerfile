# The image every Linux CI job of this repository runs in: one throwaway container per job, started by supervisor.sh
# with a just-in-time runner registration (the playbook .claude/skills/machine-setup/technical/ci-container.md,
# section 5.2). Built inside the Incus container fleet-ci by `image.sh build`, which passes this directory as the build
# context; nothing here is COPYed in.
#
# WHAT A JOB GETS, and why each piece is here rather than fetched by the job:
#   - the system half of the runner contract, CONTRIBUTING.md section 9: its packages, each installed with
#     --no-install-recommends, and the tool cache at /opt/hostedtoolcache named by RUNNER_TOOL_CACHE and
#     AGENT_TOOLSDIRECTORY (actions/setup-python's Linux builds are compiled for that prefix);
#   - the packages a container image lacks that the contract's Ubuntu host has (procps, ...; see the apt layer);
#   - each binary this repository runs that the host's AppArmor profiles break inside a job, moved off its own path
#     (see below the apt layer);
#   - the GitHub Actions runner in /opt/actions-runner, started as `./run.sh` by user `runner` (the runner refuses root);
#   - in the tool cache, owned by `runner`, everything a job would otherwise download in EVERY run, because nothing
#     persists from one job to the next here: CPython 3.14 where actions/setup-python finds it, Node 22 where
#     actions/setup-node finds it, and the Chromium build Playwright installs for the sign-in driver's tests, in
#     playwright-browsers, which ci.yml points PLAYWRIGHT_BROWSERS_PATH at.
# NOT here, on purpose: sudo (no-new-privileges makes it unusable), docker (no Docker socket reaches a job), gitleaks
# (each job installs the pinned release into a directory of its own), and the npm and pip packages (a job installs
# those itself: they change with every commit).
#
# PINNING: the base image by digest, every download by exact version and its publisher's sha256 (the runner: its
# release notes; Node: SHASUMS256.txt; CPython: the release asset's digest in the GitHub API of actions/python-versions;
# Playwright: npm's registry, at the version the sign-in driver's package-lock.json pins).
#
# LAYER ORDER IS LOAD-BEARING FOR REBUILD TIME: each version ARG is declared right above the layer that uses it, because
# a changed ARG invalidates every RUN after its declaration; SOURCE_COMMIT, which changes on every build, is last.

ARG BASE_IMAGE=ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd
FROM ${BASE_IMAGE}

SHELL ["/bin/bash", "-o", "pipefail", "-c"]
# build-time only: a job sees the locale a systemd service has (none set), as on a runner unit
ARG DEBIAN_FRONTEND=noninteractive

# -- system packages ---------------------------------------------------------------------------------------------------
# Four groups, in CONTRIBUTING.md section 9's order: the browser tests' tools, the libraries Playwright's Chromium loads
# on Ubuntu 26.04 (no font package), the MySQL server that process-statistics' store_mysql.test.py starts for itself (the
# program alone: no service, no database), the base the jobs and tests use. Then what an Ubuntu host has and this base image
# does not, each named by the test or step that needs it: procps, for the `ps` the suite runs (measured 2026-12-16);
# locales, whose en_US.UTF-8 (generated here; the base image has only C, C.utf8 and POSIX) is the collating locale
# adding-an-agent/units.test.py's check L runs the skill's case guards under. The image sets no LANG or LC_ALL: the
# test names the locale itself, and a job keeps the locale a systemd service has.
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends \
      xvfb x11vnc websockify xinput x11-utils x11-apps imagemagick \
      libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libcairo2 libcups2t64 libdbus-1-3 libdrm2 \
      libgbm1 libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 \
      libxfixes3 libxkbcommon0 libxrandr2 libfontconfig1 libfreetype6 \
      mysql-server-core \
      git curl ca-certificates xz-utils xauth tmux coreutils systemd jq lsof \
      procps locales \
 && localedef -i en_US -f UTF-8 en_US.UTF-8 \
 && rm -rf /var/lib/apt/lists/*

# The host's AppArmor profiles attach to a binary by its resolved path, and a job's exec of such a path enters the
# host's profile, which cannot name the job's libraries (overlayfs maps them from a directory outside the job's root:
# "Failed name lookup - disconnected path" in the host's kernel log). The loader then fails with "cannot apply
# additional memory protection after relocation", exit 127. Measured on an Ubuntu 26.04 host (2026-12-16) for
# hostname, locale, lsblk, systemd-detect-virt and who. Each one this repository runs moves (dpkg-divert) to a path no
# profile names, with a link left at its own path: the exec resolves the link, so the profile never attaches, whatever
# PATH the caller pins. A copy ahead on PATH would miss agent-revive's installation check tests, which run `hostname`
# with PATH=<fakes>:<python>:/usr/bin:/bin. Today that is hostname (domainname and its family link to it) and locale,
# whose `locale -a` units.test.py's check L reads: undiverted it exits 127 in a job, and the check sees no locale at
# all. The last two lines prove, at build time, what check L needs: `locale -a` runs and lists en_US.utf8, and under
# it bash with globasciiranges off puts B inside [a-z] (C.UTF-8 does not). grep without -q reads all of its input, so
# pipefail cannot see a SIGPIPE'd locale.
RUN mkdir -p /usr/libexec/unattached \
 && dpkg-divert --quiet --local --rename --divert /usr/libexec/unattached/hostname --add /usr/bin/hostname \
 && ln -s /usr/libexec/unattached/hostname /usr/bin/hostname \
 && dpkg-divert --quiet --local --rename --divert /usr/libexec/unattached/locale --add /usr/bin/locale \
 && ln -s /usr/libexec/unattached/locale /usr/bin/locale \
 && locale -a | grep -x 'en_US.utf8' \
 && { LC_ALL=en_US.UTF-8 bash +O globasciiranges -c 'case B in [a-z]) exit 0 ;; esac; exit 1' \
      || { echo "en_US.UTF-8 does not put B inside [a-z]: check L of units.test.py cannot run under it" >&2; exit 1; }; }

RUN useradd --create-home --uid 1001 --shell /bin/bash runner

# -- the tool cache ----------------------------------------------------------------------------------------------------
# RUNNER_TOOL_CACHE is the first variable the runner reads for its tool directory; AGENT_TOOLSDIRECTORY is the one
# actions/setup-python's installer reads. Both name the prefix setup-python's builds are compiled for.
ENV RUNNER_TOOL_CACHE=/opt/hostedtoolcache \
    AGENT_TOOLSDIRECTORY=/opt/hostedtoolcache
RUN install -d -o runner -g runner /opt/hostedtoolcache
USER runner

# CPython, installed by the build's own setup.sh exactly as actions/setup-python installs it: into
# $AGENT_TOOLSDIRECTORY/Python/<version>/x64, with the x64.complete marker setup-python looks for.
ARG PYTHON_VERSION=3.14.11
ARG PYTHON_RELEASE=3.14.11-48195171397
ARG PYTHON_SHA256=1955a128a5adf8612425364b4b2d06036756bd2bd98fc8ad9654b073b8d2df89
RUN mkdir -p /tmp/python \
 && curl -fsSL --retry 3 -o /tmp/python.tar.gz \
      "https://github.com/actions/python-versions/releases/download/${PYTHON_RELEASE}/python-${PYTHON_VERSION}-linux-26.04-x64.tar.gz" \
 && echo "${PYTHON_SHA256}  /tmp/python.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/python.tar.gz -C /tmp/python \
 && (cd /tmp/python && bash ./setup.sh) \
 && rm -rf /tmp/python /tmp/python.tar.gz \
 && test -f "/opt/hostedtoolcache/Python/${PYTHON_VERSION}/x64.complete" \
 && "/opt/hostedtoolcache/Python/${PYTHON_VERSION}/x64/bin/python3" --version

# Node, where actions/setup-node finds a version satisfying "22" without a download
ARG NODE_VERSION=22.24.0
ARG NODE_SHA256=d97f6cf3dcda8aac8401ffc168b0e6b6debb387a10816752e40e4bc88de33fa2
RUN mkdir -p "/opt/hostedtoolcache/node/${NODE_VERSION}/x64" \
 && curl -fsSL --retry 3 -o /tmp/node.tar.xz \
      "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
 && echo "${NODE_SHA256}  /tmp/node.tar.xz" | sha256sum -c - \
 && tar -xJf /tmp/node.tar.xz --strip-components=1 -C "/opt/hostedtoolcache/node/${NODE_VERSION}/x64" \
 && rm -f /tmp/node.tar.xz \
 && touch "/opt/hostedtoolcache/node/${NODE_VERSION}/x64.complete"

# Playwright's Chromium, at the path ci.yml's "Chromium for the sign-in driver tests" step gives
# PLAYWRIGHT_BROWSERS_PATH. That step's `playwright install chromium`, at the same Playwright version, then finds every
# build present and downloads nothing. A Playwright bump in the lockfile is a bump here and an image rebuild; until
# then a job downloads the new build itself, slower and never broken.
ARG PLAYWRIGHT_VERSION=1.63.0
RUN PATH="/opt/hostedtoolcache/node/${NODE_VERSION}/x64/bin:$PATH" \
    PLAYWRIGHT_BROWSERS_PATH=/opt/hostedtoolcache/playwright-browsers \
    npx -y "playwright@${PLAYWRIGHT_VERSION}" install chromium \
 && rm -rf "$HOME/.npm" \
 && ls /opt/hostedtoolcache/playwright-browsers

# -- the GitHub Actions runner and its dependencies --------------------------------------------------------------------
USER root
ARG RUNNER_VERSION=2.339.0
ARG RUNNER_SHA256=f0838d46be1acab720e7d01fdb60ff7b3b5b6c763c3de9d045aadfcbbb4a1599
RUN mkdir -p /opt/actions-runner \
 && curl -fsSL --retry 3 -o /tmp/runner.tar.gz \
      "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz" \
 && echo "${RUNNER_SHA256}  /tmp/runner.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/runner.tar.gz -C /opt/actions-runner \
 && rm -f /tmp/runner.tar.gz \
 && apt-get update -qq \
 && /opt/actions-runner/bin/installdependencies.sh \
 && rm -rf /var/lib/apt/lists/* \
 && chown -R runner:runner /opt/actions-runner

USER runner
# Docker sets HOME from the passwd entry but not USER, which a systemd service and a login shell both have
ENV USER=runner
WORKDIR /opt/actions-runner
# supervisor.sh passes `./run.sh` explicitly; the runner reads its single-use registration from
# ACTIONS_RUNNER_INPUT_JITCONFIG and removes that variable from its own environment before any job step runs.
CMD ["./run.sh"]

# the source commit, stamped by image.sh build (it is in the tag too); "unknown" only for a hand-run `docker build`
ARG SOURCE_COMMIT=unknown
LABEL org.opencontainers.image.title="fleet-ci-runner" \
      org.opencontainers.image.description="Throwaway Linux CI runner for agent-fleet" \
      org.opencontainers.image.revision="${SOURCE_COMMIT}"
