# syntax=docker/dockerfile:1
# One image for the API, the worker and the migrations; the command chooses which.
#
#   docker build -t codesearch .
#   docker build -t codesearch:slim --build-arg MODELS=false .
#   docker build -t codesearch:gpu --build-arg TORCH=cu126 .

FROM python:3.13-slim AS base
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app


# The dependencies, without the project. Rebuilt only when the lock file changes.
FROM base AS deps

# true:  with the libraries that run the embedding and reranking models
#        (PyTorch, CPU build: the image is about 2.3 GB).
# false: without them (about 0.7 GB). Search then works only with the model-free
#        embedder the tests use: for CI and for trying the stack, not for use.
ARG MODELS=true

# cpu:   PyTorch built for the processor, which is what the lock file gives Linux.
# cu126: the same version built for NVIDIA cards, with the CUDA libraries it
#        needs. For a host with such a card and the NVIDIA container toolkit;
#        see docker-compose.gpu.yml.
ARG TORCH=cpu

RUN --mount=from=ghcr.io/astral-sh/uv:0.10.6,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project \
        $([ "$MODELS" = "true" ] || echo "--no-group models") \
    && if [ "$MODELS" = "true" ] && [ "$TORCH" != "cpu" ]; then \
        version=$(/app/.venv/bin/python -c \
            "from importlib.metadata import version; print(version('torch').split('+')[0])") \
        && uv pip install --python /app/.venv/bin/python --reinstall-package torch \
            "torch==${version}" --index-url "https://download.pytorch.org/whl/${TORCH}"; \
    fi


# The project itself, as a wheel.
FROM base AS wheel
COPY pyproject.toml README.md ./
COPY src ./src
RUN --mount=from=ghcr.io/astral-sh/uv:0.10.6,source=/uv,target=/bin/uv \
    uv build --wheel --out-dir /dist


FROM base

# git: repositories are cloned and fetched, and their history read, at run time.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# /data/repos holds the cloned repositories and /data/models the downloaded
# model weights. Mount a volume on each: both are slow to get back.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data/repos /data/models \
    && chown -R app:app /data

# Two layers on purpose: the dependencies are large and change rarely, the
# project is small and changes with every commit. A new version of the code
# adds a few hundred kilobytes to what a host has to pull, not the whole image.
COPY --from=deps /app/.venv /app/.venv
RUN --mount=from=ghcr.io/astral-sh/uv:0.10.6,source=/uv,target=/bin/uv \
    --mount=from=wheel,source=/dist,target=/dist \
    uv pip install --python /app/.venv/bin/python --no-deps /dist/*.whl

COPY alembic.ini ./
COPY migrations ./migrations

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    CODESEARCH_REPOS_DIR=/data/repos \
    HF_HOME=/data/models

USER app
EXPOSE 8000
CMD ["uvicorn", "codesearch.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
