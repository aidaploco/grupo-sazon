FROM python:3.13-slim

# Pinned, not :latest: an unpinned tool image makes the build unreproducible.
# Matches the uv used locally and in CI. Bump deliberately.
COPY --from=ghcr.io/astral-sh/uv:0.7.21 /uv /uvx /bin/

WORKDIR /app

# The voice worker is the same image plus the `voice` extra: --build-arg EXTRAS="--extra voice".
ARG EXTRAS=""

# Dependencies first, so editing source does not reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project $EXTRAS

COPY src/ ./src/
RUN uv sync --frozen --no-dev $EXTRAS

ENV PATH="/app/.venv/bin:$PATH"

# Run unprivileged. /app stays root-owned and read-only to the process.
RUN useradd --system --uid 10001 --no-create-home sazon
USER sazon

CMD ["python", "-m", "sazon_screening.console"]
