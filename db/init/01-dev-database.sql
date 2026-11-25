-- One Postgres container, two databases. POSTGRES_DB (compose.yaml) creates sazon_prod, the one
-- the Docker stack and its web UI use. This adds sazon_dev for everything else: the console, the
-- API run natively, the evals and your own experiments. Runs only when the data volume is new.
CREATE DATABASE sazon_dev OWNER sazon;
