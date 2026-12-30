"""Step 4: collect real evidence from the student's public GitHub repos and score each skill."""
import os

import requests

from common import has
from llm import llm_json

API = "https://api.github.com"
DEP_FILES = ("requirements.txt", "package.json", "pyproject.toml", "pipfile", "dockerfile",
             "docker-compose.yml", "docker-compose.yaml", "environment.yml")


class GitHubError(Exception):
    pass


def _headers():
    h = {"Accept": "application/vnd.github+json", "User-Agent": "skillgap-verifier"}
    if os.getenv("GITHUB_TOKEN"):
        h["Authorization"] = f"Bearer {os.getenv('GITHUB_TOKEN')}"
    return h


def _get(url, **kw):
    r = requests.get(url, headers=_headers(), timeout=20, **kw)
    if r.status_code == 404:
        raise GitHubError("GitHub user not found. Check the username.")
    if r.status_code in (403, 429):
        raise GitHubError("GitHub rate limit reached. Add GITHUB_TOKEN to .env or try again later.")
    r.raise_for_status()
    return r


def _raw(user, repo, branch, path):
    try:
        return requests.get(f"https://raw.githubusercontent.com/{user}/{repo}/{branch}/{path}", timeout=15).text[:20000].lower()
    except Exception:
        return ""


def scan(username, max_repos=8):
    """Return a compact summary of the user's most recently pushed non-fork repos."""
    repos = _get(f"{API}/users/{username}/repos", params={"per_page": 30, "sort": "pushed"}).json()
    repos = [r for r in repos if not r["fork"]][:max_repos]
    out = []
    for r in repos:
        name, branch = r["name"], r["default_branch"]
        try:
            tree = _get(f"{API}/repos/{username}/{name}/git/trees/{branch}", params={"recursive": "1"}).json().get("tree", [])
        except GitHubError:
            raise
        except Exception:
            continue  # empty repo etc.
        blobs = [t for t in tree if t["type"] == "blob"][:3000]
        deps, readme = "", ""
        for t in blobs:
            p, base = t["path"], t["path"].lower().split("/")[-1]
            if t.get("size", 0) > 60000:
                continue
            if base in DEP_FILES and p.count("/") <= 1 and len(deps) < 30000:
                deps += "\n" + _raw(username, name, branch, p)
            elif base in ("readme.md", "readme.rst", "readme.txt") and "/" not in p and not readme:
                readme = _raw(username, name, branch, p)[:6000]
        out.append({"name": name, "url": r["html_url"], "paths": [t["path"].lower() for t in blobs], "deps": deps, "readme": readme})
    return out


def _match(path, pattern):
    # ".py" style patterns must match the file extension, others match anywhere in the path
    if pattern.startswith(".") and pattern.count(".") == 1 and "/" not in pattern:
        return path.endswith(pattern)
    return pattern in path


def score_repos(repos, skills):
    """Deterministic evidence score (0-1) for every skill, with human-readable evidence."""
    res = {}
    for name, sk in skills.items():
        per = []
        for r in repos:
            s, ev = 0.0, []
            for d in sk.get("deps", []):
                if has(d, r["deps"]):
                    s += 0.5
                    ev.append(f"dependency/config mentions '{d}'")
                    break
            hits = [(f, [p for p in r["paths"] if _match(p, f)]) for f in sk.get("files", [])]
            hits = [(f, m) for f, m in hits if m]
            if hits:
                s += min(0.7, 0.4 + 0.2 * (len(hits) - 1) + (0.1 if any(len(m) >= 3 for _, m in hits) else 0))
                ev.append("files: " + ", ".join(f"{len(m)}x '{f}' (e.g. {m[0]})" for f, m in hits[:3]))
            for k in sk.get("readme", []):
                if has(k, r["readme"]):
                    s += 0.15
                    ev.append(f"README mentions '{k}'")
                    break
            if s > 0:
                per.append((min(1.0, s), r["name"], ev))
        per.sort(reverse=True)
        if per:
            strong = sum(1 for p in per if p[0] >= 0.4)
            conf = min(1.0, per[0][0] + 0.15 * max(0, strong - 1))
            res[name] = {"confidence": round(conf, 2),
                         "evidence": [f"{n}: " + "; ".join(e) + f" (score {s:.2f})" for s, n, e in per[:3]]}
        else:
            res[name] = {"confidence": 0.0, "evidence": []}
    return res


def llm_adjust(ev, claimed):
    """Optional: let the LLM judge whether the evidence shows real use. Blended 50/50 with the rule score."""
    payload = {s: {"claimed_on_resume": s in claimed, "rule_confidence": e["confidence"], "evidence": e["evidence"]}
               for s, e in ev.items() if e["evidence"] or s in claimed}
    if not payload:
        return False
    data = llm_json("You judge a student's real skills from GitHub evidence. For each skill decide if the evidence shows "
                    "genuine use (not just a keyword mention or a single trivial file). Return JSON only: "
                    '{"<skill>": {"confidence": 0.0-1.0, "note": "one short sentence"}}\n' + str(payload)[:12000])
    if not isinstance(data, dict):
        return False
    for s, v in data.items():
        if s in ev and isinstance(v, dict):
            try:
                c = max(0.0, min(1.0, float(v.get("confidence", ev[s]["confidence"]))))
            except (TypeError, ValueError):
                continue
            ev[s]["confidence"] = round((ev[s]["confidence"] + c) / 2, 2)
            if v.get("note"):
                ev[s]["evidence"].append("AI note: " + str(v["note"]))
    return True
