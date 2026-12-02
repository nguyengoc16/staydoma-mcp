# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca AS builder

ENV UV_LINK_MODE=copy \
    UV_PYTHON=python3.13

ARG TARGETARCH

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project --no-editable --extra mcp

COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --extra mcp

RUN case "${TARGETARCH}" in \
        amd64) library_arch="x86_64" ;; \
        arm64) library_arch="aarch64" ;; \
        *) echo "Unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && mkdir /runtime-libs \
    && for library in \
        libbz2.so.1.0 \
        libgcc_s.so.1 \
        liblzma.so.5 \
        libuuid.so.1 \
        libz.so.1; do \
        cp -L "/lib/${library_arch}-linux-gnu/${library}" \
            "/runtime-libs/${library}"; \
    done

FROM python:3.13-slim-bookworm AS debug

RUN groupadd --system appuser \
    && useradd \
        --system \
        --gid appuser \
        --home-dir /home/appuser \
        --create-home \
        --shell /usr/sbin/nologin \
        appuser

WORKDIR /app

COPY --from=builder --chown=appuser:appuser /app/.venv/ /app/.venv/

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER appuser

EXPOSE 8002

CMD ["/app/.venv/bin/python", "-m", "staydoma_mcp"]

FROM gcr.io/distroless/base-debian12:nonroot@sha256:63f52bd27b6aa6555f5d56500b70d7bb0afe51c654905be88a2c1cf967a77b1a AS runtime

WORKDIR /app

COPY --from=builder /usr/local/lib/libpython3.13.so.1.0 /usr/local/lib/libpython3.13.so.1.0
COPY --from=builder /usr/local/lib/python3.13/ /usr/local/lib/python3.13/
COPY --from=builder /usr/local/bin/python3.13 /usr/local/bin/python3.13
COPY --from=builder /runtime-libs/ /usr/local/lib/
COPY --from=builder --chown=nonroot:nonroot /app/.venv/ /app/.venv/

ENV PATH="/app/.venv/bin:/usr/local/bin" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LD_LIBRARY_PATH="/usr/local/lib"

EXPOSE 8002

CMD ["/app/.venv/bin/python", "-m", "staydoma_mcp"]
