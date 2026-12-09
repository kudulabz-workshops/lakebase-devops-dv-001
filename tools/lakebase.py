#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["databricks-sdk>=0.40", "pg8000>=1.30", "protobuf"]
# ///
"""
lakebase.py - the one tool this repo uses to talk to its Lakebase project.
Same code runs in your VS Code terminal and in GitHub Actions.

  uv run tools/lakebase.py status                       # branches and which migrations each one has
  uv run tools/lakebase.py branch create try-1          # new branch copied from dev (seconds)
  uv run tools/lakebase.py branch create before --from production --minutes-ago 15
                                                        # time travel: production as it was 15 min ago
  uv run tools/lakebase.py branch delete try-1
  uv run tools/lakebase.py migrate try-1                # apply pending migrations/*.sql to a branch
  uv run tools/lakebase.py test try-1                   # contract + data checks against a branch
  uv run tools/lakebase.py lint                         # flag destructive SQL in migrations/
  uv run tools/lakebase.py psql dev                     # psql session on a branch (fresh 1-hour token)

  (pipelines)  ci-pr --pr N   ci-close --pr N   ci-promote --branch dev|staging|production

Who you are comes from the environment: the seat's Databricks login in VS Code, GitHub OIDC in
Actions. Nobody stores a password: each connection gets a short-lived Lakebase token.

Rules the database enforces (not this script):
  production, staging   read-only for you; only the pipeline identity can change them
  dev, pr-*, yours writable
"""
import argparse
import hashlib
import json
import os
import re
import ssl
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"
CONTRACT = ROOT / "tests" / "contract.sql"
DATA_CHECKS = ROOT / "tests" / "data_checks.sql"
DATABASE = "databricks_postgres"
OWNER_ROLE = "app_owner"
MIG_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
DESTRUCTIVE = [
    (re.compile(r"\bdrop\s+table\b", re.I), "drops a table"),
    (re.compile(r"\bdrop\s+column\b", re.I), "drops a column"),
    (re.compile(r"\bdrop\s+schema\b", re.I), "drops a schema"),
    (re.compile(r"\btruncate\b", re.I), "deletes every row (TRUNCATE)"),
    (re.compile(r"\brename\s+(column\s+)?\w+\s+to\b", re.I), "renames something the app may use"),
    (re.compile(r"\balter\s+column\s+\w+\s+(set\s+data\s+)?type\b", re.I), "changes a column type"),
    (re.compile(r"\bdelete\s+from\b(?![^;]*\bwhere\b)", re.I), "deletes rows without a WHERE"),
]


class Fail(Exception):
    pass


def log(msg=""):
    print(msg, flush=True)


def project() -> str:
    p = os.environ.get("LAKEBASE_PROJECT", "").strip()
    if not p:
        raise Fail("LAKEBASE_PROJECT is not set (it is your seat, e.g. dv-001)")
    return p


def bpath(branch: str, proj: str = None) -> str:
    return f"projects/{proj or project()}/branches/{branch}"


# ------------------------------------------------------------------ Databricks

_W = {}


def ws():
    if "w" not in _W:
        from databricks.sdk import WorkspaceClient
        _W["w"] = WorkspaceClient()
    return _W["w"]


def me() -> str:
    """The Postgres role for this identity: the application ID for a service principal."""
    if "me" not in _W:
        w = ws()
        _W["me"] = w.config.client_id or w.current_user.me().user_name
    return _W["me"]


def wait(op):
    return op.wait() if hasattr(op, "wait") else op


def get_branch(branch, proj=None):
    from databricks.sdk.errors import NotFound
    try:
        return ws().postgres.get_branch(name=bpath(branch, proj))
    except NotFound:
        return None


def list_branches(proj=None) -> list:
    out = []
    for b in ws().postgres.list_branches(parent=f"projects/{proj or project()}"):
        out.append(b.name.split("/")[-1])
    order = {"production": 0, "staging": 1, "dev": 2}
    return sorted(out, key=lambda b: (order.get(b, 3), b))


def endpoint_host(branch, proj=None, wait_s=300):
    from databricks.sdk.service import postgres as pg
    deadline = time.time() + wait_s
    while True:
        for ep in ws().postgres.list_endpoints(parent=bpath(branch, proj)):
            st = ep.status
            if st and st.endpoint_type == pg.EndpointType.ENDPOINT_TYPE_READ_WRITE and st.hosts and st.hosts.host:
                return ep, st.hosts.host
        if time.time() > deadline:
            raise Fail(f"branch {branch}: compute did not come up within {wait_s}s")
        time.sleep(2)


def connect(branch, proj=None, timeout=60):
    import pg8000.native
    ep, host = endpoint_host(branch, proj)
    token = ws().postgres.generate_database_credential(endpoint=ep.name).token
    return pg8000.native.Connection(user=me(), password=token, host=host, port=5432, database=DATABASE,
                                    ssl_context=ssl.create_default_context(), timeout=timeout)


def create_branch(name, source="dev", minutes_ago=None) -> dict:
    """Copy-on-write branch from source (optionally as it was N minutes ago). Returns timings in seconds."""
    from databricks.sdk.service import postgres as pg
    if not re.match(r"^[a-z][a-z0-9-]{0,40}$", name):
        raise Fail(f"branch name '{name}': use lowercase letters, digits and hyphens")
    if name in ("production", "staging", "dev"):
        raise Fail(f"'{name}' is a pipeline branch; pick another name")
    if get_branch(source) is None:
        raise Fail(f"source branch '{source}' does not exist")
    spec = pg.BranchSpec(source_branch=bpath(source), no_expiry=True)
    if minutes_ago:
        from google.protobuf.timestamp_pb2 import Timestamp
        ts = Timestamp()
        ts.FromSeconds(int(time.time() - float(minutes_ago) * 60))
        spec.source_branch_time = ts
    t0 = time.time()
    wait(ws().postgres.create_branch(parent=f"projects/{project()}", branch_id=name,
                                     branch=pg.Branch(spec=spec)))
    t1 = time.time()
    endpoint_host(name)
    t2 = time.time()
    return {"branch_s": round(t1 - t0, 1), "compute_s": round(t2 - t1, 1), "total_s": round(t2 - t0, 1)}


def delete_branch(name) -> bool:
    if name in ("production", "staging", "dev"):
        raise Fail(f"refusing to delete pipeline branch '{name}'")
    if get_branch(name) is None:
        return False
    wait(ws().postgres.delete_branch(name=bpath(name)))
    return True


# ------------------------------------------------------------------ SQL files

def split_sql(text: str) -> list:
    """One statement per semicolon. Comment lines are dropped. No semicolons inside strings."""
    out = []
    for chunk in text.split(";"):
        body = "\n".join(l for l in chunk.splitlines() if not l.strip().startswith("--")).strip()
        if body:
            out.append(body)
    return out


def named_blocks(path: Path) -> list:
    """[(name, sql)] from a file of blocks that start with '-- name: <name>'."""
    if not path.exists():
        return []
    blocks, name, buf = [], None, []
    for line in path.read_text().splitlines():
        m = re.match(r"^\s*--\s*name:\s*(.+?)\s*$", line)
        if m:
            if name and "".join(buf).strip():
                blocks.append((name, "\n".join(buf).strip().rstrip(";")))
            name, buf = m.group(1), []
        elif name is not None and not line.strip().startswith("--"):
            buf.append(line)
    if name and "".join(buf).strip():
        blocks.append((name, "\n".join(buf).strip().rstrip(";")))
    return blocks


def migration_files() -> list:
    """[(version, path)] sorted. Stops on a bad name or a duplicate number."""
    files, seen = [], {}
    for p in sorted(MIGRATIONS.glob("*.sql")):
        m = MIG_RE.match(p.name)
        if not m:
            raise Fail(f"migrations/{p.name}: name it NNN_short_description.sql, e.g. 002_add_loyalty_tier.sql")
        num = m.group(1)
        if num in seen:
            raise Fail(f"migrations/{p.name} and {seen[num]} share number {num}; renumber one")
        seen[num] = p.name
        files.append((p.stem, p))
    return files


def lint() -> list:
    """[(file, line_no, message)] for statements that can break the app or lose data."""
    found = []
    for _, p in migration_files():
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if line.strip().startswith("--"):
                continue
            for rx, why in DESTRUCTIVE:
                if rx.search(line):
                    found.append((f"migrations/{p.name}", i, why))
    return found


# ------------------------------------------------------------------ migrate / test

def applied_versions(conn) -> dict:
    rows = conn.run("SELECT version, coalesce(checksum, '') FROM app.schema_migrations")
    return {r[0]: r[1] for r in rows}


def migrate(branch) -> list:
    """Apply pending migrations in order, each in its own transaction. Returns the versions applied."""
    files = migration_files()
    conn = connect(branch)
    try:
        try:
            conn.run(f'SET ROLE "{OWNER_ROLE}"')
        except Exception:
            raise Fail(f"'{branch}' is read-only for {me()}. Production and staging change only through the "
                       f"pipeline after a merge; work on dev or your own branch.")
        done = applied_versions(conn)
        applied = []
        for version, path in files:
            text = path.read_text()
            digest = hashlib.sha256(text.encode()).hexdigest()[:16]
            if version in done:
                if done[version] and done[version] != digest:
                    log(f"  note: {path.name} changed after it was applied to {branch}; not re-run")
                continue
            conn.run("START TRANSACTION")
            try:
                for stmt in split_sql(text):
                    conn.run(stmt)
                conn.run("INSERT INTO app.schema_migrations (version, checksum, applied_by) VALUES (:v, :c, :u)",
                         v=version, c=digest, u=me())
                conn.run("COMMIT")
            except Exception as e:
                conn.run("ROLLBACK")
                raise Fail(f"{path.name} failed on {branch}, nothing from it was kept: {_pg_msg(e)}")
            applied.append(version)
        return applied
    finally:
        conn.close()


def _pg_msg(e) -> str:
    if e.args and isinstance(e.args[0], dict):
        return e.args[0].get("M", str(e))
    return str(e)[:300]


def run_tests(branch, conn=None) -> list:
    """[(name, ok, message)]. Contract: every query the app runs must work. Data: each must return 0."""
    own = conn is None
    conn = conn or connect(branch)
    results = []
    try:
        for name, sql in named_blocks(CONTRACT):
            try:
                conn.run(sql)
                results.append((f"app: {name}", True, "ok"))
            except Exception as e:
                results.append((f"app: {name}", False, _pg_msg(e)))
        for name, sql in named_blocks(DATA_CHECKS):
            try:
                bad = conn.run(sql)[0][0]
                results.append((f"data: {name}", bad == 0, "ok" if bad == 0 else f"{bad} bad row(s)"))
            except Exception as e:
                results.append((f"data: {name}", False, _pg_msg(e)))
    finally:
        if own:
            conn.close()
    return results


# ------------------------------------------------------------------ telemetry

def telemetry(step, status, branch=None, duration_ms=None, detail=None):
    """Best effort: one row into the workshop telemetry table. Never fails the caller."""
    tproj = os.environ.get("TELEMETRY_PROJECT", "").strip()
    if not tproj:
        return
    try:
        run_url = None
        if os.environ.get("GITHUB_RUN_ID"):
            run_url = (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
                       f"{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/{os.environ['GITHUB_RUN_ID']}")
        conn = connect("production", proj=tproj, timeout=20)
        try:
            conn.run("INSERT INTO telemetry.events (seat, step, status, duration_ms, branch, source, run_url, detail) "
                     "VALUES (:s, :st, :ss, :d, :b, :src, :u, CAST(:j AS jsonb))",
                     s=project(), st=step, ss=status, d=duration_ms, b=branch,
                     src="github-actions" if os.environ.get("GITHUB_ACTIONS") else "vscode",
                     u=run_url, j=json.dumps(detail or {}))
        finally:
            conn.close()
    except Exception as e:
        log(f"  (telemetry not sent: {str(e)[:120]})")


# ------------------------------------------------------------------ pipeline commands

def _summary(md: str, report: str = None):
    if report:
        Path(report).write_text(md)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as f:
            f.write(md + "\n")


def _gh_warn(file, line, msg):
    if os.environ.get("GITHUB_ACTIONS"):
        log(f"::warning file={file},line={line}::{msg}")


def _results_md(results) -> str:
    rows = "\n".join(f"| {'✅' if ok else '❌'} | {name} | {msg} |" for name, ok, msg in results)
    return f"| | Check | Result |\n|---|---|---|\n{rows}\n"


def ci_pr(pr: int, report: str = None) -> int:
    name, source = f"pr-{pr}", "dev"
    lines = [f"### Lakebase branch `{name}` (a full copy of `{source}`, data included)", ""]
    ok = True
    if delete_branch(name):
        log(f"deleted the old {name} so this run starts from a fresh copy")
    t = create_branch(name, source)
    log(f"branch {name} ready: branch {t['branch_s']}s, compute {t['compute_s']}s")
    telemetry("pr_branch_created", "pass", name, int(t["total_s"] * 1000), t)
    steps = [("Create branch", "ok", f"{t['branch_s']}s"), ("Start compute", "ok", f"{t['compute_s']}s")]

    try:
        warnings = lint()
    except Fail as e:            # bad file name or two migrations with the same number
        warnings, ok = [], False
        steps.append(("Migration files", f"❌ {e}", "-"))
        telemetry("pr_migrated", "fail", name, 0, {"error": str(e)[:300]})
    for f, ln, why in warnings:
        _gh_warn(f, ln, f"This migration {why}.")

    t0 = time.time()
    try:
        if not ok:
            raise Fail("skipped: fix the migration files first")
        applied = migrate(name)
        steps.append(("Migrations", ", ".join(applied) if applied else "nothing new", f"{time.time() - t0:.1f}s"))
        telemetry("pr_migrated", "pass", name, int((time.time() - t0) * 1000), {"applied": applied})
    except Fail as e:
        if ok:
            steps.append(("Migrations", f"❌ {e}", f"{time.time() - t0:.1f}s"))
            telemetry("pr_migrated", "fail", name, int((time.time() - t0) * 1000), {"error": str(e)[:300]})
        ok = False

    results = []
    if ok:
        t0 = time.time()
        results = run_tests(name)
        passed = sum(1 for _, good, _ in results if good)
        ok = passed == len(results)
        steps.append(("Tests", f"{passed}/{len(results)} passed", f"{time.time() - t0:.1f}s"))
        telemetry("pr_tested", "pass" if ok else "fail", name, int((time.time() - t0) * 1000),
                  {"passed": passed, "total": len(results),
                   "failed": [n for n, good, _ in results if not good]})

    lines += ["| Step | Result | Time |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in steps]
    if warnings:
        lines += ["", "**Heads up:** " + "; ".join(f"`{f}` line {ln} {why}" for f, ln, why in warnings)]
    if results:
        lines += ["", "<details><summary>Checks</summary>", "", _results_md(results), "</details>"]
    lines += ["", ("✅ Safe to merge. Merging promotes it: dev, then staging, then production."
                   if ok else
                   f"❌ Not safe to merge. Production is untouched. Ask Claude why, or open the app on branch `{name}`."),
              "", "_Production was not touched by this run._"]
    _summary("\n".join(lines), report)
    return 0 if ok else 1


def ci_close(pr: int) -> int:
    name = f"pr-{pr}"
    gone = delete_branch(name)
    log(f"{name}: {'deleted' if gone else 'already gone'}")
    telemetry("pr_branch_deleted", "pass", name)
    return 0


def ci_promote(branch: str) -> int:
    if branch not in ("dev", "staging", "production"):
        raise Fail("promote to dev, staging or production")
    t0 = time.time()
    lines = [f"### Promote to `{branch}`", ""]
    try:
        applied = migrate(branch)
    except Fail as e:
        telemetry(f"promote_{branch}", "fail", branch, int((time.time() - t0) * 1000), {"error": str(e)[:300]})
        _summary("\n".join(lines + [f"❌ {e}"]))
        log(f"FAILED: {e}")
        return 1
    results = run_tests(branch)
    passed = sum(1 for _, good, _ in results if good)
    ok = passed == len(results)
    ms = int((time.time() - t0) * 1000)
    telemetry(f"promote_{branch}", "pass" if ok else "fail", branch, ms,
              {"applied": applied, "passed": passed, "total": len(results)})
    lines += [f"Migrations applied: {', '.join(applied) if applied else 'nothing new'}",
              f"Checks: {passed}/{len(results)} passed in {ms / 1000:.1f}s", "", _results_md(results)]
    _summary("\n".join(lines))
    log(f"{branch}: applied {applied or 'nothing'}, checks {passed}/{len(results)}")
    return 0 if ok else 1


# ------------------------------------------------------------------ attendee commands

def cmd_status():
    log(f"project {project()}  (you are {me()})")
    for b in list_branches():
        tag = {"production": "read-only, pipeline only", "staging": "read-only, pipeline only",
               "dev": "writable"}.get(b, "writable")
        try:
            conn = connect(b)
            try:
                vers = sorted(applied_versions(conn))
            finally:
                conn.close()
            log(f"  {b:<14} {tag:<26} migrations: {', '.join(vers)}")
        except Exception as e:
            log(f"  {b:<14} {tag:<26} ({_pg_msg(e)[:80]})")


def cmd_psql(branch):
    ep, host = endpoint_host(branch)
    token = ws().postgres.generate_database_credential(endpoint=ep.name).token
    env = dict(os.environ, PGPASSWORD=token, PGSSLMODE="require")
    log(f"psql on {branch} as {me()} (token valid about 1 hour)")
    os.execvpe("psql", ["psql", "-h", host, "-U", me(), "-d", DATABASE], env)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    b = sub.add_parser("branch")
    b.add_argument("action", choices=["create", "delete"])
    b.add_argument("name")
    b.add_argument("--from", dest="source", default="dev")
    b.add_argument("--minutes-ago", type=float, help="copy the source as it was N minutes ago")
    for c in ("migrate", "test", "psql"):
        sub.add_parser(c).add_argument("branch")
    sub.add_parser("lint")
    p = sub.add_parser("ci-pr")
    p.add_argument("--pr", type=int, required=True)
    p.add_argument("--report")
    sub.add_parser("ci-close").add_argument("--pr", type=int, required=True)
    sub.add_parser("ci-promote").add_argument("--branch", required=True)
    a = ap.parse_args()

    try:
        if a.cmd == "status":
            cmd_status()
        elif a.cmd == "branch" and a.action == "create":
            t = create_branch(a.name, a.source, a.minutes_ago)
            when = f" as it was {a.minutes_ago:g} minutes ago" if a.minutes_ago else ""
            log(f"{a.name} created from {a.source}{when}: branch {t['branch_s']}s, compute {t['compute_s']}s")
            if a.source in ("production", "staging"):
                log(f"  note: copies of {a.source} keep its rules, so {a.name} is read-only for you")
            telemetry("branch_created", "pass", a.name, int(t["total_s"] * 1000), t)
        elif a.cmd == "branch":
            log(f"{a.name}: {'deleted' if delete_branch(a.name) else 'not found'}")
        elif a.cmd == "migrate":
            applied = migrate(a.branch)
            log(f"{a.branch}: applied {', '.join(applied) if applied else 'nothing (up to date)'}")
        elif a.cmd == "test":
            results = run_tests(a.branch)
            for name, ok, msg in results:
                log(f"  {'PASS' if ok else 'FAIL'}  {name}: {msg}")
            return 0 if all(ok for _, ok, _ in results) else 1
        elif a.cmd == "lint":
            found = lint()
            for f, ln, why in found:
                log(f"  {f}:{ln}  {why}")
            log("no destructive statements" if not found else f"{len(found)} warning(s)")
        elif a.cmd == "psql":
            cmd_psql(a.branch)
        elif a.cmd == "ci-pr":
            return ci_pr(a.pr, a.report)
        elif a.cmd == "ci-close":
            return ci_close(a.pr)
        elif a.cmd == "ci-promote":
            return ci_promote(a.branch)
    except Fail as e:
        log(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
