# Feature Flag Service

Internal feature-flag platform in Python: gradual rollouts without deploys,
with a kill switch for incidents. Built with FastAPI, SQLAlchemy and Alembic;
SQLite for local dev, PostgreSQL in Docker/CI.

## What it demonstrates

- **Deterministic percentage rollout** — a subject's bucket is
  `sha256(flag:environment:subject) % 10000`, so the same subject always gets
  the same answer and raising the percentage never removes anyone already in.
- **Explicit decision order**, returned as `reason` on every evaluation:
  archived → kill switch → subject override → first matching targeting rule →
  rollout → default off. No guessing why a flag resolved the way it did.
- **Targeting rules** over caller attributes (`eq`, `neq`, `in`, `not_in`,
  `gt/gte/lt/lte`, `contains`) with type-safe matching: a wrong-typed
  attribute simply doesn't match instead of raising or coercing (`1 != true`).
- **Per-environment flags** (`dev`/`staging`/`prod`): same key, independent
  rollout per environment, enforced by a unique constraint.
- **Optimistic locking** — every mutation bumps `version`; `PATCH` accepts
  `expected_version` and returns `409` on conflict instead of silently
  overwriting a teammate's change.
- **Audit trail** — every mutation is recorded with actor (`X-Actor` header)
  and the exact change payload.
- **Stale-flag detection** — evaluations update `last_evaluated_at` /
  `evaluation_count`; `GET /flags/stale?days=30` lists cleanup candidates.
- **Soft delete** — archiving evaluates to `false` and keeps history;
  unarchive restores it.
- **Write protection** — set `ADMIN_API_KEY` and writes require `X-API-Key`
  (constant-time compare); reads/evaluation stay open for SDKs. Unset means
  open writes, for local dev only.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head          # SQLite by default
python -m scripts.seed        # optional demo flag
uvicorn app.main:app --reload # http://localhost:8000/docs
```

Or with PostgreSQL:

```bash
docker compose up --build     # API on :8008, Postgres on :5438
```

## Example

```bash
curl -X POST localhost:8000/flags -H 'Content-Type: application/json' \
  -d '{"key":"new-checkout","environment":"prod","rollout_percentage":10}'

curl -X POST localhost:8000/flags/new-checkout/rules \
  -H 'Content-Type: application/json' \
  -d '{"priority":10,"attribute":"plan","operator":"eq","value":"premium","result":true}'

curl -X POST localhost:8000/evaluate -H 'Content-Type: application/json' \
  -d '{"key":"new-checkout","subject_id":"user-42","attributes":{"plan":"premium"}}'
# {"key":"new-checkout","environment":"prod","value":true,"reason":"rule",...}
```

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/flags` | create flag (409 on duplicate key+environment) |
| GET | `/flags` | list, filter by `environment`/`search`, paginated |
| GET | `/flags/stale?days=30` | flags not evaluated recently |
| GET/PATCH/DELETE | `/flags/{key}?environment=prod` | read / update (optimistic lock) / archive |
| POST | `/flags/{key}/unarchive` | restore archived flag |
| POST/DELETE | `/flags/{key}/rules[/{id}]` | targeting rules |
| PUT/DELETE | `/flags/{key}/overrides[/{subject_id}]` | per-subject overrides (upsert) |
| GET | `/flags/{key}/audit` | mutation history |
| POST | `/evaluate`, `/evaluate/batch` | evaluate one / up to 100 flags |
| GET | `/health`, `/ready` | liveness / DB readiness |

## Tests

```bash
pytest -q        # SQLite suite; PostgreSQL test runs when TEST_DATABASE_URL is set
ruff check app tests scripts
```

CI (GitHub Actions) runs ruff, applies Alembic migrations against a real
PostgreSQL 16 service and runs the full suite including the Postgres test.

## Limitations (honest)

- Boolean flags only — no multivariate/string variations yet.
- Evaluation hits the database on every call and writes the usage counters;
  a production SDK would poll/stream flag state and evaluate locally, with
  counters aggregated asynchronously.
- No user accounts/RBAC: a single shared admin API key guards writes, and
  `X-Actor` is self-declared for the audit trail.
- Rule attributes are untyped JSON; there is no schema registry for them.
- Rollout bucketing is per flag+environment+subject; there is no shared
  "bucketing key" across flags for consistent experiment layers.
