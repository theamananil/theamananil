#!/usr/bin/env python3
"""Fetch public open-source GitHub repositories and update the Projects section in README.md."""

from __future__ import annotations

import base64
import html
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "theamananil")
README_PATH = Path(__file__).resolve().parent.parent / "README.md"
START_MARKER = "<!-- PROJECTS:START -->"
END_MARKER = "<!-- PROJECTS:END -->"


def is_excluded(repo_name: str) -> bool:
    return repo_name.lower() == USERNAME.lower()


def api_request(url: str, data: bytes | None = None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-readme-updater",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_repos_graphql(username: str) -> list[dict] | None:
    if not os.environ.get("GITHUB_TOKEN"):
        return None

    query = """
    query($login: String!) {
      user(login: $login) {
        repositories(
          first: 100
          ownerAffiliations: OWNER
          privacy: PUBLIC
          orderBy: { field: PUSHED_AT, direction: DESC }
        ) {
          nodes {
            name
            description
            url
            homepageUrl
            isArchived
            stargazerCount
            primaryLanguage { name }
            usesCustomOpenGraphImage
            openGraphImageUrl
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    try:
        result = api_request("https://api.github.com/graphql", data=payload)
        nodes = result.get("data", {}).get("user", {}).get("repositories", {}).get("nodes", [])
    except (urllib.error.URLError, KeyError, TypeError):
        return None

    repos = []
    for node in nodes:
        if not node or is_excluded(node.get("name", "")):
            continue
        image_url = (
            node["openGraphImageUrl"]
            if node.get("usesCustomOpenGraphImage") and node.get("openGraphImageUrl")
            else f"https://opengraph.githubassets.com/1/{username}/{node['name']}"
        )
        repos.append(
            {
                "name": node["name"],
                "description": (node.get("description") or "").strip(),
                "html_url": node["url"],
                "homepage": (node.get("homepageUrl") or "").strip(),
                "language": (node.get("primaryLanguage") or {}).get("name") or "",
                "stars": node.get("stargazerCount", 0),
                "image_url": image_url,
            }
        )
    return repos


def fetch_repos_rest(username: str) -> list[dict]:
    url = f"https://api.github.com/users/{username}/repos?type=owner&sort=pushed&per_page=100"
    raw_repos = api_request(url)
    repos = []
    for repo in raw_repos:
        if repo.get("private") or is_excluded(repo.get("name", "")):
            continue
        repos.append(
            {
                "name": repo["name"],
                "description": (repo.get("description") or "").strip(),
                "html_url": repo["html_url"],
                "homepage": (repo.get("homepage") or "").strip(),
                "language": repo.get("language") or "",
                "stars": repo.get("stargazers_count", 0),
                "image_url": f"https://opengraph.githubassets.com/1/{username}/{repo['name']}",
            }
        )
    return repos


def extract_readme_summary(username: str, repo_name: str) -> str:
    url = f"https://api.github.com/repos/{username}/{repo_name}/readme"
    try:
        data = api_request(url)
        content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="ignore")
    except (urllib.error.URLError, ValueError):
        return ""

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("#", "<", "!", "[", "|", "---", "```")):
            continue
        # Strip inline markdown formatting
        cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        cleaned = re.sub(r"[*_`~]", "", cleaned).strip()
        if len(cleaned) >= 20:
            return cleaned[:160].rstrip(" ,;:") + ("..." if len(cleaned) > 160 else "")
    return ""


def render_card(repo: dict) -> str:
    name = html.escape(repo["name"])
    repo_url = html.escape(repo["html_url"], quote=True)
    image_url = html.escape(repo["image_url"], quote=True)
    description = repo["description"] or "Open-source project on GitHub."
    if len(description) > 160:
        description = description[:157].rstrip(" ,;:") + "..."
    description_escaped = html.escape(description)

    meta_parts = []
    if repo["language"]:
        meta_parts.append(html.escape(repo["language"]))
    if repo["stars"] > 0:
        meta_parts.append(f"★ {repo['stars']}")
    if repo["homepage"]:
        hp = repo["homepage"]
        if not hp.startswith(("http://", "https://")):
            hp = f"https://{hp}"
        meta_parts.append(f'<a href="{html.escape(hp, quote=True)}">Live</a>')
    meta_html = f"<br/><sub>{' · '.join(meta_parts)}</sub>" if meta_parts else ""

    return (
        f'    <td width="50%" valign="top">\n'
        f'      <a href="{repo_url}">\n'
        f'        <img src="{image_url}" alt="{name} preview" width="100%" />\n'
        f'      </a>\n'
        f'      <br/><br/>\n'
        f'      <strong><a href="{repo_url}">{name}</a></strong>\n'
        f'      <br/>\n'
        f'      {description_escaped}{meta_html}\n'
        f'    </td>'
    )


def render_projects_table(repos: list[dict]) -> str:
    if not repos:
        return "_No public repositories found._"

    rows = []
    for i in range(0, len(repos), 2):
        pair = repos[i : i + 2]
        cells = [render_card(r) for r in pair]
        if len(cells) == 1:
            cells.append('    <td width="50%" valign="top"></td>')
        rows.append("  <tr>\n" + "\n".join(cells) + "\n  </tr>")

    return "<table>\n" + "\n".join(rows) + "\n</table>"


def main() -> None:
    repos = fetch_repos_graphql(USERNAME)
    if repos is None:
        repos = fetch_repos_rest(USERNAME)

    for repo in repos:
        if not repo["description"]:
            repo["description"] = extract_readme_summary(USERNAME, repo["name"])

    rendered = render_projects_table(repos)

    readme = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"{re.escape(START_MARKER)}.*?{re.escape(END_MARKER)}",
        flags=re.DOTALL,
    )
    replacement = f"{START_MARKER}\n{rendered}\n{END_MARKER}"
    if not pattern.search(readme):
        raise RuntimeError(f"Markers {START_MARKER} / {END_MARKER} not found in {README_PATH}")

    updated = pattern.sub(replacement, readme, count=1)
    if updated != readme:
        README_PATH.write_text(updated, encoding="utf-8")
        print(f"Updated {README_PATH.name} with {len(repos)} projects.")
    else:
        print("No changes to README.md.")


if __name__ == "__main__":
    main()
