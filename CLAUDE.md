# Working in this repo

This repo is a workshop on shipping database changes through CI/CD with Lakebase branches.
The database is Postgres (Lakebase). The shop schema lives in the `app` schema:
customers, products, orders, order_items, and app.schema_migrations (managed by the tool).

## Rules

- Change the schema ONLY with a new file in `migrations/`, numbered after the highest one:
  `migrations/002_add_loyalty_tier.sql`, `003_...`. Never edit a migration that is already merged.
- One SQL statement per semicolon. No semicolons inside strings or comments. Qualify tables with `app.`.
- Prefer additive changes (new columns with defaults, new tables). If a change drops or renames
  something, say so clearly in the PR description: it will break the app queries in tests/contract.sql.
- If the app gains a query, add it to `tests/contract.sql` as a `-- name:` block.
- You cannot change `production` or `staging` from here; the database refuses. Do not try to work around it.
  Changes reach them only through a merge to main and the promote workflow.

## Workflow for a change

1. `git checkout -b <short-name>`
2. Write the migration (and contract or data checks if relevant).
3. Optional dry run on a scratch branch:
   `uv run tools/lakebase.py branch create try-<name>` then `migrate try-<name>` and `test try-<name>`,
   then `branch delete try-<name>`.
4. Commit, `git push -u origin <short-name>`, then `gh pr create --fill` (or with a clear title and body).
5. Watch it: `gh pr checks --watch --interval 30`. The pr workflow comments the result on the PR.
6. Merge only when asked: `gh pr merge --squash --delete-branch`. Then `gh run watch --interval 30` shows promotion.

GitHub API budget: every seat in this workshop shares one GitHub quota. Always pass `--interval 30`
(or more) to `gh pr checks --watch` and `gh run watch`, never poll in a tight loop, and prefer one
`gh pr view` / `gh run view` over repeated calls.

Useful: `uv run tools/lakebase.py status`, `uv run tools/lakebase.py psql dev`, `uv run app/app.py`.
