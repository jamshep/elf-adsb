# Ticker renderer. Built on the Pi by `docker compose build renderer`.
FROM ghcr.io/astral-sh/uv:0.13.0-python3.12-trixie-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# The project installs editable, so render.py finds assets/ and profiles.toml
# relative to /app.
COPY profiles.toml ./
COPY assets ./assets
COPY src ./src
RUN uv sync --frozen --no-dev

EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "--factory", "ticker.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
