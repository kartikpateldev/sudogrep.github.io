#!/usr/bin/env python3
"""
Google Search Console sync + analysis for sudogrep.in.

Pulls Search Analytics data through the official Search Console API using a
Google Cloud service account, stores raw snapshots under .gsc-data/ (git-ignored,
never published), and writes an actionable report to .gsc-data/report.md.

Setup: see docs/search-console-setup.md

Usage:
  python3 scripts/gsc_sync.py                 # fetch fresh data + write report
  python3 scripts/gsc_sync.py --report-only   # re-analyse the latest snapshot
  python3 scripts/gsc_sync.py --list-sites    # check which properties the key can see

Environment (or .env):
  GSC_CREDENTIALS  path to the service-account JSON key
                   (default: .secrets/gsc-service-account.json)
  GSC_PROPERTY     Search Console property, e.g. "sc-domain:sudogrep.in"
                   or "https://sudogrep.in/" (default: https://sudogrep.in/)

Notes on data quality (handled below, never papered over):
  * Search Console data lags ~2-3 days; the window ends 3 days ago.
  * Site totals come from an un-dimensioned query. Query-level rows omit
    anonymized queries, so they never add up to the totals; we do not try to.
  * The API returns at most 25,000 rows per request; we paginate.
  * Rate limits / transient errors are retried with exponential backoff.
"""

import argparse
import datetime as dt
import json
import os
import sys
import time
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, ".gsc-data")
API_BASE = "https://www.googleapis.com/webmasters/v3"
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
ROW_LIMIT = 25000
DATA_LAG_DAYS = 3


# --------------------------------------------------------------------------- config

def load_env():
    """Read KEY=VALUE pairs from .env without overriding the real environment."""
    path = os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def get_session(credentials_path):
    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
    except ImportError:
        sys.exit(
            "Missing dependencies. Run:\n"
            "  python3 -m venv .venv && .venv/bin/pip install -r scripts/requirements-gsc.txt\n"
            "then run this script with .venv/bin/python"
        )
    if not os.path.exists(credentials_path):
        sys.exit(f"Service-account key not found at {credentials_path}. See docs/search-console-setup.md")
    creds = service_account.Credentials.from_service_account_file(credentials_path, scopes=SCOPES)
    return AuthorizedSession(creds)


# --------------------------------------------------------------------------- API

def api_call(session, method, url, body=None, retries=5):
    delay = 2
    for attempt in range(retries):
        resp = session.request(method, url, json=body, timeout=60)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
            print(f"  API {resp.status_code}, retrying in {delay}s...", file=sys.stderr)
            time.sleep(delay)
            delay *= 2
            continue
        if resp.status_code == 403:
            sys.exit(
                "Search Console returned 403. The service account has no access to this property.\n"
                "Add its client_email as a user in Search Console (Settings -> Users and permissions),\n"
                "and check GSC_PROPERTY matches the property exactly (see --list-sites)."
            )
        sys.exit(f"Search Console API error {resp.status_code}: {resp.text[:500]}")


def list_sites(session):
    return api_call(session, "GET", f"{API_BASE}/sites").get("siteEntry", [])


def query(session, prop, start, end, dimensions, search_type="web"):
    """Run a Search Analytics query, paginating until all rows are fetched."""
    url = f"{API_BASE}/sites/{quote(prop, safe='')}/searchAnalytics/query"
    rows, start_row = [], 0
    while True:
        body = {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": dimensions,
            "type": search_type,
            "rowLimit": ROW_LIMIT,
            "startRow": start_row,
        }
        batch = api_call(session, "POST", url, body).get("rows", [])
        rows.extend(batch)
        if len(batch) < ROW_LIMIT:
            break
        start_row += ROW_LIMIT
    return [
        {
            **{d: r["keys"][i] for i, d in enumerate(dimensions)},
            "clicks": r.get("clicks", 0),
            "impressions": r.get("impressions", 0),
            "ctr": r.get("ctr", 0.0),
            "position": r.get("position", 0.0),
        }
        for r in rows
    ]


# --------------------------------------------------------------------------- periods

def periods(today=None):
    end = (today or dt.date.today()) - dt.timedelta(days=DATA_LAG_DAYS)

    def window(days, offset=0):
        e = end - dt.timedelta(days=offset)
        return (e - dt.timedelta(days=days - 1), e)

    return {
        "last_7": window(7), "prev_7": window(7, 7),
        "last_28": window(28), "prev_28": window(28, 28),
        "last_90": window(90), "prev_90": window(90, 90),
    }


def fetch(session, prop):
    p = periods()
    snapshot = {
        "property": prop,
        "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
        "periods": {k: [a.isoformat(), b.isoformat()] for k, (a, b) in p.items()},
        "totals": {},
        "data": {},
    }
    print(f"Fetching Search Console data for {prop}")
    for name, (start, end) in p.items():
        rows = query(session, prop, start, end, [])
        snapshot["totals"][name] = rows[0] if rows else {"clicks": 0, "impressions": 0, "ctr": 0.0, "position": 0.0}

    # Detailed breakdowns for the 28-day comparison
    for name in ("last_28", "prev_28"):
        start, end = p[name]
        for dims in (["page"], ["query"], ["page", "query"], ["country"], ["device"]):
            key = f"{name}:{'+'.join(dims)}"
            print(f"  {key}")
            snapshot["data"][key] = query(session, prop, start, end, dims)

    # Daily trend for the last 16 months (API retention limit)
    end = p["last_7"][1]
    start = end - dt.timedelta(days=480)
    print("  daily trend (16 months)")
    snapshot["data"]["daily"] = query(session, prop, start, end, ["date"])
    snapshot["data"]["search_appearance"] = query(session, prop, *p["last_28"], ["searchAppearance"])
    return snapshot


# --------------------------------------------------------------------------- analysis

def pct(new, old):
    if not old:
        return "n/a" if not new else "new"
    return f"{(new - old) / old * 100:+.1f}%"


def fmt_row(r):
    return f"{r['clicks']:,} clicks · {r['impressions']:,} impr · CTR {r['ctr'] * 100:.2f}% · pos {r['position']:.1f}"


def index_by(rows, *keys):
    return {tuple(r[k] for k in keys): r for r in rows}


def analyse(snap):
    T, D = snap["totals"], snap["data"]
    out = [
        f"# Search Console report — {snap['property']}",
        "",
        f"Fetched {snap['fetched_at']}. Data ends {snap['periods']['last_7'][1]} "
        f"(Search Console lags ~{DATA_LAG_DAYS} days).",
        "",
        "## Totals",
        "",
        "| Period | Clicks | Impressions | CTR | Avg position | vs previous |",
        "|---|---|---|---|---|---|",
    ]
    for cur, prev, label in (("last_7", "prev_7", "Last 7 days"), ("last_28", "prev_28", "Last 28 days"), ("last_90", "prev_90", "Last 3 months")):
        a, b = T[cur], T[prev]
        out.append(
            f"| {label} | {a['clicks']:,} | {a['impressions']:,} | {a['ctr'] * 100:.2f}% | {a['position']:.1f} | "
            f"clicks {pct(a['clicks'], b['clicks'])}, impr {pct(a['impressions'], b['impressions'])} |"
        )

    pages = D.get("last_28:page", [])
    pages_prev = index_by(D.get("prev_28:page", []), "page")
    queries = D.get("last_28:query", [])
    queries_prev = index_by(D.get("prev_28:query", []), "query")

    total_q_clicks = sum(r["clicks"] for r in queries)
    if T["last_28"]["clicks"]:
        hidden = 1 - total_q_clicks / T["last_28"]["clicks"]
        out += ["", f"_Anonymized/unreported queries account for ~{max(hidden, 0) * 100:.0f}% of clicks in the last 28 days; "
                "query tables below cover only reported queries._"]

    def table(title, rows, cols, note=""):
        out.extend(["", f"## {title}", ""])
        if note:
            out.extend([note, ""])
        if not rows:
            out.append("_None found in this period._")
            return
        out.append("| " + " | ".join(c[0] for c in cols) + " |")
        out.append("|" + "---|" * len(cols))
        for r in rows:
            out.append("| " + " | ".join(str(c[1](r)) for c in cols) + " |")

    short = lambda u: u.replace("https://sudogrep.in", "") or "/"
    std = [("Clicks", lambda r: r["clicks"]), ("Impr", lambda r: r["impressions"]),
           ("CTR", lambda r: f"{r['ctr'] * 100:.1f}%"), ("Pos", lambda r: f"{r['position']:.1f}")]

    table("Top pages (28 days)", sorted(pages, key=lambda r: -r["clicks"])[:15],
          [("Page", lambda r: short(r["page"]))] + std)

    table("Top queries (28 days)", sorted(queries, key=lambda r: -r["clicks"])[:20],
          [("Query", lambda r: r["query"])] + std)

    low_ctr = [r for r in pages if r["impressions"] >= 100 and r["position"] <= 10 and r["ctr"] < 0.02]
    table("High impressions, low CTR (title/description candidates)",
          sorted(low_ctr, key=lambda r: -r["impressions"])[:15],
          [("Page", lambda r: short(r["page"]))] + std,
          "Pages on page one (avg position ≤ 10) with ≥100 impressions but CTR under 2%.")

    striking = [r for r in D.get("last_28:page+query", []) if 5 <= r["position"] <= 20 and r["impressions"] >= 20]
    table("Striking distance: queries at positions 5–20",
          sorted(striking, key=lambda r: -r["impressions"])[:25],
          [("Query", lambda r: r["query"]), ("Page", lambda r: short(r["page"]))] + std,
          "Content and internal-link improvements here have the best odds of moving into the top results.")

    def deltas(cur_rows, prev_idx, key, metric):
        res = []
        for r in cur_rows:
            old = prev_idx.get((r[key],), {}).get(metric, 0)
            res.append({**r, "delta": r[metric] - old, "old": old})
        seen = {r[key] for r in cur_rows}
        for k, r in prev_idx.items():
            if k[0] not in seen:
                res.append({key: k[0], "clicks": 0, "impressions": 0, "ctr": 0, "position": 0,
                            "delta": -r[metric], "old": r[metric]})
        return res

    qd = deltas(queries, queries_prev, "query", "impressions")
    dcols = lambda key: [(key.title(), lambda r: short(r[key]) if key == "page" else r[key]),
                         ("Before", lambda r: r["old"]), ("Now", lambda r: r["old"] + r["delta"]), ("Change", lambda r: f"{r['delta']:+,}")]
    table("Queries gaining impressions (28d vs previous 28d)",
          sorted([r for r in qd if r["delta"] > 0], key=lambda r: -r["delta"])[:15], dcols("query"))
    table("Queries losing impressions", sorted([r for r in qd if r["delta"] < 0], key=lambda r: r["delta"])[:15], dcols("query"))

    pd_ = deltas(pages, pages_prev, "page", "clicks")
    table("Pages losing clicks", sorted([r for r in pd_ if r["delta"] < 0], key=lambda r: r["delta"])[:15], dcols("page"))

    table("Devices (28 days)", sorted(D.get("last_28:device", []), key=lambda r: -r["clicks"]),
          [("Device", lambda r: r["device"])] + std)
    table("Top countries (28 days)", sorted(D.get("last_28:country", []), key=lambda r: -r["clicks"])[:10],
          [("Country", lambda r: r["country"].upper())] + std)
    table("Search appearance (28 days)", D.get("search_appearance", []),
          [("Type", lambda r: r["searchAppearance"])] + std)

    daily = D.get("daily", [])
    if daily:
        months = {}
        for r in daily:
            m = r["date"][:7]
            agg = months.setdefault(m, {"clicks": 0, "impressions": 0})
            agg["clicks"] += r["clicks"]
            agg["impressions"] += r["impressions"]
        table("Monthly trend", [{"month": m, **v} for m, v in sorted(months.items())],
              [("Month", lambda r: r["month"]), ("Clicks", lambda r: r["clicks"]), ("Impressions", lambda r: r["impressions"])],
              "The latest month is partial.")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- main

def latest_snapshot_path():
    if not os.path.isdir(DATA_DIR):
        return None
    snaps = sorted(f for f in os.listdir(DATA_DIR) if f.startswith("snapshot-") and f.endswith(".json"))
    return os.path.join(DATA_DIR, snaps[-1]) if snaps else None


def main():
    load_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report-only", action="store_true", help="analyse the latest saved snapshot without calling the API")
    ap.add_argument("--list-sites", action="store_true", help="list properties the service account can access")
    ap.add_argument("--property", default=os.environ.get("GSC_PROPERTY", "https://sudogrep.in/"))
    ap.add_argument("--credentials", default=os.environ.get("GSC_CREDENTIALS", os.path.join(ROOT, ".secrets", "gsc-service-account.json")))
    args = ap.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)

    if args.report_only:
        path = latest_snapshot_path()
        if not path:
            sys.exit("No snapshot found in .gsc-data/. Run without --report-only first.")
        with open(path, encoding="utf-8") as f:
            snap = json.load(f)
    else:
        session = get_session(args.credentials)
        if args.list_sites:
            for s in list_sites(session):
                print(f"{s['siteUrl']}  ({s['permissionLevel']})")
            return
        snap = fetch(session, args.property)
        path = os.path.join(DATA_DIR, f"snapshot-{dt.date.today().isoformat()}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=1)
        print(f"Saved snapshot: {os.path.relpath(path, ROOT)}")

    report_path = os.path.join(DATA_DIR, "report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(analyse(snap))
    print(f"Report written: {os.path.relpath(report_path, ROOT)}")


if __name__ == "__main__":
    main()
