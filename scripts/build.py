#!/usr/bin/env python3
"""Build the Quantum-Safe List from feed.json.

Usage:
  python3 scripts/build.py                 # validate, update data/, README.md, CHANGELOG.md, build _site/
  python3 scripts/build.py --fetch-rss     # same, and refresh "Latest from Cyber Kendra" from the RSS feed
  python3 scripts/build.py --check         # validate feed.json only (used on pull requests)

Standard library only. Python 3.9+.
"""
import csv
import datetime as dt
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)
NOW = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
NOW_ISO = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")

STATUSES = ["on", "optin", "partial", "announced", "reported", "none", "unknown"]
STATUS = {
    "on":        {"label": "Protected", "short": "Protected", "emoji": "🟢", "color": "#1a7f37", "group": "safe", "long": "Post-quantum protection is on for everyone, no setting to change."},
    "optin":     {"label": "Off by default", "short": "Off by default", "emoji": "🟡", "color": "#0969da", "group": "partly", "long": "Supported, but you or your admin must switch it on or upgrade."},
    "partial":   {"label": "Partly", "short": "Partly", "emoji": "🟡", "color": "#9a6700", "group": "partly", "long": "Only some products, platforms or connections are protected."},
    "announced": {"label": "Planned", "short": "Planned", "emoji": "🔵", "color": "#8250df", "group": "planned", "long": "Officially announced, not available yet."},
    "reported":  {"label": "Unconfirmed", "short": "Unconfirmed", "emoji": "⚪", "color": "#bc4c00", "group": "notyet", "long": "Claimed by press or others, not confirmed by the company."},
    "none":      {"label": "Not yet", "short": "Not yet", "emoji": "⚪", "color": "#cf222e", "group": "notyet", "long": "Still classical cryptography, no public plan found."},
    "unknown":   {"label": "Unknown", "short": "Unknown", "emoji": "⚪", "color": "#6e7781", "group": "notyet", "long": "Nothing published either way."},
}
GROUPS = [("safe", "Protected"), ("partly", "Partly"), ("planned", "Planned"), ("notyet", "Not yet or unknown")]
PARTS = [("transport", "Connections", "Key exchange that protects data in transit (TLS, SSH, VPN, messages)."),
         ("auth", "Signatures", "Logins, signatures and keys that prove who you are talking to."),
         ("certs", "Certificates", "Post-quantum website or device certificates.")]
PART_NAME = {k: n for k, n, _ in PARTS}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
RESERVED = {"guide", "category", "page", "feed", "embed", "attachment"}
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
PDATE_RE = re.compile(r"^(\d{4}(-\d{2}(-\d{2})?)?)?$")
FDATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
APP_KEYS = {"slug", "name", "vendor", "category", "website", "summary", "steps", "action_needed", "min_version", "confidence",
            "lead", "verified", "logo_url", "internal_notes", "transport", "auth", "certs", "sources", "change_note"}
PART_KEYS = {"status", "algorithm", "since", "announced", "target", "scope", "notes"}
SRC_KEYS = {"title", "url", "publisher", "date", "first_party"}

e = lambda s: html.escape(str(s if s is not None else ""), quote=True)


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, data, indent=1):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False)
        f.write("\n")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


# ---------------------------------------------------------------- validation
def validate(feed):
    err = []
    if not isinstance(feed, dict):
        return ["feed.json is not a JSON object"]
    if feed.get("format") != "ck-quantum-safe-feed":
        err.append("format must be 'ck-quantum-safe-feed'")
    if feed.get("schema_version") != 1:
        err.append("schema_version must be 1")
    dv = feed.get("dataset_version")
    if not isinstance(dv, str) or not 1 <= len(dv) <= 64:
        err.append("dataset_version must be text, 1-64 characters")
    extra = set(feed) - {"$schema", "format", "schema_version", "dataset_version", "generated_at", "source", "apps", "removed"}
    if extra:
        err.append(f"unknown top-level keys: {sorted(extra)}")
    apps = feed.get("apps")
    if not isinstance(apps, list) or len(apps) > 1000:
        return err + ["apps must be a list of at most 1000 records"]
    seen = set()
    for i, a in enumerate(apps):
        where = f"apps[{i}] ({a.get('slug', '?') if isinstance(a, dict) else '?'})"
        if not isinstance(a, dict):
            err.append(f"{where}: not an object")
            continue
        for k in ("slug", "name", "category", "summary", "transport", "auth", "verified"):
            if k not in a:
                err.append(f"{where}: missing '{k}'")
        bad = set(a) - APP_KEYS
        if bad:
            err.append(f"{where}: unknown keys {sorted(bad)} (the plugin rejects them; put extras in data/extras.json)")
        s = a.get("slug", "")
        if not isinstance(s, str) or not SLUG_RE.match(s) or len(s) > 80 or s in RESERVED:
            err.append(f"{where}: bad slug")
        if s in seen:
            err.append(f"{where}: duplicate slug")
        seen.add(s)
        c = a.get("category", "")
        if not isinstance(c, str) or not SLUG_RE.match(c):
            err.append(f"{where}: bad category")
        if not FDATE_RE.match(str(a.get("verified", ""))):
            err.append(f"{where}: verified must be YYYY-MM-DD")
        if a.get("confidence", "") not in ("high", "medium", "low", ""):
            err.append(f"{where}: confidence must be high, medium, low or empty")
        if a.get("lead", "") not in ("transport", "auth", "certs", ""):
            err.append(f"{where}: lead must be transport, auth, certs or empty")
        if "action_needed" in a and not isinstance(a["action_needed"], bool):
            err.append(f"{where}: action_needed must be true or false")
        for k, mx in (("name", 300), ("vendor", 300), ("summary", 4000), ("steps", 4000), ("min_version", 300), ("internal_notes", 4000), ("change_note", 300)):
            if k in a and (not isinstance(a[k], str) or len(a[k]) > mx):
                err.append(f"{where}: {k} must be text up to {mx} characters")
        for p in ("transport", "auth", "certs"):
            if p not in a:
                continue
            part = a[p]
            if not isinstance(part, dict) or part.get("status") not in STATUSES:
                err.append(f"{where}.{p}: status must be one of {STATUSES}")
                continue
            bad = set(part) - PART_KEYS
            if bad:
                err.append(f"{where}.{p}: unknown keys {sorted(bad)}")
            for k in ("since", "announced"):
                if not PDATE_RE.match(str(part.get(k, ""))):
                    err.append(f"{where}.{p}.{k}: use YYYY, YYYY-MM or YYYY-MM-DD")
        for j, src in enumerate(a.get("sources", []) or []):
            if not isinstance(src, dict) or not re.match(r"^https?://", str(src.get("url", ""))):
                err.append(f"{where}.sources[{j}]: url must start with http(s)://")
                continue
            if set(src) - SRC_KEYS:
                err.append(f"{where}.sources[{j}]: unknown keys {sorted(set(src) - SRC_KEYS)}")
            if not PDATE_RE.match(str(src.get("date", ""))):
                err.append(f"{where}.sources[{j}].date: use YYYY, YYYY-MM or YYYY-MM-DD")
    for r in feed.get("removed", []) or []:
        if not isinstance(r, str) or not SLUG_RE.match(r):
            err.append(f"removed: bad slug {r!r}")
    return err


# ---------------------------------------------------------------- helpers
def fmt_date(s):
    s = str(s or "")
    m = re.match(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", s)
    if not m:
        return s
    y, mo, d = m.groups()
    if d:
        return f"{MONTHS[int(mo) - 1]} {int(d)}, {y}"
    if mo:
        return f"{MONTHS[int(mo) - 1]} {y}"
    return y


def lead_of(a):
    if a.get("lead"):
        return a["lead"]
    return "auth" if a.get("category") == "crypto" else "transport"


def status_of(a, part):
    return (a.get(part) or {}).get("status", "unknown")


def headline(a):
    return status_of(a, lead_of(a))


def group_letter(name):
    m = re.search(r"[A-Za-z0-9]", name)
    ch = m.group(0).upper() if m else "#"
    return ch if "A" <= ch <= "Z" else "0-9"


def target_key(t):
    """Rough sort key for plan dates like 'Q2 2027', 'early Feb 2027', '2028'."""
    t = (t or "").lower()
    y = re.search(r"(20\d\d)", t)
    year = int(y.group(1)) if y else 9999
    month = 12
    q = re.search(r"q([1-4])", t)
    if q:
        month = int(q.group(1)) * 3
    else:
        for i, m in enumerate(MONTHS):
            if m.lower() in t:
                month = i + 1
                break
        else:
            if "early" in t:
                month = 3
            elif "mid" in t:
                month = 6
    return (year, month)


def app_hash(feed):
    blob = json.dumps({"apps": feed["apps"], "removed": feed.get("removed", [])}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- RSS
def fetch_rss(cfg, cache):
    posts = []
    for url in cfg.get("rss_feeds", []):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "quantum-safe-list-builder/1.0 (+GitHub Actions)",
                                                      "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"})
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read(3_000_000)
            root = ET.fromstring(raw)
            for it in root.iter("item"):
                title = (it.findtext("title") or "").strip()
                link = (it.findtext("link") or "").strip()
                if not title or not link.startswith("https://"):
                    continue
                cats = [c.text or "" for c in it.findall("category")]
                pub = it.findtext("pubDate") or ""
                try:
                    d = dt.datetime.strptime(pub[:25].strip(), "%a, %d %b %Y %H:%M:%S").strftime("%Y-%m-%d")
                except ValueError:
                    d = ""
                posts.append({"title": title, "url": link, "date": d, "categories": cats})
        except Exception as ex:  # keep the old list if the site is unreachable
            print(f"RSS: could not read {url}: {ex}", file=sys.stderr)
    if not posts:
        return cache
    kw = [k.lower() for k in cfg.get("rss_keywords", [])]
    for p in posts:
        text = (p["title"] + " " + " ".join(p["categories"])).lower()
        p["pq"] = any(k in text for k in kw)
    uniq, seen = [], set()
    for p in posts:
        if p["url"] not in seen:
            seen.add(p["url"])
            uniq.append(p)
    if uniq[:30] == (cache or {}).get("posts"):
        return cache  # same posts: keep the file unchanged so no empty commit is made
    return {"fetched_at": NOW_ISO, "posts": uniq[:30]}


# ---------------------------------------------------------------- data update
def update_state(feed, state, changes):
    """Diff feed against the last build, log changes, bump dataset_version when the data changed."""
    h = app_hash(feed)
    first = not state
    new_apps = {a["slug"]: {"name": a["name"], "transport": status_of(a, "transport"), "auth": status_of(a, "auth"),
                            "certs": status_of(a, "certs"), "verified": a["verified"]} for a in feed["apps"]}
    if first:
        changes.insert(0, {"date": NOW_ISO, "type": "launch", "count": len(new_apps)})
    elif state.get("hash") != h:
        old = state.get("apps", {})
        for slug, n in new_apps.items():
            o = old.get(slug)
            if not o:
                changes.insert(0, {"date": NOW_ISO, "type": "added", "slug": slug, "name": n["name"]})
                continue
            for p in ("transport", "auth", "certs"):
                if o.get(p) != n[p]:
                    changes.insert(0, {"date": NOW_ISO, "type": "status", "slug": slug, "name": n["name"],
                                       "part": p, "from": o.get(p), "to": n[p]})
        for slug, o in old.items():
            if slug not in new_apps:
                changes.insert(0, {"date": NOW_ISO, "type": "removed", "slug": slug, "name": o.get("name", slug)})
        # the plugin skips a feed whose dataset_version it has already processed
        feed["dataset_version"] = NOW.strftime("%Y-%m-%d.%H%M")
        feed["generated_at"] = NOW_ISO
    del changes[1000:]
    changed = first or state.get("hash") != h
    return {"hash": h, "built_at": NOW_ISO if changed else state.get("built_at", NOW_ISO), "dataset_version": feed["dataset_version"],
            "data_changed_at": NOW_ISO if (first or state.get("hash") != h) else state.get("data_changed_at", NOW_ISO),
            "apps": new_apps}


# ---------------------------------------------------------------- context
class Ctx:
    def __init__(self, cfg, feed, extras, state, changes, posts):
        self.cfg, self.feed, self.extras, self.state, self.changes, self.posts = cfg, feed, extras, state, changes, posts
        repo = os.environ.get("GITHUB_REPOSITORY") or cfg.get("repo") or "OWNER/REPO"
        self.repo = repo
        owner, name = (repo.split("/", 1) + ["REPO"])[:2]
        self.repo_url = f"https://github.com/{repo}"
        self.site_url = cfg.get("site_url") or f"https://{owner.lower()}.github.io/{name}/"
        self.raw_feed = f"https://raw.githubusercontent.com/{repo}/main/feed.json"
        self.apps = sorted(feed["apps"], key=lambda a: (group_letter(a["name"]) != "0-9", a["name"].lower()))
        self.n = len(self.apps)
        self.counts = {s: sum(1 for a in self.apps if headline(a) == s) for s in STATUSES}
        self.changed_at = fmt_date(state.get("data_changed_at", NOW_ISO)[:10])

    def utm(self, url, content=""):
        u = self.cfg.get("utm")
        if not u:
            return url
        q = u + (f"&utm_content={urllib.parse.quote(content)}" if content else "")
        return url + ("&" if "?" in url else "?") + q

    def ck_url(self, slug, content="entry"):
        return self.utm(self.cfg["ck_app_url"].format(slug=slug), content)

    def cat_name(self, c):
        return self.cfg.get("categories", {}).get(c, c.replace("-", " ").title())

    def upcoming(self):
        out = []
        for a in self.apps:
            for p, name, _ in PARTS:
                part = a.get(p) or {}
                if part.get("status") == "announced" and part.get("target"):
                    out.append({"app": a, "part": p, "target": part["target"], "key": target_key(part["target"])})
        return sorted(out, key=lambda x: (x["key"], x["app"]["name"].lower()))


# ---------------------------------------------------------------- README
def build_readme(c):
    L = []
    cfg = c.cfg
    hub = c.utm(cfg["ck_hub"], "readme-hub")
    L.append(f"# 🔐 Is it quantum-safe? The A–Z post-quantum status list\n")
    L.append(f"[![Entries](https://img.shields.io/badge/entries-{c.n}-0969da)]({c.site_url}) "
             f"[![Data changed](https://img.shields.io/badge/data%20changed-{urllib.parse.quote(c.changed_at.replace(',', ''))}-1a7f37)](CHANGELOG.md) "
             f"[![Data: CC BY 4.0](https://img.shields.io/badge/data-CC%20BY%204.0-lightgrey)](LICENSE-DATA) "
             f"[![By Cyber Kendra](https://img.shields.io/badge/by-Cyber%20Kendra-111)]({c.utm(cfg['publisher_url'], 'readme-badge')})\n")
    L.append(f"Which apps, services and vendors already protect you with **post-quantum cryptography**? This list tracks "
             f"**{c.n} products A–Z** across three parts (connections, signatures, certificates), with first-party sources "
             f"and the date each entry was last checked.\n")
    L.append(f"**🔎 [Search and filter the list]({c.site_url})** · **📰 [Full breakdowns on Cyber Kendra]({hub})** · "
             f"**🗓️ [What changed]({c.site_url}changes.html)** · **📦 [JSON feed](feed.json)** · **📄 [CSV]({c.site_url}pq-status.csv)**\n")
    on, opt = c.counts["on"], c.counts["optin"] + c.counts["partial"]
    L.append(f"> **At a glance:** {on} of {c.n} protect you by default today, {opt} offer it partly or as an opt-in, "
             f"{c.counts['announced']} have announced plans, and {c.counts['none'] + c.counts['unknown'] + c.counts['reported']} "
             f"have no confirmed post-quantum protection yet. Data last changed {c.changed_at}.\n")
    posts = latest_posts(c, 4)
    if posts:
        L.append("## 📰 From Cyber Kendra\n")
        for p in posts:
            L.append(f"- **[{p['title']}]({c.utm(p['url'], 'readme-top')})**" + (f" · {fmt_date(p['date'])}" if p.get("date") else ""))
        L.append(f"\n[More post-quantum coverage on Cyber Kendra →]({c.utm(cfg['ck_hub'], 'readme-top-all')})\n")
    L.append("## How to read this list\n")
    L.append("| Status | Meaning |\n|---|---|")
    for s in STATUSES:
        L.append(f"| {STATUS[s]['emoji']} **{STATUS[s]['label']}** | {STATUS[s]['long']} |")
    L.append("\n**Connections** = key exchange protecting data in transit (the part that stops *harvest now, decrypt later*). "
             "**Signatures** = logins, keys and code signing. **Certificates** = post-quantum website certificates. "
             "The headline verdict uses the part that matters most for that product.\n")
    letters = []
    groups = {}
    for a in c.apps:
        groups.setdefault(group_letter(a["name"]), []).append(a)
    order = ["0-9"] + [chr(i) for i in range(65, 91)]
    L.append("## A–Z\n")
    L.append(" · ".join(f"[{g}](#{g.lower()})" if g in groups else g for g in order) + "\n")
    for g in order:
        if g not in groups:
            continue
        L.append(f"### {g}\n")
        L.append("| Name | Status | Covers | Category | Checked | Details |")
        L.append("|---|---|---|---|---|---|")
        for a in groups[g]:
            hs = headline(a)
            src = (a.get("sources") or [{}])[0].get("url", "")
            details = f"[Read on Cyber Kendra]({c.ck_url(a['slug'], 'readme')})" + (f" · [Source]({src})" if src else "")
            name = f"**{a['name'].replace('|', '/')}**"
            L.append(f"| {name} | {STATUS[hs]['emoji']} {STATUS[hs]['label']} | {PART_NAME[lead_of(a)]} | {c.cat_name(a['category'])} | {fmt_date(a['verified'])} | {details} |")
        L.append("")
    up = c.upcoming()
    if up:
        L.append("## 🗓️ What's coming\n")
        L.append("| When | Who | What |\n|---|---|---|")
        for u in up[:25]:
            L.append(f"| {u['target']} | [{u['app']['name']}]({c.ck_url(u['app']['slug'], 'readme-coming')}) | Post-quantum {PART_NAME[u['part']].lower()} |")
        L.append("")
    rec = [x for x in c.changes if x["type"] != "launch"][:10]
    if rec:
        L.append("## 🔄 Recently changed\n")
        for x in rec:
            L.append(f"- {fmt_date(x['date'][:10])}: {change_text(x)}")
        L.append(f"\nFull history: [CHANGELOG.md](CHANGELOG.md)\n")
    posts = latest_posts(c, 4)
    more = [r for r in cfg.get("further_reading", []) if r["url"] not in {p["url"] for p in posts}]
    if more:
        L.append("## 📚 Explainers\n")
        for r in more:
            L.append(f"- [{r['title']}]({c.utm(r['url'], 'readme-explainer')})")
        L.append("")
    L.append("## Use the data\n")
    L.append(f"- **JSON feed:** [`feed.json`](feed.json) (raw: `{c.raw_feed}`). Format: [`feed.schema.json`](feed.schema.json).\n"
             f"- **CSV:** [{c.site_url}pq-status.csv]({c.site_url}pq-status.csv)\n"
             f"- **Status badges** for your README or docs: `{c.site_url}badges/<slug>.svg`, for example "
             f"![badge]({c.site_url}badges/{c.apps[0]['slug']}.svg)\n")
    L.append("## Contribute\n")
    L.append(f"Spotted a change or a missing company? [Open an issue]({c.repo_url}/issues/new/choose) with a link to the "
             f"company's own announcement, or send a pull request that edits `feed.json`. See [CONTRIBUTING.md](CONTRIBUTING.md). "
             f"Every change is checked against a first-party source before it goes in.\n")
    L.append("## Cite this list\n")
    L.append(f"> Cyber Kendra. *Is it quantum-safe? The A–Z post-quantum status list.* {c.site_url} (data version {c.feed['dataset_version']}). "
             f"Detailed entries: {cfg['ck_hub']}\n")
    L.append("Please link to the list or to the entry's Cyber Kendra page when you quote it. Machine-readable citation: [CITATION.cff](CITATION.cff).\n")
    L.append("## License\n")
    L.append(f"Data: [CC BY 4.0](LICENSE-DATA), attribution to Cyber Kendra with a link. Code: [MIT](LICENSE). "
             f"Maintained by [Cyber Kendra]({c.utm(cfg['publisher_url'], 'readme-footer')}). This list is informational; "
             f"check the linked sources before making security decisions.\n")
    L.append(f"<sub>Generated from `feed.json` by `scripts/build.py`. Do not edit this file by hand. Data last changed {c.changed_at}.</sub>\n")
    return "\n".join(L)


def change_text(x, link=None):
    nm = x.get("name", x.get("slug", ""))
    if link:
        nm = f"[{nm}]({link})"
    if x["type"] == "added":
        return f"Added {nm}"
    if x["type"] == "removed":
        return f"Removed {nm}"
    if x["type"] == "launch":
        return f"List launched with {x.get('count')} entries"
    f, t = STATUS.get(x.get("from") or "unknown"), STATUS.get(x.get("to") or "unknown")
    return f"{nm}: {PART_NAME.get(x.get('part'), x.get('part'))} {f['emoji']} {f['short']} → {t['emoji']} {t['short']}"


def latest_posts(c, n):
    ps = (c.posts or {}).get("posts", [])
    pq = [p for p in ps if p.get("pq")]
    rest = [p for p in ps if not p.get("pq")]
    return (pq + rest)[:n]


def build_changelog(c):
    L = ["# Changelog\n", "Status changes in the Quantum-Safe List, newest first. Generated by `scripts/build.py`.\n"]
    day = None
    for x in c.changes:
        d = x["date"][:10]
        if d != day:
            L.append(f"\n## {fmt_date(d)}\n")
            day = d
        L.append(f"- {change_text(x, c.ck_url(x['slug'], 'changelog') if x.get('slug') and x['type'] != 'removed' else None)}")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- site
def chip(s, label=None, cls=""):
    return f'<span class="st st-{s} {cls}" title="{e(STATUS[s]["long"])}"><i></i>{e(label or STATUS[s]["label"])}</span>'


def related_for(c, a):
    ex = c.extras.get(a["slug"]) if isinstance(c.extras.get(a["slug"]), dict) else {}
    rel = list(ex.get("related", []))
    if len(rel) < 2:  # fall back to the newest post-quantum posts on Cyber Kendra
        for p in latest_posts(c, 10):
            if p.get("pq") and p["url"] not in {r["url"] for r in rel}:
                rel.append({"title": p["title"], "url": p["url"]})
            if len(rel) >= 2:
                break
    return rel[:3]


def entry_html(c, a):
    slug = a["slug"]
    hs = headline(a)
    lead = lead_of(a)
    ex = c.extras.get(slug, {}) if isinstance(c.extras.get(slug), dict) else {}
    search = " ".join([a["name"], a.get("vendor", ""), c.cat_name(a["category"]), a["category"]] + ex.get("aliases", [])).lower()
    planned = any((a.get(p) or {}).get("status") == "announced" for p, _, _ in PARTS)
    rows = []
    for p, n, desc in PARTS:
        part = a.get(p) or {"status": "unknown"}
        bits = []
        if part.get("algorithm"):
            bits.append(e(part["algorithm"]))
        if part.get("since"):
            bits.append("since " + e(fmt_date(part["since"])))
        if part.get("target"):
            bits.append("expected " + e(part["target"]))
        detail = " · ".join(bits)
        scope = f'<span class="scope">{e(part["scope"])}</span>' if part.get("scope") else ""
        rows.append(f'<li><span class="pn">{n}{" ★" if p == lead else ""}</span>{chip(part.get("status", "unknown"))}'
                    f'{"<span class=muted>" + detail + "</span>" if detail else ""}{scope}</li>')
    srcs = []
    for s in a.get("sources") or []:
        title = s.get("title") or s["url"]
        meta = ", ".join(x for x in [s.get("publisher", ""), fmt_date(s.get("date", ""))] if x)
        metas = ' <span class="muted">' + e(meta) + "</span>" if meta else ""
        fp = ' <span class="fp">official</span>' if s.get("first_party") else ""
        srcs.append(f'<li><a href="{e(s["url"])}" rel="noopener nofollow" target="_blank">{e(title)}</a>{metas}{fp}</li>')
    todo = ""
    if a.get("steps"):
        todo = (f'<p class="todo"><b>{"You need to act: " if a.get("action_needed") else "What to do: "}</b>{e(a["steps"])}'
                + (f' <span class="muted">Minimum version: {e(a["min_version"])}.</span>' if a.get("min_version") else "") + "</p>")
    rel = related_for(c, a)
    relhtml = ""
    if rel:
        relhtml = ('<div class="rel"><span class="rel-h">Read on Cyber Kendra</span><ul>' + "".join(
            f'<li><a href="{e(c.utm(r["url"], "related-" + slug))}">{e(r["title"])}</a></li>' for r in rel) + "</ul></div>")
    badge_md = f"[![Post-quantum status: {STATUS[hs]['label']}]({c.site_url}badges/{slug}.svg)]({c.cfg['ck_app_url'].format(slug=slug)})"
    return f'''<article class="entry" id="{e(slug)}" data-cat="{e(a["category"])}" data-group="{STATUS[hs]["group"]}" data-action="{1 if a.get("action_needed") else 0}" data-planned="{1 if planned else 0}" data-search="{e(search)}">
<details>
<summary>
<span class="nm"><span class="name">{e(a["name"])}</span><span class="sub">{e(c.cat_name(a["category"]))}</span></span>
{chip(hs)}
<span class="chev" aria-hidden="true"></span>
</summary>
<div class="body">
<p class="sum">{e(a.get("summary", ""))}</p>
<ul class="pl">{"".join(rows)}</ul>
{todo}
<p class="cta"><a class="btn" href="{e(c.ck_url(slug))}">Full breakdown on Cyber Kendra →</a></p>
{relhtml}
<details class="src"><summary>Sources ({len(srcs)}) · last checked {e(fmt_date(a["verified"]))}</summary><ol>{"".join(srcs) or "<li class=muted>No source listed yet.</li>"}</ol>
<p class="tiny"><button type="button" class="link copy" data-copy="{e(c.site_url)}#{e(slug)}">Copy link to this entry</button> · <button type="button" class="link copy" data-copy="{e(badge_md)}">Copy status badge</button></p></details>
</div>
</details>
</article>'''


def page_shell(c, title, desc, canonical, body, jsonld, extra_head=""):
    cfg = c.cfg
    ld = json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/")
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{e(canonical)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta property="og:type" content="website">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:site_name" content="{e(cfg["short_title"])} by {e(cfg["publisher"])}">
<meta name="twitter:card" content="summary">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='90'%3E%F0%9F%94%90%3C/text%3E%3C/svg%3E">
<link rel="alternate" type="application/json" title="Quantum-Safe List feed" href="feed.json">
<script>(function(){{try{{var t=localStorage.getItem('qsl-theme');if(t)document.documentElement.setAttribute('data-theme',t)}}catch(e){{}}}})();</script>
<link rel="stylesheet" href="assets/style.css?v={e(c.state["hash"][:8])}">
{extra_head}
<script type="application/ld+json">{ld}</script>
</head>
<body>
<a class="skip" href="#main">Skip to the list</a>
<header class="top"><div class="wrap">
<a class="brand" href="./">{e(cfg["short_title"])} <span>by Cyber Kendra</span></a>
<nav><a href="changes.html">Changes</a><a class="ckl" href="{e(c.utm(cfg["publisher_url"], "nav"))}">cyberkendra.com</a><a href="{e(c.repo_url)}" rel="noopener">GitHub</a>
<button type="button" id="theme" class="icon" aria-label="Switch light or dark mode">◐</button></nav>
</div></header>
{body}
<footer class="foot-site"><div class="wrap">
<p><strong>{e(cfg["short_title"])}</strong> is maintained by <a href="{e(c.utm(cfg["publisher_url"], "footer"))}">{e(cfg["publisher"])}</a>, an independent cybersecurity news site. Data under <a href="{e(c.repo_url)}/blob/main/LICENSE-DATA">CC BY 4.0</a>: please credit Cyber Kendra with a link. Informational only; check the linked sources before making security decisions.</p>
<p class="muted">Data last changed {e(c.changed_at)} · data version {e(c.feed["dataset_version"])} · page built {e(NOW.strftime("%b %d, %Y %H:%M UTC"))} · <a href="feed.json">JSON</a> · <a href="pq-status.csv">CSV</a> · <a href="{e(c.repo_url)}/issues/new/choose">Report a change</a></p>
</div></footer>
<script src="assets/app.js?v={e(c.state["hash"][:8])}" defer></script>
</body>
</html>
'''


def ck_strip(c, posts, where):
    if not posts:
        return ""
    cards = "".join(
        f'<a class="post" href="{e(c.utm(p["url"], where))}"><span class="pt">{e(p["title"])}</span>'
        f'<span class="pd">{e(fmt_date(p["date"])) if p.get("date") else "Cyber Kendra"}</span></a>' for p in posts)
    return (f'<section class="ck" aria-labelledby="ck-h-{where}"><div class="ck-head"><h2 id="ck-h-{where}">From Cyber Kendra</h2>'
            f'<a href="{e(c.utm(c.cfg["publisher_url"], where + "-all"))}">All stories →</a></div><div class="posts">{cards}</div></section>')


def build_index(c):
    cfg = c.cfg
    groups = {}
    for a in c.apps:
        groups.setdefault(group_letter(a["name"]), []).append(a)
    order = ["0-9"] + [chr(i) for i in range(65, 91)]
    letterbar = "".join(
        f'<a href="#l-{g}" data-l="{g}">{"#" if g == "0-9" else g}</a>' if g in groups else f'<span class="off">{"#" if g == "0-9" else g}</span>'
        for g in order)
    sections = "".join(
        f'<section class="letter" id="l-{g}" data-l="{g}"><h2>{"0–9" if g == "0-9" else g}</h2>{"".join(entry_html(c, a) for a in groups[g])}</section>'
        for g in order if g in groups)
    gcount = {g: sum(1 for a in c.apps if STATUS[headline(a)]["group"] == g) for g, _ in GROUPS}
    pills = f'<button type="button" class="pill on" data-g="">All <b>{c.n}</b></button>' + "".join(
        f'<button type="button" class="pill" data-g="{g}"><i class="g-{g}"></i>{e(lbl)} <b>{gcount[g]}</b></button>' for g, lbl in GROUPS)
    cats = sorted({a["category"] for a in c.apps}, key=lambda x: c.cat_name(x))
    cat_chips = '<button type="button" class="pill on" data-c="">All</button>' + "".join(
        f'<button type="button" class="pill" data-c="{e(x)}">{e(c.cat_name(x))} <b>{sum(1 for a in c.apps if a["category"] == x)}</b></button>' for x in cats)
    up = c.upcoming()[:10]
    coming = "".join(f'<li><span class="when">{e(u["target"])}</span> <a href="#{e(u["app"]["slug"])}">{e(u["app"]["name"])}</a> '
                     f'<span class="muted">{e(PART_NAME[u["part"]].lower())}</span></li>' for u in up)
    rec = [x for x in c.changes if x["type"] != "launch"][:8]
    recent = "".join(f'<li><span class="when">{e(fmt_date(x["date"][:10]))}</span> {e(change_text(x))}</li>' for x in rec)
    posts = latest_posts(c, 4)
    more_posts = latest_posts(c, 8)[4:]
    shown = {p["url"] for p in latest_posts(c, 8)}
    reading = [r for r in cfg.get("further_reading", []) if r["url"] not in shown]
    bottom_posts = more_posts + [{"title": r["title"], "url": r["url"], "date": ""} for r in reading]
    on, n = c.counts["on"], c.n
    legend = "".join(f'<li>{chip(s)}<span>{e(STATUS[s]["long"])}</span></li>' for s in STATUSES)
    faq = [
        ("What does quantum-safe mean?",
         "It means the product uses post-quantum cryptography, such as ML-KEM for key exchange or ML-DSA for signatures, designed to resist future large quantum computers. Most products use a hybrid of a classical and a post-quantum algorithm."),
        ("Why does it matter before quantum computers can break encryption?",
         "Attackers can record encrypted traffic today and decrypt it later (harvest now, decrypt later). Post-quantum key exchange protects today's traffic against that, which is why the list leads with connections for most products."),
        ("How many apps and services are quantum-safe today?",
         f"As of {c.changed_at}, {on} of the {n} products in this list are protected by default, {c.counts['optin'] + c.counts['partial']} are partly protected or off by default, and {c.counts['announced']} have announced plans."),
        ("How often is the list updated?",
         "News, vendor blogs and changelogs are watched every hour. An entry changes only after the change is confirmed against a source, and every entry shows when it was last checked."),
        ("How can I suggest a change or add a company?",
         "Open an issue on the GitHub repository with a link to the company's own announcement. Pull requests that edit feed.json are welcome too."),
    ]
    faq_html = "".join(f'<details class="faq"><summary>{e(q)}</summary><p>{e(a)}</p></details>' for q, a in faq)
    body = f'''<main id="main" class="wrap">
<section class="hero">
<h1>Is it quantum-safe?</h1>
<p class="lede">Check whether {n} apps, services and vendors protect you with post-quantum encryption today. Plain answers, official sources, checked {e(c.changed_at)}.</p>
<div class="finder" role="search">
<label class="search"><span class="sr">Search the list</span>
<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
<input id="q" type="search" placeholder="Search {n} apps and companies, e.g. Chrome, AWS, Signal" autocomplete="off" spellcheck="false" enterkeyhint="search">
<kbd class="kbd" aria-hidden="true">/</kbd>
<button type="button" id="qx" class="qx" aria-label="Clear search" hidden>×</button></label>
<div class="frow"><span class="flab">Status</span><div class="chips" role="group" aria-label="Filter by status">{pills}</div></div>
<div class="frow"><span class="flab">Type</span><div class="chips scroll" role="group" aria-label="Filter by category">{cat_chips}</div></div>
<div class="frow fopts"><label class="tog"><input type="checkbox" id="act"> You need to act</label>
<label class="tog"><input type="checkbox" id="plan"> Has a dated plan</label>
<button type="button" id="reset" class="link" hidden>Clear all filters</button></div>
<p id="count" class="count" aria-live="polite"><b>{n}</b> of {n} shown</p>
</div>
</section>

{ck_strip(c, posts, "site-top")}

<section class="list" id="list" aria-label="A to Z list">
<div class="listhead"><nav class="letters" aria-label="Jump to letter">{letterbar}</nav></div>
{sections}
<div id="empty" class="empty" hidden><p><b>No match yet.</b> Try another spelling, or <button type="button" class="link" data-reset>clear the filters</button>.</p><p>Missing a company? <a href="{e(c.repo_url)}/issues/new/choose">Suggest it on GitHub</a>.</p></div>
</section>

{ck_strip(c, bottom_posts[:4], "site-bottom") if bottom_posts else ""}

<section class="grid2">
<div class="box"><h2>Coming next</h2><ul class="tl">{coming or '<li class="muted">No dated plans yet.</li>'}</ul></div>
<div class="box"><h2>Recently changed</h2><ul class="tl">{recent or '<li class="muted">Changes appear here as they happen.</li>'}</ul><p><a href="changes.html">All changes →</a></p></div>
</section>

<section class="box">
<h2>What the statuses mean</h2>
<ul class="legend">{legend}</ul>
<p class="muted">Each entry has three parts: <b>connections</b> (key exchange for data in transit), <b>signatures</b> (logins, keys, code signing) and <b>certificates</b>. The headline status, marked ★, is the part that matters most for that product.</p>
</section>

<section class="box"><h2>Questions</h2>{faq_html}</section>

<section class="box">
<h2>Use and cite this list</h2>
<p>Free to reuse under CC BY 4.0. Please credit <a href="{e(c.utm(cfg["publisher_url"], "cite"))}">Cyber Kendra</a> with a link.</p>
<pre class="cite" id="cite">Cyber Kendra. "Is it quantum-safe? The A–Z post-quantum status list." {e(c.site_url)} (data version {e(c.feed["dataset_version"])}).</pre>
<p class="row"><button type="button" class="ghost copy" data-copy-from="cite">Copy citation</button>
<a class="ghost" href="feed.json">JSON</a><a class="ghost" href="pq-status.csv">CSV</a><a class="ghost" href="{e(c.repo_url)}/issues/new/choose">Report a change</a></p>
</section>
</main>'''
    jsonld = {"@context": "https://schema.org", "@graph": [
        {"@type": "WebPage", "@id": c.site_url, "url": c.site_url, "name": cfg["site_title"], "description": cfg["description"],
         "dateModified": c.state["data_changed_at"], "publisher": {"@id": cfg["publisher_url"] + "#org"}},
        {"@type": "Organization", "@id": cfg["publisher_url"] + "#org", "name": cfg["publisher"], "url": cfg["publisher_url"]},
        {"@type": "Dataset", "name": "Post-quantum cryptography status of apps, services and vendors",
         "description": cfg["description"], "url": c.site_url, "license": "https://creativecommons.org/licenses/by/4.0/",
         "creator": {"@id": cfg["publisher_url"] + "#org"}, "dateModified": c.state["data_changed_at"], "version": c.feed["dataset_version"],
         "isAccessibleForFree": True, "keywords": ["post-quantum cryptography", "quantum-safe", "ML-KEM", "ML-DSA", "PQC"],
         "distribution": [{"@type": "DataDownload", "encodingFormat": "application/json", "contentUrl": c.site_url + "feed.json"},
                          {"@type": "DataDownload", "encodingFormat": "text/csv", "contentUrl": c.site_url + "pq-status.csv"}]},
        {"@type": "ItemList", "name": "A–Z post-quantum status list", "numberOfItems": n,
         "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": a["name"], "url": f'{c.site_url}#{a["slug"]}'} for i, a in enumerate(c.apps)]},
        {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]},
    ]}
    title = f"Is it quantum-safe? Post-quantum status of {n} apps & services A–Z ({NOW.year})"
    desc = f"Which apps already use post-quantum encryption? {on} of {n} protect you by default. A–Z list of browsers, messengers, VPNs, clouds and vendors with sources and last-checked dates, by Cyber Kendra."
    return page_shell(c, title, desc, c.site_url, body, jsonld)


def build_changes_page(c):
    weeks = {}
    for x in c.changes:
        d = dt.date.fromisoformat(x["date"][:10])
        monday = d - dt.timedelta(days=d.weekday())
        weeks.setdefault(monday, []).append(x)
    blocks = []
    for monday in sorted(weeks, reverse=True)[:52]:
        items = "".join(
            f'<li><span class="when">{e(fmt_date(x["date"][:10]))}</span>'
            + (f'<a href="./#{e(x["slug"])}">' if x.get("slug") and x["type"] != "removed" else "")
            + e(change_text(x)) + ("</a>" if x.get("slug") and x["type"] != "removed" else "")
            + (f' <a class="small" href="{e(c.ck_url(x["slug"], "changes"))}">details on Cyber Kendra</a>' if x.get("slug") and x["type"] != "removed" else "")
            + "</li>" for x in weeks[monday])
        label = "This week" if monday == (NOW.date() - dt.timedelta(days=NOW.weekday())) else f"Week of {fmt_date(monday.isoformat())}"
        blocks.append(f'<section class="box"><h2>{e(label)}</h2><ul class="tl">{items}</ul></section>')
    body = f'''<main id="main" class="wrap">
<section class="hero">
<p class="back"><a href="./">← Back to the A–Z list</a></p>
<h1>What changed in post-quantum</h1>
<p class="lede">Every status change in the Quantum-Safe List, week by week. Each change is confirmed against a source before it goes in.</p>
</section>
{ck_strip(c, latest_posts(c, 4), "changes-top")}
{"".join(blocks) or '<p class="muted">No changes yet.</p>'}
</main>'''
    url = c.site_url + "changes.html"
    jsonld = {"@context": "https://schema.org", "@type": "WebPage", "url": url, "name": "Post-quantum status changes this week",
              "dateModified": c.state["data_changed_at"], "isPartOf": {"@type": "WebSite", "url": c.site_url}}
    return page_shell(c, f"Post-quantum status changes this week ({fmt_date(NOW.date().isoformat())})",
                      "Which apps and vendors added post-quantum encryption or announced plans this week. A weekly log from the Quantum-Safe List by Cyber Kendra.",
                      url, body, jsonld)


def badge_svg(s):
    left, right = "post-quantum", STATUS[s]["label"].lower()
    w = lambda t: int(len(t) * 6.4 + 12)
    lw, rw = w(left), w(right)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{lw + rw}" height="20" role="img" aria-label="{left}: {right}">'
            f'<title>{left}: {right}</title><linearGradient id="s" x2="0" y2="100%"><stop offset="0" stop-color="#bbb" stop-opacity=".1"/><stop offset="1" stop-opacity=".1"/></linearGradient>'
            f'<clipPath id="r"><rect width="{lw + rw}" height="20" rx="3" fill="#fff"/></clipPath><g clip-path="url(#r)">'
            f'<rect width="{lw}" height="20" fill="#555"/><rect x="{lw}" width="{rw}" height="20" fill="{STATUS[s]["color"]}"/>'
            f'<rect width="{lw + rw}" height="20" fill="url(#s)"/></g>'
            f'<g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">'
            f'<text x="{lw / 2}" y="14">{left}</text><text x="{lw + rw / 2}" y="14">{e(right)}</text></g></svg>')


def build_csv(c):
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["slug", "name", "vendor", "category", "headline_status", "connections", "signatures", "certificates",
                 "action_needed", "min_version", "last_checked", "cyber_kendra_url", "first_source"])
    for a in c.apps:
        wr.writerow([a["slug"], a["name"], a.get("vendor", ""), c.cat_name(a["category"]), headline(a),
                     status_of(a, "transport"), status_of(a, "auth"), status_of(a, "certs"),
                     "yes" if a.get("action_needed") else "no", a.get("min_version", ""), a["verified"],
                     c.cfg["ck_app_url"].format(slug=a["slug"]), ((a.get("sources") or [{}])[0]).get("url", "")])
    return buf.getvalue()


def build_site(c, out):
    if os.path.isdir(out):
        shutil.rmtree(out)
    shutil.copytree(P("site"), out)
    write(os.path.join(out, "index.html"), build_index(c))
    write(os.path.join(out, "changes.html"), build_changes_page(c))
    write(os.path.join(out, "pq-status.csv"), build_csv(c))
    public = json.loads(json.dumps(c.feed))
    for a in public["apps"]:
        a.pop("internal_notes", None)  # never published on the site copy
    save(os.path.join(out, "feed.json"), public)
    shutil.copy(P("feed.schema.json"), os.path.join(out, "feed.schema.json"))
    for a in c.apps:
        write(os.path.join(out, "badges", f'{a["slug"]}.svg'), badge_svg(headline(a)))
    for s in STATUSES:
        write(os.path.join(out, "badges", "status", f"{s}.svg"), badge_svg(s))
    write(os.path.join(out, "robots.txt"), f"User-agent: *\nAllow: /\nSitemap: {c.site_url}sitemap.xml\n")
    lm = c.state["data_changed_at"][:10]
    write(os.path.join(out, "sitemap.xml"),
          '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          f'<url><loc>{c.site_url}</loc><lastmod>{lm}</lastmod><changefreq>daily</changefreq></url>\n'
          f'<url><loc>{c.site_url}changes.html</loc><lastmod>{lm}</lastmod><changefreq>daily</changefreq></url>\n</urlset>\n')
    write(os.path.join(out, ".nojekyll"), "")
    write(os.path.join(out, "404.html"), f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={c.site_url}"><a href="{c.site_url}">Go to the Quantum-Safe List</a>')


def main():
    args = sys.argv[1:]
    feed = load(P("feed.json"))
    errs = validate(feed)
    if errs:
        print("feed.json has problems:", *errs, sep="\n  - ", file=sys.stderr)
        sys.exit(1)
    if "--check" in args:
        print(f"feed.json OK: {len(feed['apps'])} entries, dataset_version {feed['dataset_version']}")
        return
    cfg = load(P("config.json"))
    extras = load(P("data", "extras.json"), {}) or {}
    state = load(P("data", "state.json"), {}) or {}
    changes = load(P("data", "changes.json"), []) or []
    posts = load(P("data", "ck-posts.json"), {}) or {}
    if "--fetch-rss" in args:
        posts = fetch_rss(cfg, posts)
        save(P("data", "ck-posts.json"), posts)
    new_state = update_state(feed, state, changes)
    repo = os.environ.get("GITHUB_REPOSITORY") or cfg.get("repo")
    if repo:
        feed["source"] = f"https://github.com/{repo}"
    save(P("feed.json"), feed)
    save(P("data", "state.json"), new_state)
    save(P("data", "changes.json"), changes)
    c = Ctx(cfg, feed, extras, new_state, changes, posts)
    write(P("README.md"), build_readme(c))
    write(P("CHANGELOG.md"), build_changelog(c))
    out = P(args[args.index("--out") + 1]) if "--out" in args else P("_site")
    build_site(c, out)
    print(f"Built {c.n} entries, dataset_version {feed['dataset_version']}, site in {out}")


if __name__ == "__main__":
    main()
