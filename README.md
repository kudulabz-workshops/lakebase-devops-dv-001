# Shop on Lakebase: database changes through CI/CD

> **Doing the lab? Start with [LAB.md](LAB.md).** It has the steps and the exact prompts for Claude.

Your own Lakebase project, a small online shop app, and a pipeline that treats database changes
like code: every pull request gets its own database branch, and only the pipeline can change
production.

## What you have

| Lakebase branch | What it is | Who can change it |
|---|---|---|
| `production` | the live shop, with real-looking data | only the pipeline, after a merge |
| `staging` | last stop before production | only the pipeline |
| `dev` | where work starts | you |
| `pr-N` | created for every pull request, deleted when it closes | the pipeline (as you) |

## How a change moves

1. Add a migration: `migrations/002_something.sql`. Claude can write it for you.
2. Open a pull request. The **pr** workflow copies `dev` to a new branch `pr-N` in seconds,
   applies the migration there, runs the app's queries and data checks, and comments the result.
3. Merge it. The **promote** workflow applies it to `dev`, then `staging`, then `production`,
   checking each one. A red PR cannot merge.

## Try it

```bash
uv run app/app.py                         # the shop app: switch branches at the top
uv run tools/lakebase.py status           # every branch and the migrations it has
uv run tools/lakebase.py migrate production   # try it: refused, production is pipeline-only
```

Ask Claude: *"Add a loyalty_tier column to customers with a migration, and open a pull request."*

## Files

| Path | What |
|---|---|
| `migrations/` | schema changes, applied in number order, each once per branch |
| `tests/contract.sql` | every query the app runs; must keep working |
| `tests/data_checks.sql` | queries that must return 0 bad rows |
| `tools/lakebase.py` | branch, migrate, test, status (used by you and by the pipeline) |
| `app/app.py` | the shop app |
| `.github/workflows/` | `pr.yml` (branch per PR), `promote.yml` (dev, staging, production) |
