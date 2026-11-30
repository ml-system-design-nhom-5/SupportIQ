# The image of one ai-service replica (ARCH-10). CI builds it. Both base images are pinned
# by digest, so every build starts from the same layers (WF-20). The image holds no secret,
# no model weight, and no development credential (SEC-29): settings come from the
# environment at run time, and the release assets are added at deploy time (ADR-0018,
# Deploy).

# uv 0.11.11, the version that CI pins, as a stage of its own: the image builder of Modal
# refuses a reference with both a tag and a digest in `COPY --from`, and accepts one in `FROM`
# (deploy/README.md, Runs by hand, step 6).
FROM ghcr.io/astral-sh/uv:0.11.11@sha256:798712e57f879c5393777cbda2bb309b29fcdeb0532129d4b1c3125c5385975a AS uv

# Python 3.14.4, the version of ../.python-version (PY-01).
FROM python:3.14.4-slim@sha256:2ca02f32b4d9d893863367ce07ec1972819f476dd38d8612f2a9cb6a41cbb727 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /build
# fasttext-wheel builds from sdist on Python 3.14, so the build stage needs a C++ compiler
# and GCC 14 needs <cstdint> explicitly included for fasttext 0.9.2.
RUN apt-get update && apt-get install -y --no-install-recommends g++ && rm -rf /var/lib/apt/lists/*
ENV CXXFLAGS="-include cstdint"
# The runtime dependencies first, from the lockfile only, so code changes reuse this layer.
# The image runs the real model, so it installs torch from the CPU index (ADR-0021, Python
# and dependencies, statement 2). The image builder of Modal sets UV_INDEX_URL to its own
# package mirror, which uv.lock does not name, so `--locked` would refuse the lockfile: both
# syncs unset it and use the indexes of uv.lock, as CI does (deploy/README.md, Runs by hand,
# step 6).
COPY pyproject.toml uv.lock ./
RUN env -u UV_INDEX_URL uv sync --locked --no-dev --group torch --no-install-project
COPY README.md ./
COPY app ./app
RUN env -u UV_INDEX_URL uv sync --locked --no-dev --group torch --no-editable

FROM python:3.14.4-slim@sha256:2ca02f32b4d9d893863367ce07ec1972819f476dd38d8612f2a9cb6a41cbb727 AS runtime
# A non-root user without a home or a shell (SEC-29).
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin ai-service
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1
WORKDIR /srv/ai-service
USER ai-service
EXPOSE 8000
CMD ["ai-service", "serve", "--host", "0.0.0.0", "--port", "8000"]
