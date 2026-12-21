# syntax=docker/dockerfile:1
# Empty unless compose.yaml supplies the checkout's .git as the "git" build context
FROM scratch AS git

FROM node:26.15.1-alpine3.24@sha256:dd6f241b9c59c6b93629e3b597f4581a834bce342b9834a68cd6cb264abe113f AS build
# Set by the release workflow (tag without "v", commit, owner/repo); empty = "dev" build
ARG APP_VERSION=
ARG GIT_SHA=
ARG REPOSITORY=
WORKDIR /app
COPY scripts ./scripts
COPY src ./src
RUN --mount=type=bind,from=git,target=/git \
    APP_VERSION="${APP_VERSION}" GIT_SHA="${GIT_SHA}" REPOSITORY="${REPOSITORY}" GIT_DIR=/git \
    node scripts/build.mjs web

FROM node:26.15.1-alpine3.24@sha256:dd6f241b9c59c6b93629e3b597f4581a834bce342b9834a68cd6cb264abe113f
ENV PORT=8080 BREWFORECAST_DB=/data/brewforecast.sqlite3 BREWFORECAST_PUBLIC=/app/public BREWFORECAST_REQUIRE_AUTH=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=build /app/dist/web ./public
COPY requirements.txt ./
## CVE-2026-115791: require the patched Alpine Python runtime and bytecode packages.
## CVE-2026-119586: require patched sqlite-libs 3.54.1-r1. The Alpine aarch64 mirror
## has not published r1 yet, so arm64 accepts r0 for now (apk still takes r1 once it
## lands). Remove the arm64 exception when aarch64 ships 3.54.1-r1.
ARG TARGETARCH
RUN case "$TARGETARCH" in arm64) SQLITE_MIN=3.54.1-r0 ;; *) SQLITE_MIN=3.54.1-r1 ;; esac \
 && apk upgrade --no-cache && apk add --no-cache 'python3>=3.14.11-r0' 'pyc>=3.14.11-r0' "sqlite-libs>=$SQLITE_MIN" tzdata \
 && apk add --no-cache --virtual .python-build-deps py3-pip \
 && python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
 && /opt/venv/bin/python -m pip uninstall -y pip setuptools wheel \
 && apk del .python-build-deps \
 && rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
 && mkdir -p /data && chown node:node /data
COPY brewforecast ./brewforecast
USER node
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/health || exit 1
CMD ["/opt/venv/bin/python", "-m", "uvicorn", "brewforecast.api:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
