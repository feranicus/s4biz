# ---- stage 1: build the React site ----------------------------------------------------------
FROM node:20-slim AS fe
WORKDIR /fe
COPY webapp/frontend/package.json webapp/frontend/package-lock.json* ./
# npm ci, never npm install: the image must build EXACTLY the committed lockfile, or a CVE fixed in
# git (react-router 7.18.8, vite 6.4.6) is not provably what runs. npm ci also fails loudly when
# package.json and the lockfile disagree, instead of silently resolving something else.
RUN npm ci --no-audit --no-fund
COPY webapp/frontend/ ./

# THE GATES LIVE HERE, NOT IN ship.py, AND THAT IS DELIBERATE.
#
# The render gate needs esbuild, whose binary is a PER PLATFORM optional dependency. The operator's
# node_modules sits in a shared folder, so a Linux-native install fails on Windows with
# "@esbuild/win32-x64 could not be found": a gate that cannot run on the machine that invokes it.
# Three consecutive ships were lost to exactly that, each time to a fix that was green in a Linux
# sandbox and impossible on the operator's box.
#
# This stage does a fresh npm ci inside linux/amd64, so the toolchain is correct BY
# CONSTRUCTION, there is no operator setup to drift, and a failure here fails the image and
# therefore the deploy. Nothing broken can ship, and there is still exactly one command.
#
#   i18n_gate      every locale complete, content arrays parallel, no long dash, no price,
#                  no HTML entity, no sentence over 30 words, tab labels short enough
#   layout_gate    the header row fits in every language at every breakpoint, the two chrome
#                  controls still match, every route reachable and registered in all four places
#   contrast_gate  WCAG pairs, the reserved call-to-action fill, no retired palette, no invisible
#                  text, and the app chrome agreeing with itself across three files
#   render_gate    every page server-rendered in every language, plus 1800 frames of the hero
#                  animation executed against a validating canvas. A build passing is not a page
#                  working: an undefined identifier or a malformed colour is legal JavaScript
#                  until it executes.
RUN node tools/i18n_gate.mjs \
 && node tools/layout_gate.mjs \
 && node tools/contrast_gate.mjs \
 && node tools/render_gate_classifier.test.mjs \
 && node tools/canvas_smoke.mjs \
 && node tools/render_gate.mjs

RUN npm run build

# WHAT THE WORLD CAN READ. Runs AFTER the build because it measures dist/, not the source: no
# source maps (a shipped .map hands over the entire original source), no secrets or droplet
# addresses in the bundle, no HTML comments in the shell, and the structured data intact.
RUN node tools/shipped_shell.mjs

# ---- stage 2: FastAPI serving the built site --------------------------------------------------
# UBUNTU 24.04, NOT DEBIAN 13 (22 Dec 2026). python:3.12-slim sits on Debian 13, where 65 HIGH
# findings (util-linux, krb5, sqlite3, curl, glibc, perl, ncurses ...) have status "affected": no
# fixed package exists, so no rebuild could clear them. Ubuntu 24.04 ships the same CPython 3.12,
# patches these packages, and colttechbot on it had 2 HIGH, both fixed by the upgrade below.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 LANG=C.UTF-8
# OS_PATCH_LEVEL is the date the OS packages were last refreshed. It is COMMITTED on purpose: an
# unchanged RUN line is served from the layer cache for months, and `apt-get upgrade` inside a cached
# layer upgrades nothing. Changing the date is what makes the fixes arrive.
ARG OS_PATCH_LEVEL=2026-12-22
# tzdata and the `python` name come with python:3.12-slim and not with ubuntu:24.04.
RUN echo "OS patch level $OS_PATCH_LEVEL" && apt-get update && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends ca-certificates curl tzdata python3 python3-pip \
 && ln -s /usr/bin/python3 /usr/local/bin/python \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY webapp/backend/requirements.txt ./requirements.txt
# THE INSTALLER LEAVES WITH THE BUILD. pip vendors its own certifi (2026.6.17, CRITICAL CVE-2026-144304),
# urllib3, msgpack and setuptools, and nothing in this container installs packages at runtime.
# UBUNTU'S pip CANNOT BE UPGRADED IN PLACE (22 Dec 2026, rollout HALTED on all three projects):
# the manifest pins pip==26.2.0, so pip tried to replace python3-pip's 24.0 and died with
# "Cannot uninstall pip 24.0, RECORD file not found. Hint: The package was installed by debian."
# --ignore-installed puts the whole manifest (pip 26.2 included) BESIDE Ubuntu's packages instead
# of replacing them; then pip removes its own copy and apt purges Ubuntu's.
RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed -r requirements.txt \
 && python3 -m pip uninstall -y --break-system-packages pip \
 && apt-get purge -y python3-pip && apt-get autoremove -y \
 && python3 -c "import fastapi, uvicorn, ssl, sqlite3"
COPY webapp/backend/app ./app
COPY --from=fe /fe/dist ./frontend_dist
ENV FRONTEND_DIST=/app/frontend_dist DATA_DIR=/data
# /var/log/s4biz too: the volume takes this directory's owner when it is first filled. It was missing, so the
# app (uid 10001) could never write its events file and no line ever reached Grafana by that road (23 Dec 2026).
RUN mkdir -p /data /var/log/s4biz
# Run as a non-root user. The image needs no privileged operation at runtime, and a container that
# does not need root should not have it.
RUN useradd -r -u 10001 s4biz && chown -R s4biz:s4biz /app /data /var/log/s4biz
USER s4biz
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
