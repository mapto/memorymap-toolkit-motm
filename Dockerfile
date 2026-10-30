FROM python:3.11-slim-bookworm AS build

# Install Python and build tools 
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libxml2-dev libxslt1-dev \
    libpq-dev \
    gdal-bin \
    libgdal-dev \
    && rm -rf /var/lib/apt/lists/*

# Install uv (pinned version)
COPY --from=ghcr.io/astral-sh/uv:0.12.21 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

# The venv lives outside /app so the dev bind mount (.:/app) cannot hide it.
# --seed keeps pip available for the debugger bootstrap in docker-compose.debug.yml.
RUN uv venv --seed /opt/venv

# Install locked app dependencies (the project itself is not packaged)
WORKDIR /app
COPY pyproject.toml uv.lock /app/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --inexact



FROM python:3.11-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    libxml2 libxslt1.1 \
    # trixie libgdal36 libgeos-c1t64 libproj25 \
    libgdal32 libgeos-c1v5 libproj25 \
    gettext \
    gosu \
    && rm -rf /var/lib/apt/lists/*

# Virtualenv from the build stage (same base image, so the interpreter path matches)
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
    
# App setup
WORKDIR /app
COPY . /app

# Create folders
RUN useradd -u 5678 -ms /bin/bash appuser \
    && mkdir -p /app/static /app/locale /app/media /app/logs /app/backups \
    && chmod 0755 /app/entrypoint.sh \
    && chown -R appuser:appuser /app

# Copy secret settings
RUN cp memorymap_toolkit/settings/secret_settings_template.py memorymap_toolkit/settings/secret_settings.py \
    && chown appuser:appuser memorymap_toolkit/settings/secret_settings.py

USER root

ENTRYPOINT ["/app/entrypoint.sh"]

# Start command
CMD ["python3", "manage.py", "runserver", "0.0.0.0:8000"]
