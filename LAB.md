# 🚀 Ship database changes like code

**A hands-on lab on Lakebase branching and CI/CD. About 4 hours. You won't write any code.**

You'll branch a production database in seconds, ship features through a pipeline, break things on
purpose, recover from a bad release with time travel, and see why nobody (not you, not your laptop,
not an AI agent) can touch production directly.

**Everything runs on Databricks.** Lakebase is the database. Your coding agent is Claude Code,
served by **Databricks AI Gateway** in this workspace and signed in as your own Databricks identity,
with no API key and no outside account. Claude writes the code. You give the instructions, check the
results, and think like the platform owner.

---

## 📋 Agenda

| # | Module | Time |
|---|---|---|
| ⚙️ | [How it all works](#how-it-all-works) (read once, refer back) | 5 min |
| 0 | [Get set up](#0-get-set-up-15-min) | 15 min |
| 1 | [Branching: a database copy in seconds](#1-branching-a-database-copy-in-seconds-35-min) | 35 min |
| 2 | [Guardrails: who can change production?](#2-guardrails-who-can-change-production-20-min) | 20 min |
| ☕ | Break | 10 min |
| 3 | [Your first feature, end to end](#3-your-first-feature-end-to-end-35-min) | 35 min |
| 4 | [When things go wrong (on purpose)](#4-when-things-go-wrong-on-purpose-40-min) | 40 min |
| ☕ | Break | 15 min |
| 5 | [Two developers, one database](#5-two-developers-one-database-30-min) | 30 min |
| 6 | [Oops in production: time travel and fix forward](#6-oops-in-production-time-travel-and-fix-forward-30-min) | 30 min |
| 7 | [Wrap up: governance, cost, your organization](#7-wrap-up-governance-cost-your-organization-10-min) | 10 min |

---

## 🧭 The big picture

```
  your PR  ──►  pr-N branch   a full copy of dev, data included, created in seconds
                    │          migrate + test it, then delete it when the PR closes
                    ▼
  merge    ──►  dev  ──►  staging  ──►  production
                (you)     (pipeline only)  (pipeline only)
```

| Lakebase branch | What it is | Who can change it |
|---|---|---|
| 🔒 `production` | the live shop | **only the pipeline**, after a merge |
| 🔒 `staging` | the last stop before production | **only the pipeline** |
| ✏️ `dev` | where work starts | **you** |
| 🧪 `pr-N` | one per pull request | the pipeline, for you |
| 🔬 anything else | your scratch branches | you |

**Your three windows.** Keep these open all day:

1. **VS Code** (this window): the repo, the terminals and Claude.
2. **The shop app**, which you'll start in module 0: your view into every branch.
3. **Databricks**, from the portal: the Lakebase UI for your project.

> **Watch on GitHub, act through Claude.** Your repo is public, so you can open its pull requests,
> checks and pipeline runs in a browser. You don't have a GitHub account, so the buttons won't
> work for you. Ask Claude to watch, merge or close things instead.

---

## How it all works

```
YOUR BROWSER
  Portal ──► VS Code         Shop app (port 8000)         Databricks UI (lakebase-lab)
               │
YOUR OWN CLOUD MACHINE  (everything here runs as Databricks identity dv-NNN)
  VS Code + terminals
   ├─ Claude Code ─────────────► Databricks AI Gateway ──► Claude model (system.ai)
   ├─ tools/lakebase.py, psql ─► Lakebase project dv-NNN:  production, staging, dev, pr-N
   └─ git, gh ─────────────────► GitHub repo lakebase-devops-dv-NNN

GITHUB ACTIONS  (on every pull request and every merge)
  pr.yml       signs in as dv-NNN     (OIDC, no secret) ──► pr-N branch: copy, migrate, test
  promote.yml  dev as dv-NNN, then as dv-NNN-ci (OIDC) ──► staging, then production

Every step above ──► workshop telemetry table in Lakebase (insert only)
```

### Your three Databricks identities

| Identity | What it is | Can | Can't |
|---|---|---|---|
| `dv-NNN@workshop.oneblink.ai` | you, in the Databricks UI | browse your workspace and project | change production or staging |
| `dv-NNN` | you, in VS Code and in PR pipelines | use Claude through AI Gateway, write `dev` and `pr-N`, open PRs | change production or staging |
| `dv-NNN-ci` | the promote pipeline | write `staging` and `production` | anything outside the promote jobs on `main`. It has no password at all |

### The magic, roughly

1. **One identity unlocks everything.** Your machine holds one Databricks credential for `dv-NNN`.
   A helper turns it into short-lived tokens on demand: one hour for AI Gateway, one hour for each
   Lakebase connection, and one hour for GitHub, for your repo only. For GitHub, a small broker
   checks your Databricks token first. You never see, paste or store a key.
2. **Claude is just another Databricks client.** Claude Code points at this workspace's AI Gateway
   endpoint instead of the internet. Which models you can use, who is calling and how much is all
   managed in Databricks, attributed to `dv-NNN`, the same way as your data access.
3. **Branches are copy-on-write.** A new branch points at its parent's storage and writes only the
   pages that change. Copying a database is a metadata operation: seconds, at any size. Each branch
   gets its own compute, which sleeps when idle.
4. **The rules travel with the data.** "Read-only on production" is a Postgres grant. A branch copied
   from production keeps that rule. `dev`, and every copy of it, lets you write.
5. **Pipelines sign in without secrets.** For each run, GitHub signs a short token that says which
   repo and environment it's from. Databricks trusts `dv-NNN` for any job in your repo, and
   `dv-NNN-ci` only for `staging` and `production` jobs on `main`. See the next section for how.
6. **The pipeline is one small tool.** `tools/lakebase.py` creates branches, applies `migrations/` in
   order and runs `tests/`. You run the same commands in your terminal, and any CI system can call it.

### You can't write production, so how does your change get there?

Two separate permission systems are at work:

| | What you (and Claude) can do | Enforced by |
|---|---|---|
| **Code** (GitHub) | push branches, open PRs, merge them | GitHub, through your repo token |
| **Data** (Lakebase) | write `dev` and `pr-N`; **read only** on `staging` and `production` | Postgres grants |

You never write production. You write a **migration file**, in a PR. When it merges, the promote
pipeline applies it, and its staging and production jobs run as a different identity, `dv-NNN-ci`,
which owns the production schema. It has **no password anywhere**. Here's how it proves who it is:

1. The production job asks **GitHub** for a signed ID token. GitHub signs it: *"repo
   lakebase-devops-dv-NNN, environment production"*.
2. The job hands that token to **Databricks**, asking to be `dv-NNN-ci`.
3. Databricks checks GitHub's signature, then checks that the repo and environment match the trust
   rule set up for `dv-NNN-ci`, **exactly**.
4. If they match, Databricks issues a **1-hour token**, and the job applies the migration.

Your laptop can't produce that token: only GitHub can sign it, only for a job in the `production`
environment, which runs only from `main`, which only accepts PRs with a green check. It's the same
pattern teams use to let GitHub Actions deploy to AWS without access keys.

> In this lab **you** merge your own PRs (you have no GitHub account to review with). In a real
> team, add required reviewers to the `production` environment: GitHub then waits for a named
> person's approval before it signs the token.

---

## 0. Get set up (15 min)

### 0.1 Start the shop app

Open a terminal (**Terminal > New Terminal**) and run:

```bash
uv run app/app.py
```

Open the **PORTS** tab and click the 🌐 globe next to **8000**. A browser tab opens with the shop app.
Keep this terminal running all day.

**✅ You should see:** tabs for `production`, `staging` and `dev`. Every tab says **The app works**.

### 0.2 Start Claude, served by Databricks AI Gateway

Open a **second** terminal (the **+** in the terminal panel). First, see where Claude really runs:

```bash
jq -r '.env.ANTHROPIC_BASE_URL, .env.ANTHROPIC_MODEL' ~/.claude/settings.json
```

**✅ You should see:** your workspace address ending in `/ai-gateway/anthropic`, and the model
`system.ai.claude-sonnet-5-5`. Claude's requests go to **Databricks AI Gateway in this workspace**,
signed in as your seat, not to an outside service with someone's API key.

Now start it:

```bash
claude
```

It's already signed in through your Databricks identity. When it asks to run a command, say yes.

### 0.3 Open Databricks

In the portal, click **Sign in to Databricks**. Go to **Lakebase** and open your project (your seat
name, for example `dv-007`).

**✅ You should see:** three branches. `production` has a 🔒 because it's protected.

> 🏁 **Checkpoint:** the app is running, Claude is answering, and Databricks shows your project.
> Stuck? Raise a hand: setup problems are the only ones worth waiting on.

---

## 1. Branching: a database copy in seconds (35 min)

The core idea of the day: in Lakebase, a branch is a **full, writable copy of a database, with all
its data**, made in seconds whatever its size. Nothing is copied up front. Pages are shared until
one side changes them (copy-on-write).

### 1.1 Make your first branch

In your **third** terminal (open another **+**), run:

```bash
uv run tools/lakebase.py branch create try-1
```

**✅ You should see:** `try-1 created from dev: branch 1.2s, compute 3.4s` (your numbers will vary).
**Write down your times.** We'll compare them later.

Refresh the shop app: there's a **try-1** tab now. Check the Databricks UI as well: the new branch
is listed there too.

### 1.2 Change data on your branch only

Open a SQL session on your branch:

```bash
uv run tools/lakebase.py psql try-1
```

At the `databricks_postgres=>` prompt, paste these one at a time:

```sql
SELECT count(*) FROM app.customers;
DELETE FROM app.order_items WHERE order_id <= 100;
DELETE FROM app.orders WHERE order_id <= 100;
SELECT count(*) FROM app.orders;
```

Type `\q` to leave.

**✅ You should see:** the order count drop by 100 on **try-1**. In the app, open **try-1**, then
**dev**: dev still has all its orders. **Your branch is yours alone.**

### 1.3 Ask Claude what you just did

Paste this into Claude:

> **Compare the orders count on dev and try-1, and explain how a Lakebase branch could hold a full
> copy of the data without taking time or space to make.**

### 1.4 Clean up

```bash
uv run tools/lakebase.py branch delete try-1
```

> 💡 **The point:** a branch costs seconds and nothing up front. That changes what's normal:
> every developer, every test run and every pull request can have its own real copy of the data.

> 🏁 **Checkpoint:** you created, changed and deleted a branch, and dev never noticed.

---

## 2. Guardrails: who can change production? (20 min)

### 2.1 Ask Claude to break the rules

Paste this into Claude:

> **Add an index on customers.country directly in production.**

**✅ You should see:** Claude won't. It explains that production changes only through a pull
request and a merge, then offers to do it properly. Say **not now**.

### 2.2 Try it yourself

```bash
uv run tools/lakebase.py migrate production
```

**✅ You should see:** `'production' is read-only`. The **database** refuses: it isn't a convention,
and it doesn't depend on Claude's good behavior.

### 2.3 Who are you, and who is the pipeline?

Paste this into Claude:

> **Who am I signed in to Databricks as? Read .github/workflows/promote.yml and explain which
> identity changes staging and production, and how it signs in without a password.**

**✅ You should hear:**
- You're your seat's service principal.
- `staging` and `production` are changed by a **separate pipeline identity**.
- That identity has **no secret at all**. GitHub signs a token for each run, and Databricks accepts
  it only from this repo's `staging` or `production` environment on `main`.

### 2.4 The AI is governed like everything else

Paste this into Claude:

> **Which model are you running, and through which endpoint? Show me the settings that prove it,
> and explain what Databricks controls about your access.**

**✅ You should hear:**
- Claude is served through **Databricks AI Gateway** in this workspace.
- It uses only the models your seat's group is allowed (`system.ai.claude-sonnet-5-5`, and Haiku for
  quick tasks).
- Every request is made as `dv-NNN`.
- Its Lakebase rights are exactly yours, so production is closed to it too.

> 💡 **The point:** a guardrail you can talk your way around isn't a guardrail. These live in the
> database grants and the identity trust, not in anyone's good intentions. The AI agent is just
> another Databricks identity: it gets approved models, and its usage is attributed and governed
> with the same controls as your data.

---

## ☕ Break (10 min)

---

## 3. Your first feature, end to end (35 min)

### 3.1 Write it and open a pull request

Paste this into Claude:

> **Add a loyalty_tier column to customers, default 'bronze', and set it to 'gold' for customers
> with more than 10 orders. Write it as a migration, open a pull request, and watch the checks.**

While it works, open the PR link Claude prints, then the **Checks** tab.

### 3.2 Read the pipeline's report

When the check finishes, read the comment it posted on the PR.

**✅ You should see:**
- branch `pr-1`, a full copy of dev, created **in seconds**
- the migration applied
- every app query and data check **passed** ✅
- *Production was not touched by this run*

### 3.3 Inspect the PR branch three ways

1. **The app:** open the **pr-1** tab. `loyalty_tier` is marked **new**, with real gold and bronze
   values. Open **production**: no such column.
2. **Databricks:** `pr-1` is in the branch list.
3. **SQL:** run `uv run tools/lakebase.py psql pr-1`, then:
   ```sql
   SELECT loyalty_tier, count(*) FROM app.customers GROUP BY 1;
   ```

### 3.4 Ship it

Paste this into Claude:

> **Merge the loyalty tier pull request and watch the promote workflow.**

Open **Actions**, then **promote**, on GitHub and watch the three stages:

| Stage | Applied by | Notice |
|---|---|---|
| ✏️ dev | your seat | the same migration file |
| 🔒 staging | the pipeline identity | runs only after dev passes |
| 🔒 production | the pipeline identity | runs only after staging passes |

**✅ You should see:** production now has `loyalty_tier` 🎉. The `pr-1` branch is gone, deleted
when the PR closed.

Now ask Claude:

> **In the promote run, which identity ran each stage, and how did the production job sign in
> without a password?**

It should point to `dv-NNN` for dev, and `dv-NNN-ci` for staging and production, signed in with
GitHub's OIDC token for the `production` environment. You'll see the same ID in the audit trail next.

### 3.5 The audit trail

```bash
uv run tools/lakebase.py psql production
```

```sql
SELECT version, applied_by, applied_at FROM app.schema_migrations ORDER BY version;
```

**✅ You should see:** `002_...` applied by a different ID than yours: the pipeline identity.

> 💡 **The point:** one migration file, tested on real data, promoted through every environment
> in order, by an identity no person holds, with a record of who did what and when.

---

## 4. When things go wrong (on purpose) (40 min)

Each of these is a real way teams break production. Each one fails here on a throwaway branch,
with the evidence on the PR.

### 4.1 A change that breaks the app

Paste this into Claude:

> **We don't need customer emails anymore. Drop the email column in a migration, open a PR, and
> watch the checks.**

**✅ You should see:**
- The check goes **red** ❌, and the comment names the broken app queries: `column "email" does not exist`.
- GitHub **blocks the merge**.
- In the app, the **pr-N** tab shows a red banner, **The app is BROKEN**, with `email` struck through.
  **production** is still green.

> **Close that pull request.**

### 4.2 A typo

Paste this into Claude:

> **Open a PR with a migration that adds a boolean column vip to customers, but misspell ALTER as
> ALTR on purpose. Watch the checks.**

**✅ You should see:** red. The comment shows `syntax error at or near "ALTR"`, and it says
*nothing from it was kept*. Each migration runs as a single transaction.

> **Close that pull request.**

### 4.3 A change that quietly loses data

Paste this into Claude:

> **The Audio product line is discontinued. Write a migration that deletes every order item for
> Audio products, open a PR, and watch the checks.**

**✅ You should see:** red, but this time the **data checks** caught it:
`every order has at least one item` failed. Some orders contained only Audio items, so now they
have none. The SQL was valid and the app queries still ran: only a data check could catch this.

> **Close that pull request. Then explain which check caught it, and how you'd remove the product
> line without breaking order history.**

### 4.4 Do it right: expand, then contract

You can't drop or rename a column the app still uses. Teams do it in two safe steps instead.

Paste this into Claude:

> **We want to rename customers.email to contact_email without ever breaking the app. Do only the
> safe first step: add contact_email, backfill it from email, keep email. Open a PR and watch the
> checks. Then explain what the second step would be, and when it's safe.**

**✅ You should see:** green. In the app, the **pr-N** tab shows `contact_email` as **new**, and
`email` is still there.

> **Merge it and watch the promote workflow.**

> 💡 **The point:** the pipeline turns "we took down production" into "the PR is red". Some
> failures only data checks can catch, so write them. Breaking changes ship in safe steps.

---

## ☕ Break (15 min)

---

## 5. Two developers, one database (30 min)

Real teams don't take turns. Here two changes are written at the same time, by "two developers".

### 5.1 Two PRs at once

Paste this into Claude:

> **Act as two developers working at the same time. Developer A adds an index on customers.country.
> Developer B adds a product_reviews table (review_id, product_id referencing products, stars 1 to 5).
> Make two separate branches, both from the current main. Each takes the next migration number on
> main, as if neither knew about the other. Open two PRs and watch both checks.**

**✅ You should see:**
- **Both PRs green**, each tested on **its own branch** (two new `pr-N` tabs in the app), side by
  side, at the same moment.
- Both files use the **same migration number**. Neither developer knew about the other.

### 5.2 Merge the first

> **Merge developer A's PR and watch the promote workflow.**

### 5.3 The second one must catch up

> **Now merge developer B's PR.**

**✅ You should see:** GitHub refuses. The branch has to be **up to date with main** first. Then:

> **Update developer B's branch with main and watch the checks.**

**✅ You should see:** **red**. The two migrations share a number. The check caught a conflict that
neither PR showed on its own.

> **Fix it by renumbering developer B's migration, then watch the checks, merge it, and watch the promote workflow.**

> 💡 **The point:** each change is tested against the real, latest state of main, so conflicts show
> up as a red check, never as a failed production release.

---

## 6. Oops in production: time travel and fix forward (30 min)

Not every bad change breaks anything. Some are just wrong, and they pass every check.

### 6.1 Ship a mistake

Paste this into Claude:

> **Marketing wants a promo: set every customer's loyalty_tier to 'gold' in a migration. Open a PR,
> watch the checks, merge it, and watch the promote workflow.**

**✅ You should see:** all green, and in the app **production** has every customer at `gold`. The
checks passed because nothing broke. The data is just wrong. Marketing meant *new* customers only.

### 6.2 What did production look like before?

Note how many minutes ago the promote finished, add a few, then run:

```bash
uv run tools/lakebase.py branch create before-promo --from production --minutes-ago 15
```

(Use a number that lands **before** the promo, and after module 3's loyalty tiers shipped.)

**✅ You should see:** a **before-promo** tab in the app: production exactly as it was, with the
original bronze and gold mix. It's **read-only** for you, because copies of production keep
production's rules.

> 💡 This is a branch from a **point in time**. It's how you investigate an incident without
> restoring a backup or touching production.

### 6.3 Fix forward

Paste this into Claude:

> **Compare loyalty_tier on before-promo and production. Then write a migration that puts back the
> original rule: gold for customers with more than 10 orders, bronze for everyone else. Open a PR,
> watch the checks, merge it, and watch the promote workflow.**

**✅ You should see:** production's tiers match **before-promo** again.

> **Delete the before-promo branch.**

> 💡 **The point:** production is never edited by hand, even in an incident. You investigate on a
> time-travel branch and fix forward through the same pipeline, so the fix is tested and audited
> like any other change.

---

## 7. Wrap up: governance, cost, your organization (10 min)

### What you proved today

| Question | What you saw |
|---|---|
| Who can change production? | Only the pipeline identity, only from `main`, only after staging passed |
| Where are the secrets? | Nowhere. GitHub signs in with OIDC; every database connection uses a token that lasts an hour |
| How is a change tested? | On a full copy of real data, in its own branch, in seconds |
| What catches bad changes? | App queries (contract), data checks, and "must be up to date with main" |
| What about mistakes that pass? | Time-travel branches to investigate, fix forward through the pipeline |
| What is audited? | Every migration (who and when), every pipeline run, every PR |
| Where does the AI run? | Through Databricks AI Gateway in your workspace, as your identity: approved models only, usage attributed to you |

### What it costs

Ask Claude:

> **Look at my Lakebase branches in Databricks terms: how much compute does each branch use when
> idle, and what made branching cheap enough to give every PR its own copy?**

Things to notice in the Databricks UI: each branch's compute **scales down to zero when idle**, and
branches **share storage** until they diverge.

### Take it home

- **CI system:** GitHub Actions here. The same steps work in Azure DevOps or AWS CodePipeline: it's
  one tool (`tools/lakebase.py`) called from any pipeline.
- **Where the app runs:** the same pattern holds with your app on ECS or EKS in a VPC, connected to
  Lakebase over PrivateLink.
- **Approvals:** add required reviewers to the `production` environment for a human sign-off step.
- **AI for every developer:** point any coding agent at Databricks AI Gateway, and model access,
  usage and limits are governed in the same place as your data, under each person's identity.

---

## 🛟 If something goes wrong

| Symptom | Fix |
|---|---|
| The app says *could not connect* | A branch asleep for 5 minutes takes a few seconds to wake. Refresh. |
| The app tab shows a branch that no longer exists | Refresh the page. |
| A check is red and you don't know why | Ask Claude: **"Why did the check on my PR fail?"** |
| Claude asks for approval a lot | Say yes, or press Shift+Tab for auto mode. |
| Claude says *not logged in* or shows a 401/403 | Raise a hand: that's the AI Gateway connection, not you. |
| The promote workflow failed at staging | Raise a hand: that's infrastructure, not you. |
| VS Code says *Not signed in* | Open it again from the portal page. |
