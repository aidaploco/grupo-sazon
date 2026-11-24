# Grupo Sazón — Driver Screening Agent

A chat agent that screens delivery-driver applicants, plus a small recruiter tool.
Status: under construction (M1). See `PLAN.md` for the build plan and `docs/` for the design.

## Development

```sh
uv sync                                  # Python is pinned in .python-version
docker compose up -d db                  # Postgres on localhost:5434
cp .env.example .env
uv run pytest tests/unit                 # fast, no services
uv run pytest                            # everything (store tests start their own Postgres, need Docker)
uv run ruff format --check . && uv run ruff check .
uv run pyright
```

A full README (architecture, decisions, sample conversations) lands in M4 and M10.
