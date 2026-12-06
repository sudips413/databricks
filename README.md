# databricks

A Databricks Asset Bundle (`dlt_medallion`) for a bronze → silver → gold Lakeflow Declarative Pipeline (DLT), deployed by GitHub Actions.

## Repository layout

```
.github/workflows/
  ci.yml                  # Runs on PRs into dev/main: lint, validate, preflight
  cd.yml                  # Runs on push to dev/main: preflight, deploy, run
dlt_medallion/
  databricks.yml          # Bundle definition: variables and dev/prod targets
  pyproject.toml          # Python project and ruff config
  resources/
    dlt_medallion_etl.pipeline.yml   # The pipeline (serverless, Unity Catalog)
    sample_job.job.yml               # Daily job that refreshes the pipeline
  src/dlt_medallion_etl/
    transformations/      # One dataset per file; all files here are loaded by the pipeline
    explorations/         # Ad-hoc notebooks, not deployed as pipeline code
  scripts/preflight.sh    # Pre-deploy checks for a target
  tests/smoke_test.py     # Post-deploy data quality checks
```

## Environments

| Target | Branch | Mode        | Catalog.schema     | Source path                         |
|--------|--------|-------------|--------------------|-------------------------------------|
| `dev`  | `dev`  | development | `workspace.dev`    | `/Volumes/workspace/dev/raw/orders` |
| `prod` | `main` | production  | `workspace.prod`   | `/Volumes/workspace/prod/raw/orders`|

- **dev** prefixes deployed resources with `[dev <user>]` and pauses schedules.
- **prod** deploys a single copy under `/Workspace/Users/datanatureai@gmail.com/.bundle/...`.

The pipeline gets `source_path` through its configuration. Pipeline code must read it from there, never hardcode `dev`/`prod` names. CI fails if it finds one.

## Prerequisites

1. A Unity Catalog catalog and schema for each target (`workspace.dev`, `workspace.prod`).
2. A volume holding raw JSON at the target's `source_path`.
3. [Databricks CLI](https://docs.databricks.com/dev-tools/cli/install.html) for local work.

## Local development

```bash
cd dlt_medallion

# Authenticate once
databricks auth login --host https://dbc-1914f9de-2ef5.cloud.databricks.com

# Check the bundle resolves
databricks bundle validate -t dev

# Run the same checks CI runs before deploying
bash scripts/preflight.sh dev

# Deploy and run the pipeline
databricks bundle deploy -t dev
databricks bundle run dlt_medallion_etl -t dev

# Refresh a single table
databricks bundle run dlt_medallion_etl -t dev --refresh sample_trips_dlt_medallion
```

Lint the way CI does:

```bash
pip install ruff
ruff check --ignore F821 dlt_medallion/src dlt_medallion/tests   # F821: `spark` is injected at runtime
```

## CI/CD

### CI (`ci.yml`): pull requests into `dev` or `main`

1. **lint**: ruff, a syntax check, and a check for hardcoded `dev`/`uat`/`prod` names in `src/`.
2. **validate**: `databricks bundle validate` for both `dev` and `prod`.
3. **preflight**: `scripts/preflight.sh` against `dev` for PRs into `dev`, or `prod` for PRs into `main`. Skipped for PRs from forks, which don't get secrets.

### CD (`cd.yml`): push to `dev` or `main`

1. **preflight**: runs before any approval gate, so a bad target fails early.
2. **deploy**: `bundle deploy`, then `bundle run dlt_medallion_etl`. It runs in the GitHub environment named after the target (`dev` or `prod`).

Typical flow: feature branch → PR into `dev` → merge (deploys to dev) → PR `dev` → `main` → merge (deploys to prod).

### Preflight checks (`scripts/preflight.sh <target>`)

- The bundle validates, and the pipeline resolves a catalog, schema and `source_path`.
- `prod` doesn't resolve to any `dev`-looking catalog, schema or path.
- The catalog, schema and source volume path exist and the token can read them.

### Required GitHub configuration

Add these as **repository** secrets (Settings → Secrets and variables → Actions → *Repository secrets*):

| Secret             | Value                                              |
|--------------------|----------------------------------------------------|
| `DATABRICKS_HOST`  | `https://dbc-1914f9de-2ef5.cloud.databricks.com`   |
| `DATABRICKS_TOKEN` | A PAT or service principal token for the workspace |

They must be repository secrets, not environment secrets. The `preflight` and `validate` jobs don't declare a GitHub environment, so they can't see environment secrets. If a run fails with `default auth: cannot configure default credentials`, the secrets are missing or empty.

To require approval before production deploys, add required reviewers to the `prod` environment (Settings → Environments → `prod`).

## Post-deploy smoke test

`tests/smoke_test.py` runs SQL checks against the deployed tables through a SQL warehouse:

- `bronze_orders`, `silver_orders` and `gold_daily_revenue` aren't empty.
- Silver has no more rows than bronze, no null IDs, no non-positive amounts and no duplicate `order_id`.
- Gold revenue reconciles with the silver amount total.

```bash
pip install databricks-sdk
python dlt_medallion/tests/smoke_test.py --catalog workspace --schema dev --warehouse-id <warehouse-id>
```

It uses `DATABRICKS_HOST`/`DATABRICKS_TOKEN` or `DATABRICKS_CONFIG_PROFILE` for auth, and exits non-zero if any check fails.

> **Note:** `transformations/` still contains the template sample tables (`sample_trips_*`, `sample_zones_*`). The smoke test expects the orders tables above, so it fails until the bronze/silver/gold orders transformations are added.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `default auth: cannot configure default credentials` | Set `DATABRICKS_HOST`/`DATABRICKS_TOKEN` as repository secrets (see above). |
| `catalog/schema ... does not exist, or the token cannot see it` | Create it, or grant `USE CATALOG`/`USE SCHEMA` to the token's identity. |
| `source path ... is missing or not readable` | Create the volume and upload raw files to the target's `source_path`. |
| Ruff fails on rules you didn't enable | CI installs the latest ruff. Pin a version in `ci.yml` or set `[tool.ruff.lint] select` in `pyproject.toml`. |
