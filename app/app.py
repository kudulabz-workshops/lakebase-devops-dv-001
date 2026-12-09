#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["databricks-sdk>=0.40", "pg8000>=1.30", "protobuf"]
# ///
"""
The shop app: a small web page over your Lakebase project. Pick a branch at the top and see
what the app sees on it: is it healthy, how its schema differs from production, which
migrations it has, and the data.

  uv run app/app.py              # then open the link it prints (VS Code also offers it in Ports)

It runs the exact queries in tests/contract.sql, the same ones the pipeline checks on every PR.
"""
import html
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import lakebase as L  # noqa: E402

PORT = int(os.environ.get("APP_PORT", "8000"))
e = html.escape


# ------------------------------------------------------------------ data

def columns(conn) -> dict:
    out = {}
    for t, c, typ in conn.run(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'app' AND table_name <> 'schema_migrations' "
            "ORDER BY table_name, ordinal_position"):
        out.setdefault(t, []).append((c, typ))
    return out


def gather(branch: str) -> dict:
    d = {"branch": branch, "error": None}
    try:
        conn = L.connect(branch)
    except Exception as ex:
        d["error"] = f"Could not connect to {branch}: {L._pg_msg(ex)}"
        return d
    try:
        d["health"] = []
        d["results"] = {}
        for name, sql in L.named_blocks(L.CONTRACT):
            try:
                rows = conn.run(sql)
                d["health"].append((name, True, f"{len(rows)} row(s)"))
                d["results"][name] = (rows, [c["name"] for c in conn.columns or []])
            except Exception as ex:
                d["health"].append((name, False, L._pg_msg(ex)))
        d["cols"] = columns(conn)
        try:
            d["migrations"] = conn.run("SELECT version, applied_by, applied_at FROM app.schema_migrations ORDER BY version")
        except Exception as ex:
            d["migrations"] = []
            d["mig_error"] = L._pg_msg(ex)
        try:
            rows = conn.run("SELECT * FROM app.customers ORDER BY customer_id LIMIT 8")
            d["customers"] = (rows, [c["name"] for c in conn.columns])
        except Exception as ex:
            d["customers"] = None
            d["cust_error"] = L._pg_msg(ex)
    finally:
        conn.close()
    if branch != "production":
        try:
            pconn = L.connect("production")
            try:
                d["prod_cols"] = columns(pconn)
                d["prod_migrations"] = {r[0] for r in pconn.run("SELECT version FROM app.schema_migrations")}
            finally:
                pconn.close()
        except Exception:
            d["prod_cols"], d["prod_migrations"] = None, set()
    b = L.get_branch(branch)
    st = getattr(b, "status", None)
    src = getattr(st, "source_branch", None) or getattr(getattr(b, "spec", None), "source_branch", None)
    d["source"] = src.split("/")[-1] if src else None
    return d


# ------------------------------------------------------------------ page

CSS = """
*{box-sizing:border-box}body{margin:0;font:14px/1.45 -apple-system,Segoe UI,Roboto,sans-serif;background:#f4f5f9;color:#1b2340}
header{background:#1b2340;color:#fff;padding:14px 24px;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
header h1{font-size:18px;margin:0}header .who{opacity:.7;font-size:12px}
nav{padding:12px 24px;display:flex;gap:8px;flex-wrap:wrap;background:#fff;border-bottom:1px solid #dde1ea}
nav a{padding:6px 12px;border-radius:16px;text-decoration:none;color:#1b2340;border:1px solid #cbd1e0;font-weight:500}
nav a.on{background:#3d7be0;border-color:#3d7be0;color:#fff}nav .lock{font-size:11px;opacity:.75}
main{padding:20px 24px;display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px}
.card{background:#fff;border:1px solid #dde1ea;border-radius:10px;padding:16px}.card h2{font-size:14px;margin:0 0 10px;color:#545e7a;text-transform:uppercase;letter-spacing:.04em}
.wide{grid-column:1/-1}.banner{padding:14px 18px;border-radius:10px;font-size:16px;font-weight:600}
.ok{background:#e5f6ec;color:#17663a}.bad{background:#fde8e8;color:#9b1c1c}
ul{margin:0;padding-left:0;list-style:none}li{padding:5px 0;border-bottom:1px solid #f0f1f5}
.pill{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;margin-left:6px;font-weight:600}
.new{background:#e5f6ec;color:#17663a}.gone{background:#fde8e8;color:#9b1c1c;text-decoration:line-through}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:5px 8px;border-bottom:1px solid #eef0f4}
th{color:#545e7a;font-weight:600}td.newc,th.newc{background:#f0fbf4}.muted{color:#8a92a8}.err{color:#9b1c1c;font-family:ui-monospace,monospace;font-size:12px}
.bar{background:#3d7be0;height:10px;border-radius:5px}
"""


def page(branches, d) -> str:
    b = d["branch"]
    tabs = "".join(
        f'<a class="{"on" if x == b else ""}" href="?b={e(x)}">{e(x)}'
        f'{" <span class=lock>read-only</span>" if x in ("production", "staging") else ""}</a>' for x in branches)
    head = (f"<header><h1>Shop on Lakebase</h1><span>project <b>{e(L.project())}</b></span>"
            f"<span class=who>signed in as {e(L.me())}</span></header><nav>{tabs}</nav>")
    if d.get("error"):
        return _wrap(head + f'<main><div class="card wide"><div class="banner bad">{e(d["error"])}</div>'
                     f'<p class=muted>A branch that was asleep takes a few seconds to wake up. Refresh.</p></div></main>')

    fails = [h for h in d["health"] if not h[1]]
    banner = (f'<div class="banner ok">The app works on <b>{e(b)}</b>: all {len(d["health"])} app queries pass.</div>'
              if not fails else
              f'<div class="banner bad">The app is BROKEN on <b>{e(b)}</b>: {len(fails)} of {len(d["health"])} '
              f'app queries fail.{" Production is fine: check the production tab." if b != "production" else ""}</div>')
    src = f'<p class=muted>Branch <b>{e(b)}</b>' + (f' was copied from <b>{e(d["source"])}</b>.' if d.get("source") else ".") + "</p>"

    health = "".join(
        f'<li>{"✅" if ok else "❌"} {e(name)} <span class={"muted" if ok else "err"}>{e(msg)}</span></li>'
        for name, ok, msg in d["health"])

    prod = d.get("prod_cols")
    schema = []
    new_cols = set()
    for t in sorted(set(d["cols"]) | set(prod or {})):
        mine = [c for c, _ in d["cols"].get(t, [])]
        theirs = [c for c, _ in (prod or {}).get(t, [])] if prod is not None else mine
        items = []
        for c in mine:
            if prod is not None and c not in theirs:
                new_cols.add((t, c))
                items.append(f'{e(c)}<span class="pill new">new</span>')
            else:
                items.append(e(c))
        for c in theirs:
            if c not in mine:
                items.append(f'<span class="pill gone">{e(c)}</span> <span class=muted>missing here</span>')
        label = "" if t in d["cols"] else ' <span class="pill gone">table missing</span>'
        schema.append(f"<li><b>{e(t)}</b>{label}: {', '.join(items)}</li>")
    schema_note = ("<p class=muted>Compared with production. Green = only on this branch, red = gone from this branch.</p>"
                   if b != "production" else "<p class=muted>This is production.</p>")

    pm = d.get("prod_migrations", set())
    not_prod = '<span class="pill new">not in production yet</span>'
    migs = "".join(
        f'<li><b>{e(v)}</b>{not_prod if b != "production" and v not in pm else ""}'
        f' <span class=muted>by {e(str(by))[:24]}, {e(str(at))[:16]}</span></li>' for v, by, at in d["migrations"])
    if d.get("mig_error"):
        migs = f'<li class=err>{e(d["mig_error"])}</li>'

    if d.get("customers"):
        rows, cols = d["customers"]
        th = "".join(f'<th class="{"newc" if ("customers", c) in new_cols else ""}">{e(c)}</th>' for c in cols)
        trs = "".join("<tr>" + "".join(
            f'<td class="{"newc" if ("customers", cols[i]) in new_cols else ""}">{e("" if v is None else str(v))[:28]}</td>'
            for i, v in enumerate(r)) + "</tr>" for r in rows)
        cust = f"<table><tr>{th}</tr>{trs}</table>"
    else:
        cust = f'<p class=err>{e(d.get("cust_error", "no data"))}</p>'

    rev = d["results"].get("revenue by country")
    if rev and rev[0]:
        top = max(float(r[2] or 0) for r in rev[0]) or 1
        bars = "".join(
            f'<tr><td>{e(str(r[0]))}</td><td style="width:60%"><div class=bar style="width:{float(r[2] or 0) / top * 100:.0f}%"></div></td>'
            f'<td>${float(r[2] or 0):,.0f}</td></tr>' for r in rev[0][:8])
        revenue = f"<table>{bars}</table>"
    else:
        revenue = "<p class=err>This query fails on this branch (see App health).</p>"

    body = (f'<main><div class="card wide">{banner}{src}</div>'
            f'<div class=card><h2>App health</h2><ul>{health}</ul></div>'
            f'<div class=card><h2>Schema</h2>{schema_note}<ul>{"".join(schema)}</ul></div>'
            f'<div class=card><h2>Migrations on this branch</h2><ul>{migs}</ul></div>'
            f'<div class=card><h2>Revenue by country</h2>{revenue}</div>'
            f'<div class="card wide"><h2>Customers (first 8)</h2>{cust}</div></main>')
    return _wrap(head + body)


def _wrap(inner):
    return (f"<!doctype html><html><head><meta charset=utf-8><title>Shop on Lakebase</title>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'><style>{CSS}</style></head>"
            f"<body>{inner}</body></html>")


# ------------------------------------------------------------------ server

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path.rstrip("/").endswith("favicon.ico"):
            self.send_response(404)
            self.end_headers()
            return
        try:
            branches = L.list_branches()
            want = parse_qs(u.query).get("b", ["dev"])[0]
            branch = want if want in branches else ("dev" if "dev" in branches else branches[0])
            out = page(branches, gather(branch)).encode()
            code = 200
        except Exception as ex:
            out = _wrap(f'<main><div class="card wide"><div class="banner bad">{e(str(ex))}</div></div></main>').encode()
            code = 500
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[app] {time.strftime('%H:%M:%S')} {self.command} {self.path}\n")


def main():
    L.project()
    threading.Thread(target=L.telemetry, args=("app_started", "pass"), daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    proxy = os.environ.get("VSCODE_PROXY_URI", "")
    print(f"Shop app for {L.project()} on port {PORT}.")
    if proxy:
        print(f"Open: {proxy.replace('{{port}}', str(PORT))}")
    print(f"In VS Code: open the PORTS tab and click the globe next to {PORT}, "
          f"or add /proxy/{PORT}/ to this VS Code address.  Ctrl+C stops it.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
