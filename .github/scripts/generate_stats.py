"""Generate the GitHub stats cards shown in the profile README.

Runs inside a GitHub Action (see .github/workflows/stats.yml) and writes
static SVG files to assets/. Nothing depends on a third-party image service,
so the cards never break because of rate limits or downtime: at worst they
show the numbers from the last successful run.

Standard library only. Uses GITHUB_TOKEN (or METRICS_TOKEN, a personal token,
if you also want private contributions counted).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from html import escape
from pathlib import Path

USER = os.environ.get("GH_USER", "Gabrielkr28")
TOKEN = os.environ.get("METRICS_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
OUT = Path(os.environ.get("OUT_DIR", "assets"))

# Languages that describe notebooks or markup rather than code you write.
IGNORED_LANGUAGES = {"Jupyter Notebook", "HTML", "CSS", "SCSS", "Makefile", "Batchfile", "PowerShell", "Shell", "Dockerfile", "Procfile"}
TOP_LANGUAGES = 6
CARD_HEIGHT = 200  # both cards share it so they line up side by side
# Repositories left out of the language card (e.g. a committed virtualenv).
EXCLUDED_REPOS = {"desafio-python2"}

LANG_COLORS = {
    "Go": "#00ADD8", "Python": "#3572A5", "Java": "#b07219", "TypeScript": "#3178c6",
    "JavaScript": "#f1e05a", "C#": "#178600", "Dart": "#00B4AB", "Kotlin": "#A97BFF",
    "Rust": "#dea584", "C++": "#f34b7d", "C": "#555555", "Pascal": "#E3F171",
    "Vue": "#41b883", "Ruby": "#701516", "PHP": "#4F5D95",
}

THEMES = {
    "dark": {"bg": "#0d1117", "border": "#30363d", "title": "#58a6ff", "text": "#c9d1d9", "muted": "#8b949e", "track": "#21262d"},
    "light": {"bg": "#ffffff", "border": "#d0d7de", "title": "#0969da", "text": "#1f2328", "muted": "#656d76", "track": "#eaeef2"},
}


def api(url: str, body: dict | None = None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-stats"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def owned_repos() -> list[dict]:
    repos, page = [], 1
    while True:
        batch = api(f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner&page={page}")
        repos += batch
        if len(batch) < 100:
            return [r for r in repos if not r["fork"]]
        page += 1


def language_totals(repos: list[dict]) -> list[tuple[str, int]]:
    totals: dict[str, int] = {}
    for repo in repos:
        if repo["name"].lower() in EXCLUDED_REPOS | {USER.lower()}:
            continue
        for lang, size in api(repo["languages_url"]).items():
            if lang not in IGNORED_LANGUAGES:
                totals[lang] = totals.get(lang, 0) + size
    return sorted(totals.items(), key=lambda kv: kv[1], reverse=True)


def contributions() -> dict:
    """Contribution counts for the last 12 months. Needs a token (GraphQL)."""
    if not TOKEN:
        return {}
    query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
          totalPullRequestContributions
          totalRepositoryContributions
          contributionCalendar { totalContributions }
        }
      }
    }"""
    data = api("https://api.github.com/graphql", {"query": query, "variables": {"login": USER}})
    user = data["data"]["user"]
    c = user["contributionsCollection"]
    return {
        "created_at": user["createdAt"],
        "contributions": c["contributionCalendar"]["totalContributions"] + c["restrictedContributionsCount"],
        "commits": c["totalCommitContributions"] + c["restrictedContributionsCount"],
        "prs": c["totalPullRequestContributions"],
        "new_repos": c["totalRepositoryContributions"],
    }


def card(width: int, height: int, title: str, body: str, t: dict) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">
  <style>
    .title {{ font: 600 16px 'Segoe UI', Ubuntu, 'Helvetica Neue', sans-serif; fill: {t['title']}; }}
    .label {{ font: 400 13px 'Segoe UI', Ubuntu, 'Helvetica Neue', sans-serif; fill: {t['muted']}; }}
    .value {{ font: 600 13px 'Segoe UI', Ubuntu, 'Helvetica Neue', sans-serif; fill: {t['text']}; }}
    .foot {{ font: 400 10px 'Segoe UI', Ubuntu, 'Helvetica Neue', sans-serif; fill: {t['muted']}; }}
  </style>
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="{t['bg']}" stroke="{t['border']}"/>
  <text x="24" y="34" class="title">{escape(title)}</text>
{body}
</svg>
"""


def stats_card(repos: list[dict], contrib: dict, updated: str, t: dict) -> str:
    stars = sum(r["stargazers_count"] for r in repos)
    since = (contrib.get("created_at") or "")[:4]
    rows = [
        ("Contributions (last 12 months)", contrib.get("contributions")),
        ("Commits (last 12 months)", contrib.get("commits")),
        ("Pull requests (last 12 months)", contrib.get("prs")),
        ("Public repositories", len(repos)),
        ("Stars earned", stars),
    ]
    rows = [(k, v) for k, v in rows if v is not None]
    lines = []
    for i, (label, value) in enumerate(rows):
        y = 66 + i * 24
        lines.append(f'  <text x="24" y="{y}" class="label">{escape(label)}</text>')
        lines.append(f'  <text x="356" y="{y}" class="value" text-anchor="end">{value:,}</text>')
    footer_y = CARD_HEIGHT - 16
    foot = f"Updated {updated}" + (f" · on GitHub since {since}" if since else "")
    lines.append(f'  <text x="24" y="{footer_y}" class="foot">{escape(foot)}</text>')
    return card(380, CARD_HEIGHT, "GitHub Activity", "\n".join(lines), t)


def languages_card(langs: list[tuple[str, int]], t: dict) -> str:
    top = langs[:TOP_LANGUAGES]
    total = sum(size for _, size in top) or 1
    width, bar_x, bar_w = 380, 24, 332
    parts, x = [], float(bar_x)
    parts.append(f'  <clipPath id="bar"><rect x="{bar_x}" y="52" width="{bar_w}" height="8" rx="4"/></clipPath>')
    parts.append(f'  <rect x="{bar_x}" y="52" width="{bar_w}" height="8" rx="4" fill="{t["track"]}"/>')
    parts.append('  <g clip-path="url(#bar)">')
    for lang, size in top:
        w = bar_w * size / total
        parts.append(f'    <rect x="{x:.2f}" y="52" width="{w:.2f}" height="8" fill="{LANG_COLORS.get(lang, "#8b949e")}"/>')
        x += w
    parts.append("  </g>")
    for i, (lang, size) in enumerate(top):
        col, row = i % 2, i // 2
        cx, cy = 24 + col * 170, 92 + row * 28
        pct = 100 * size / total
        parts.append(f'  <circle cx="{cx + 5}" cy="{cy - 4}" r="5" fill="{LANG_COLORS.get(lang, "#8b949e")}"/>')
        parts.append(f'  <text x="{cx + 16}" y="{cy}" class="value">{escape(lang)} <tspan class="label">{pct:.1f}%</tspan></text>')
    foot_y = CARD_HEIGHT - 16
    parts.append(f'  <text x="24" y="{foot_y}" class="foot">By code size across public repositories</text>')
    return card(width, CARD_HEIGHT, "Most Used Languages", "\n".join(parts), t)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    repos = owned_repos()
    langs = language_totals(repos)
    try:
        contrib = contributions()
    except Exception as exc:  # keep the card even if GraphQL is unavailable
        print(f"warning: contributions unavailable: {exc}", file=sys.stderr)
        contrib = {}
    updated = datetime.now(timezone.utc).strftime("%b %d, %Y")
    for name, theme in THEMES.items():
        (OUT / f"stats-{name}.svg").write_text(stats_card(repos, contrib, updated, theme), encoding="utf-8")
        (OUT / f"languages-{name}.svg").write_text(languages_card(langs, theme), encoding="utf-8")
    print(f"repos={len(repos)} languages={langs[:TOP_LANGUAGES]} contributions={contrib}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
