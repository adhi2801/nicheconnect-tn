# syntax=docker/dockerfile:1
#
# Two images from one file (D-063):
#
#   api          the web app, what ECS runs behind the load balancer. Only
#                the app's dependencies from uv.lock: no developer tools,
#                no torch.
#   embeddings   api plus CPU torch and the embedding model, baked in. It runs
#                scripts/refresh_embeddings.py as a scheduled task. D-052 kept
#                torch out of the API: no request ever loads the model (it
#                takes about 23 seconds), and torch's advisory surface stays
#                out of the strict audit the API image is held to.
#
#   docker build --target api -t nicheconnect-api .
#   docker build --target embeddings -t nicheconnect-embeddings .
#
# The base is pinned by digest, not by tag, so the same bytes build every
# time; a newer base is a reviewed change (D-047's upgrade rule).

ARG PYTHON_IMAGE=python:3.14.10-slim-trixie@sha256:3cabfd7d7aaf394e6040e79fa1eec6ca1c52b74ed9188650472695d9a9326999
# uv, which installs exactly what uv.lock pins (D-072). Astral's own image,
# pinned by digest like the base: a moved tag can never change the build.
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0

FROM ${UV_IMAGE} AS uv

# --- build: packages into a virtual environment, then discarded --------------
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
# Into /opt/venv, with the image's own Python (uv never downloads another),
# compiled to bytecode once here rather than on every start, and copied
# rather than linked so the environment stands on its own in the next stage.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1
WORKDIR /tmp/project
COPY pyproject.toml uv.lock ./
# --locked: refuses to build if uv.lock is out of step with pyproject.toml.
# Every download's hash is checked against the lock. The app only: no
# developer tools (--no-dev), and the project itself is not a package.
RUN uv sync --locked --no-dev --no-install-project

# --- api: what runs behind the load balancer ------------------------------------
FROM ${PYTHON_IMAGE} AS api
# A fixed, unprivileged user: the app never needs root, so it never has it.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /srv --no-create-home app
# Debian security fixes the pinned base does not carry yet (D-068): OpenSSL
# (9 CVEs, one High) and PCRE2 (one High), published after the base was
# built on 19 September; and APT itself (CVE-2026-109518, High: a tampered
# mirror or proxy could get an unverified package installed, D-159); and
# zlib (CVE-2026-76844 and CVE-2026-85091, High; CVE-2026-27171, Medium),
# found by the image gate on 11 November (D-178); and glibc (14 CVEs, up to
# Medium), zstd (CVE-2026-124851) and shadow's passwd and login.defs
# (CVE-2026-135901), found by the image gate on 26 November (D-203).
# OpenSSL raised to 3.5.10 (CVE-2026-124709, -107494, -107496, -95691,
# -95692, -121482, -84786 and -88823, High; three Medium; one unknown),
# found by the image gate on 6 December (D-215). glibc raised to
# 2.41-12+deb13u6 (CVE-2026-84243, High; CVE-2026-121757, -121758 and
# -124024, Medium; CVE-2026-126765, Low), found by the image gate on
# 9 December (D-220).
# Exact versions, upgrade only, so the build stays
# reproducible. Remove this step when the base digest moves to an image
# that already has these versions or newer; Grype will say if it is early.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends --only-upgrade \
        openssl=3.5.10-1~deb13u1 \
        libssl3t64=3.5.10-1~deb13u1 \
        openssl-provider-legacy=3.5.10-1~deb13u1 \
        libpcre2-8-0=10.46-1~deb13u3 \
        apt=3.0.4 \
        libapt-pkg7.0=3.0.4 \
        zlib1g=1:1.3.dfsg+really1.3.1-1+deb13u1 \
        libc6=2.41-12+deb13u6 \
        libc-bin=2.41-12+deb13u6 \
        libzstd1=1.5.7+dfsg-1+deb13u1 \
        passwd=1:4.17.4-2+deb13u1 \
        login.defs=1:4.17.4-2+deb13u1 \
    && rm -rf /var/lib/apt/lists/*
# RES_OPTIONS bounds every name lookup (D-186 point 14a, Adhi, 18 November
# 2026): glibc's resolver reads it over resolv.conf, so a lookup waits at
# most 1 s a try and tries twice per nameserver, not glibc's 5 s. Python's
# getaddrinfo takes no timeout of its own, so this is what keeps a slow
# resolver inside an outside call's limit wherever the image runs.
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RES_OPTIONS="timeout:1 attempts:2"
COPY --from=build /opt/venv /opt/venv
# Nothing is installed at run time, so the running image carries no
# installer. uv's environment never had pip; the base image's Python does,
# so it goes. Named by full path: with the venv first on PATH, a bare
# `python` is the environment's.
RUN /usr/local/bin/python -m pip uninstall --yes --quiet pip
# OpenSSL must not run in FIPS mode: CVE-2026-119170 (hashlib's FIPS
# enforcement, only in Python 3.14.10) is accepted in .grype.yaml because
# it cannot apply while FIPS mode is off (D-190). The build fails if a
# change ever turns it on, so the reason stays true while it is accepted.
RUN /usr/local/bin/python -c "import _hashlib, sys; sys.exit(_hashlib.get_fips_mode())"
WORKDIR /srv
# Only what runs: the app, the migrations, and the scripts a founder runs
# against production (make_admin, refresh_embeddings). Tests, docs and the
# developer's .env never enter the image (.dockerignore).
COPY --chown=app:app app ./app
COPY --chown=app:app alembic ./alembic
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app scripts ./scripts
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
# One process per container: rate limits and idempotency live in Valkey and
# jobs in DBOS, so more capacity is more containers, not more workers.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]

# --- embeddings: api plus the model, for the scheduled refresh ------------------
FROM build AS embeddings-build
# The app plus the ml group (D-052). uv.lock takes torch from PyTorch's CPU
# index: the default wheel drags in about 1.4 GB of CUDA for a workload that
# never touches a GPU.
RUN uv sync --locked --no-dev --group ml --no-install-project
# The model at a fixed revision, fetched once at build time and never at run
# time. A new revision is a reviewed change, like any other dependency. It
# must equal MODEL_REVISION in app/modules/matching/embedder.py, which asks
# for this exact commit; offline, any other would not be found. A test
# (test_embedding_service.py) fails if the two differ.
ARG MODEL_REVISION=97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3
ENV HF_HOME=/opt/hf
RUN /opt/venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3-Embedding-0.6B', revision='${MODEL_REVISION}')"

FROM api AS embeddings
COPY --from=embeddings-build /opt/venv /opt/venv
COPY --from=embeddings-build --chown=app:app /opt/hf /opt/hf
# Offline: a running task must never reach out to download anything.
ENV HF_HOME=/opt/hf \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1
USER app
HEALTHCHECK NONE
CMD ["python", "scripts/refresh_embeddings.py"]
