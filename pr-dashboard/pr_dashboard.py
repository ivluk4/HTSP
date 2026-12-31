#!/usr/bin/env python3
"""Local, GitHub-style Pull Request viewer (stdlib only, wraps the `gh` CLI).

Usage:
    cd <repo> && python3 /path/to/pr_dashboard.py     # serves http://127.0.0.1:8765
    PR_DASHBOARD_REPO=<repo> python3 /path/to/pr_dashboard.py   # single repo (path, owner/repo, or GitHub URL)
    PR_DASHBOARD_REPOS=<r1>,<r2> python3 /path/to/pr_dashboard.py  # multiple repos (comma-separated)
    PR_DASHBOARD_PORT=9000 python3 /path/to/pr_dashboard.py

Strictly read-only: only `gh pr list/view/diff` and fixed GraphQL *queries* (review threads, timeline)
are run. Nothing is pushed, posted or checked out. The single POST endpoint (/api/open) only launches the
system browser (Edge if installed) on a https://github.com/ link the user clicked.

Security model:
    - binds to 127.0.0.1 only
    - rejects requests whose Host header is not 127.0.0.1/localhost (DNS rebinding)
    - PR numbers are validated as integers before reaching subprocess
    - /api/open accepts only https://github.com/... URLs, JSON POST from this same origin, no shell
    - the page renders all remote text through DOM APIs (no innerHTML)
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HOST = "127.0.0.1"
PORT = int(os.environ.get("PR_DASHBOARD_PORT", "8765"))


def _resolve_author():
    raw = os.environ.get("PR_DASHBOARD_AUTHOR")
    if raw is not None:
        raw = raw.strip()
        if raw in ("", "*"):
            return ""
        if not re.fullmatch(r"[A-Za-z0-9_.\-\[\]]{1,100}", raw):
            sys.exit("Invalid PR_DASHBOARD_AUTHOR")
        return raw
    try:
        proc = subprocess.run(
            ["gh", "api", "user", "-q", ".login"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=10,
        )
        login = proc.stdout.decode("utf-8", errors="replace").strip() if proc.returncode == 0 else ""
        if login and re.fullmatch(r"[A-Za-z0-9_.\-\[\]]{1,100}", login):
            return login
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return ""


# Filtered author login (defaults to the active `gh` user; set PR_DASHBOARD_AUTHOR=* for all).
AUTHOR = _resolve_author()
LIST_FIELDS_LITE = (
    "number,title,state,isDraft,author,headRefName,baseRefName,reviewDecision,"
    "additions,deletions,changedFiles,url,labels,updatedAt,assignees,reviewRequests"
)
# Minimal fields for the wide search pool: heavier fields (reviewDecision, sizes) make GitHub time out at ~300 PRs.
LIST_FIELDS_POOL = "number,title,state,isDraft,author,headRefName,baseRefName,url,labels,updatedAt"
LIST_FIELDS = LIST_FIELDS_LITE + ",statusCheckRollup,mergeable,mergeStateStatus"
VIEW_FIELDS = (
    "number,title,body,state,isDraft,author,assignees,labels,reviewRequests,latestReviews,"
    "reviewDecision,mergeable,mergeStateStatus,comments,reviews,statusCheckRollup,createdAt,"
    "updatedAt,mergedAt,closedAt,headRefName,baseRefName,additions,deletions,changedFiles,url,commits"
)
VALID_STATES = {"open", "merged", "closed", "all"}
MAX_OUTPUT_BYTES = 40 * 1024 * 1024

# Fixed query string; the only user input is the PR number, passed as a typed variable.
THREADS_QUERY = (
    "query($owner:String!,$repo:String!,$n:Int!){repository(owner:$owner,name:$repo){"
    "pullRequest(number:$n){"
    "author{login avatarUrl(size:48)} "
    "comments(first:100){nodes{author{login avatarUrl(size:48)}}} "
    "reviews(first:100){nodes{author{login avatarUrl(size:48)}}} "
    "reviewThreads(first:100){totalCount nodes{isResolved isOutdated "
    "path line startLine originalLine diffSide resolvedBy{login} "
    "comments(first:50){totalCount nodes{author{login avatarUrl(size:48)} body createdAt url diffHunk pullRequestReview{id}}}}}}}}"
)

# Timeline events (labels, assignees, review requests, commits, pushes, state changes). Read-only, fixed query.
TIMELINE_QUERY = (
    "query($owner:String!,$repo:String!,$n:Int!,$after:String){repository(owner:$owner,name:$repo){"
    "pullRequest(number:$n){timelineItems(first:100,after:$after,itemTypes:["
    "LABELED_EVENT,UNLABELED_EVENT,ASSIGNED_EVENT,UNASSIGNED_EVENT,REVIEW_REQUESTED_EVENT,"
    "REVIEW_REQUEST_REMOVED_EVENT,PULL_REQUEST_COMMIT,HEAD_REF_FORCE_PUSHED_EVENT,HEAD_REF_DELETED_EVENT,"
    "HEAD_REF_RESTORED_EVENT,MERGED_EVENT,CLOSED_EVENT,REOPENED_EVENT,RENAMED_TITLE_EVENT,"
    "READY_FOR_REVIEW_EVENT,CONVERT_TO_DRAFT_EVENT,MILESTONED_EVENT,DEMILESTONED_EVENT,BASE_REF_CHANGED_EVENT]){"
    "pageInfo{hasNextPage endCursor} nodes{__typename "
    "... on LabeledEvent{createdAt actor{login avatarUrl(size:48)} label{name color}} "
    "... on UnlabeledEvent{createdAt actor{login avatarUrl(size:48)} label{name color}} "
    "... on AssignedEvent{createdAt actor{login avatarUrl(size:48)} assignee{... on User{login} ... on Bot{login}}} "
    "... on UnassignedEvent{createdAt actor{login avatarUrl(size:48)} assignee{... on User{login} ... on Bot{login}}} "
    "... on ReviewRequestedEvent{createdAt actor{login avatarUrl(size:48)} requestedReviewer{... on User{login} ... on Bot{login} ... on Team{name}}} "
    "... on ReviewRequestRemovedEvent{createdAt actor{login avatarUrl(size:48)} requestedReviewer{... on User{login} ... on Bot{login} ... on Team{name}}} "
    "... on PullRequestCommit{commit{oid abbreviatedOid messageHeadline committedDate url "
    "authors(first:3){nodes{name user{login avatarUrl(size:48)}}}}} "
    "... on HeadRefForcePushedEvent{createdAt actor{login avatarUrl(size:48)} beforeCommit{abbreviatedOid} afterCommit{abbreviatedOid}} "
    "... on HeadRefDeletedEvent{createdAt actor{login avatarUrl(size:48)} headRefName} "
    "... on HeadRefRestoredEvent{createdAt actor{login avatarUrl(size:48)}} "
    "... on MergedEvent{createdAt actor{login avatarUrl(size:48)} mergeRefName commit{abbreviatedOid}} "
    "... on ClosedEvent{createdAt actor{login avatarUrl(size:48)}} "
    "... on ReopenedEvent{createdAt actor{login avatarUrl(size:48)}} "
    "... on RenamedTitleEvent{createdAt actor{login avatarUrl(size:48)} previousTitle currentTitle} "
    "... on ReadyForReviewEvent{createdAt actor{login avatarUrl(size:48)}} "
    "... on ConvertToDraftEvent{createdAt actor{login avatarUrl(size:48)}} "
    "... on MilestonedEvent{createdAt actor{login avatarUrl(size:48)} milestoneTitle} "
    "... on DemilestonedEvent{createdAt actor{login avatarUrl(size:48)} milestoneTitle} "
    "... on BaseRefChangedEvent{createdAt actor{login avatarUrl(size:48)} previousRefName currentRefName}"
    "}}}}}"
)

SCRIPT_DIR = Path(__file__).resolve().parent

# Only GitHub links are opened outside this app; conservative character set, passed as an argv item (no shell).
OPEN_URL_RE = re.compile(r"https://github\.com/[A-Za-z0-9_.\-/#?=&%~+:@,!*]{0,1800}")


def open_in_browser(url):
    """Launch the system browser (Microsoft Edge preferred) on a github.com URL; returns the program used."""
    if not OPEN_URL_RE.fullmatch(url):
        raise ValueError("Only https://github.com/ links can be opened")
    for name in ("microsoft-edge-stable", "microsoft-edge", "xdg-open"):
        exe = shutil.which(name)
        if exe:
            subprocess.Popen([exe, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return name
    raise OSError("no browser found (microsoft-edge / xdg-open)")


_SUBPROCESS_ENV = {
    **os.environ,
    "GH_PROMPT_DISABLED": "1",
    "NO_COLOR": "1",
    "GH_PAGER": "cat",
    "GIT_TERMINAL_PROMPT": "0",
}


def run(cmd, cwd, timeout):
    """Run a command, return (returncode, stdout, stderr). Never raises."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            env=_SUBPROCESS_ENV,
        )
    except FileNotFoundError:
        return 127, "", "Command not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "Timed out after %ss: %s" % (timeout, " ".join(cmd[:3]))
    out = proc.stdout[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
    err = proc.stderr[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
    return proc.returncode, out, err


_GITHUB_REPO_URL_RE = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$", re.IGNORECASE)
_REPO_SLUG_RE = re.compile(r"^[\w.-]+/[\w.-]+$")


def _split_repo_specs(raw):
    return [part.strip() for part in re.split(r"[,;\n]+", raw or "") if part.strip()]


def _parse_github_slug(spec):
    m = _GITHUB_REPO_URL_RE.fullmatch(spec)
    if m:
        return m.group(1)
    if _REPO_SLUG_RE.fullmatch(spec):
        return spec
    return ""


def _resolve_repo_entry(spec):
    """Turn a local git repo path, owner/repo slug, or GitHub URL into a repo config dict."""
    # First check if it's a GitHub URL or owner/repo slug (unless a local directory with that exact path exists).
    expanded = Path(spec).expanduser()
    slug_hint = _parse_github_slug(spec)
    if slug_hint and not expanded.is_dir():
        owner, name = slug_hint.split("/", 1)
        canonical = "%s/%s" % (owner, name)
        return {
            "repo": canonical,
            "name": name,
            "repoUrl": "https://github.com/" + canonical,
            "root": None,
            "branch": "",
        }
    if not expanded.is_dir():
        sys.exit("Invalid repository entry (%s): expected a local git directory, owner/repo, or https://github.com/owner/repo." % spec)
    rc, out, _ = run(["git", "rev-parse", "--show-toplevel"], expanded, 10)
    if rc != 0 or not out.strip():
        sys.exit("Not inside a git repository (%s). Start it from the repo or set PR_DASHBOARD_REPO / PR_DASHBOARD_REPOS." % spec)
    root = Path(out.strip())
    rc_b, out_b, _ = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root, 10)
    branch = out_b.strip() if rc_b == 0 else ""
    repo_slug, repo_url = "", ""
    rc_g, out_g, _ = run(["gh", "repo", "view", "--json", "nameWithOwner,url"], root, 30)
    if rc_g == 0:
        try:
            data = json.loads(out_g)
            repo_slug = data.get("nameWithOwner", "")
            repo_url = data.get("url", "")
        except ValueError:
            pass
    name = repo_slug.split("/", 1)[1] if "/" in repo_slug else root.name
    return {
        "repo": repo_slug,
        "name": name,
        "repoUrl": repo_url,
        "root": root,
        "branch": branch,
    }


def load_repos():
    """Configured repositories: PR_DASHBOARD_REPOS (comma-separated), else PR_DASHBOARD_REPO, else cwd."""
    multi_raw = (os.environ.get("PR_DASHBOARD_REPOS") or "").strip()
    if multi_raw:
        specs = _split_repo_specs(multi_raw)
    else:
        single_raw = (os.environ.get("PR_DASHBOARD_REPO") or "").strip()
        specs = [single_raw] if single_raw else [str(Path.cwd())]
    entries = []
    seen = set()
    for spec in specs:
        entry = _resolve_repo_entry(spec)
        dedupe_key = (entry["repo"] or str(entry["root"])).lower()
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        entries.append(entry)
    if not entries:
        sys.exit("No repositories configured.")
    return entries


REPOS = load_repos()
DEFAULT_REPO = REPOS[0]
ROOT = DEFAULT_REPO["root"] or SCRIPT_DIR


_meta_lock = threading.Lock()
_DETAIL_POOL = ThreadPoolExecutor(max_workers=8)


def _repo_key(entry):
    return (entry.get("repo") or "").lower()


def _ensure_repo_meta(entry=None):
    entry = entry or DEFAULT_REPO
    with _meta_lock:
        if not entry.get("repo") and entry.get("root"):
            rc, out, _ = run(["gh", "repo", "view", "--json", "nameWithOwner,url"], entry["root"], 30)
            if rc == 0:
                try:
                    data = json.loads(out)
                    slug = data.get("nameWithOwner", "")
                    if slug:
                        entry["repo"] = slug
                        entry["name"] = slug.split("/", 1)[1] if "/" in slug else entry["name"]
                        entry["repoUrl"] = data.get("url", "")
                except ValueError:
                    pass
        return entry.get("repo", ""), entry.get("repoUrl", "")


def _repo_cwd(entry):
    return entry["root"] if entry and entry.get("root") else SCRIPT_DIR


def _public_repo_entry(entry):
    slug, repo_url = _ensure_repo_meta(entry)
    branch = entry.get("branch", "")
    if entry.get("root"):
        rc, out, _ = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], entry["root"], 10)
        if rc == 0:
            branch = out.strip()
            entry["branch"] = branch
    return {
        "repo": slug,
        "name": entry.get("name") or (slug.split("/", 1)[1] if "/" in slug else slug),
        "repoUrl": repo_url,
        "branch": branch,
        "root": str(entry["root"]) if entry.get("root") else "",
    }


def resolve_repo_param(raw):
    """Resolve ?repo=... query param against the configured allowlist.

    Returns (entry, is_all). Raises ValueError for unknown repos.
    """
    val = (raw or "").strip()
    if not val:
        return DEFAULT_REPO, False
    if val.lower() == "all":
        return None, True
    low = val.lower()
    for entry in REPOS:
        _ensure_repo_meta(entry)
        slug_low = _repo_key(entry)
        name_low = (entry.get("name") or "").lower()
        if low == slug_low or (name_low and low == name_low):
            return entry, False
    raise ValueError("Unknown repository: %s" % val)


def get_meta(entry=None):
    repos_info = [_public_repo_entry(r) for r in REPOS]
    target = entry or DEFAULT_REPO
    info = next((r for r in repos_info if r["repo"] == target.get("repo") and r["root"] == (str(target["root"]) if target.get("root") else "")), repos_info[0])
    return {
        "repo": info["repo"],
        "repoUrl": info["repoUrl"],
        "author": AUTHOR,
        "branch": info["branch"],
        "root": info["root"],
        "repos": repos_info,
    }


def owner_repo(entry=None):
    slug, _ = _ensure_repo_meta(entry or DEFAULT_REPO)
    if not _REPO_SLUG_RE.fullmatch(slug or ""):
        raise RuntimeError("Cannot resolve owner/repo from `gh repo view`")
    return slug.split("/", 1)


def gql(query, variables, timeout=90, entry=None):
    """Run a fixed GraphQL query via `gh api graphql`. Returns (data, error)."""
    args = ["gh", "api", "graphql", "-f", "query=" + query]
    for key, value in variables.items():
        if value is None:
            continue
        if isinstance(value, int):
            args += ["-F", "%s=%d" % (key, value)]
        else:
            args += ["-f", "%s=%s" % (key, value)]
    rc, out, err = run(args, _repo_cwd(entry or DEFAULT_REPO), timeout)
    if rc != 0:
        return None, (err or out).strip() or "gh api graphql failed"
    try:
        payload = json.loads(out)
    except ValueError:
        return None, "Invalid JSON from gh api graphql"
    if payload.get("errors"):
        return None, "; ".join(e.get("message", "") for e in payload["errors"])
    return payload.get("data"), None


def parse_number(raw):
    try:
        number = int(str(raw).strip().lstrip("#"))
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 10**9 else None


# ---- shaping helpers ----------------------------------------------------------------------

_FAIL_CONCLUSIONS = {"FAILURE", "TIMED_OUT", "CANCELLED", "STARTUP_FAILURE", "ACTION_REQUIRED", "STALE"}


def normalize_checks(rollup):
    """Map statusCheckRollup entries (CheckRun / StatusContext) to {name, bucket, ...}."""
    checks = []
    for item in rollup or []:
        if item.get("__typename") == "StatusContext":
            state = (item.get("state") or "").upper()
            bucket = {"SUCCESS": "pass", "FAILURE": "fail", "ERROR": "fail"}.get(state, "pending")
            checks.append({
                "name": item.get("context") or "",
                "workflow": "",
                "bucket": bucket,
                "detail": state.lower(),
                "url": item.get("targetUrl") or "",
                "startedAt": item.get("startedAt"),
                "completedAt": None,
            })
            continue
        status = (item.get("status") or "").upper()
        conclusion = (item.get("conclusion") or "").upper()
        if status != "COMPLETED":
            bucket, detail = "pending", status.lower().replace("_", " ")
        elif conclusion == "SUCCESS":
            bucket, detail = "pass", "success"
        elif conclusion in ("NEUTRAL", "SKIPPED"):
            bucket, detail = "skipped", conclusion.lower()
        elif conclusion in _FAIL_CONCLUSIONS:
            bucket, detail = "fail", conclusion.lower().replace("_", " ")
        else:
            bucket, detail = "unknown", conclusion.lower() or "unknown"
        checks.append({
            "name": item.get("name") or "",
            "workflow": item.get("workflowName") or "",
            "bucket": bucket,
            "detail": detail,
            "url": item.get("detailsUrl") or "",
            "startedAt": item.get("startedAt"),
            "completedAt": item.get("completedAt"),
        })
    return checks


def ci_summary(rollup):
    checks = normalize_checks(rollup)
    counts = Counter(c["bucket"] for c in checks)
    if not checks:
        state = "none"
    elif counts["fail"]:
        state = "fail"
    elif counts["pending"]:
        state = "pending"
    else:
        state = "pass"
    return {"state": state, "total": len(checks), "failed": counts["fail"], "pending": counts["pending"]}


def login_of(user):
    user = user or {}
    return user.get("login") or user.get("name") or user.get("slug") or "ghost"


def slim_labels(labels):
    return [
        {"name": l.get("name") or "", "color": l.get("color") or "", "description": l.get("description") or ""}
        for l in labels or []
    ]


def list_prs(state, limit, lite=False, entry=None):
    """`gh pr list` with CI rollup; falls back to a lighter query if GitHub rejects the heavy one.

    lite=True skips the CI rollup (used for the wide fetch behind the search box)."""
    entry = entry or DEFAULT_REPO
    slug, _ = _ensure_repo_meta(entry)
    cwd = _repo_cwd(entry)
    # Most recently updated first (gh's default order is by creation time).
    base = ["gh", "pr", "list", "--state", state, "--limit", str(limit), "--search", "sort:updated-desc"]
    if slug and _REPO_SLUG_RE.fullmatch(slug):
        base += ["--repo", slug]
    if AUTHOR:
        base.append("--author=" + AUTHOR)  # `--author=` form so a value can never be read as another flag
    base.append("--json")
    ci_ok, ci_error = True, None
    if lite:
        ci_ok = False
        rc, out, err = run(base + [LIST_FIELDS_POOL], cwd, 90)
        if rc != 0:
            rc, out, err = run(base + [LIST_FIELDS_POOL], cwd, 90)  # GitHub 502s are usually transient
        if rc != 0:
            return None, (err or out).strip() or "gh pr list failed", False, None
    else:
        rc, out, err = run(base + [LIST_FIELDS], cwd, 120)
    if rc != 0:
        ci_ok, ci_error = False, (err or out).strip()
        rc, out, err = run(base + [LIST_FIELDS_LITE], cwd, 90)
        if rc != 0:
            return None, (err or out).strip() or "gh pr list failed", False, ci_error
    try:
        prs = json.loads(out)
    except ValueError:
        return None, "Invalid JSON from gh", False, ci_error
    repo_name = entry.get("name") or (slug.split("/", 1)[1] if "/" in slug else slug)
    for pr in prs:
        pr["ci"] = ci_summary(pr.pop("statusCheckRollup", None)) if ci_ok else None
        pr["author"] = login_of(pr.get("author"))
        pr["labels"] = slim_labels(pr.get("labels"))
        pr["assignees"] = [login_of(a) for a in pr.get("assignees") or []]
        pr["reviewRequests"] = [login_of(r) for r in pr.get("reviewRequests") or []]
        pr["repo"] = slug
        pr["repoName"] = repo_name
    return prs, None, ci_ok, ci_error


def list_prs_all(state, limit, lite=False):
    """Fetch PRs across all configured repositories in parallel and merge by updatedAt desc."""
    if len(REPOS) == 1:
        prs, err, ci_ok, ci_err = list_prs(state, limit, lite, REPOS[0])
        return prs, err, ci_ok, ci_err, {}
    futures = [(entry, _DETAIL_POOL.submit(list_prs, state, limit, lite, entry)) for entry in REPOS]
    combined = []
    repo_errors = {}
    any_ok = False
    any_ci_ok = False
    ci_errors = []
    for entry, fut in futures:
        slug, _ = _ensure_repo_meta(entry)
        label = slug or entry.get("name") or str(entry.get("root") or "repo")
        prs, err, ci_ok, ci_err = fut.result()
        if err:
            repo_errors[label] = err
            continue
        any_ok = True
        if ci_ok:
            any_ci_ok = True
        elif ci_err:
            ci_errors.append("%s: %s" % (label, ci_err))
        combined.extend(prs or [])
    if not any_ok:
        first_err = "; ".join("%s: %s" % (k, v) for k, v in repo_errors.items()) or "gh pr list failed"
        return None, first_err, False, None, repo_errors
    combined.sort(key=lambda p: p.get("updatedAt") or "", reverse=True)
    return combined[:limit], None, any_ci_ok, ("; ".join(ci_errors) if ci_errors else None), repo_errors


_avatar_cache = {}
_avatar_lock = threading.Lock()
_MAX_AVATAR_CACHE = 500


def _remember_avatar(avatars, actor):
    if not isinstance(actor, dict):
        return
    login = actor.get("login")
    url = actor.get("avatarUrl")
    if login and url:
        if avatars is not None:
            avatars[login] = url
        with _avatar_lock:
            if len(_avatar_cache) >= _MAX_AVATAR_CACHE and login not in _avatar_cache:
                _avatar_cache.pop(next(iter(_avatar_cache)))
            _avatar_cache[login] = url


def fetch_threads(number, entry=None):
    entry = entry or DEFAULT_REPO
    owner, repo = owner_repo(entry)
    data, error = gql(THREADS_QUERY, {"owner": owner, "repo": repo, "n": number}, entry=entry)
    if error:
        return [], 0, error, {}
    pr = (data.get("repository") or {}).get("pullRequest") or {}
    avatars = {}
    _remember_avatar(avatars, pr.get("author"))
    for item in (pr.get("comments") or {}).get("nodes") or []:
        _remember_avatar(avatars, item.get("author"))
    for item in (pr.get("reviews") or {}).get("nodes") or []:
        _remember_avatar(avatars, item.get("author"))
    block = pr.get("reviewThreads") or {"totalCount": 0, "nodes": []}
    threads = []
    for node in block["nodes"]:
        for c in node["comments"]["nodes"]:
            _remember_avatar(avatars, c.get("author"))
        threads.append({
            "resolved": node["isResolved"],
            "outdated": node["isOutdated"],
            "path": node.get("path") or "",
            "line": node.get("line"),
            "startLine": node.get("startLine"),
            "originalLine": node.get("originalLine"),
            "side": node.get("diffSide") or "RIGHT",
            "resolvedBy": login_of(node.get("resolvedBy")) if node.get("resolvedBy") else "",
            "commentsTotal": node["comments"]["totalCount"],
            "comments": [
                {
                    "author": login_of(c.get("author")),
                    "body": c.get("body") or "",
                    "createdAt": c.get("createdAt"),
                    "url": c.get("url") or "",
                    "diffHunk": c.get("diffHunk") or "",
                    "reviewId": ((c.get("pullRequestReview") or {}).get("id")) or "",
                }
                for c in node["comments"]["nodes"]
            ],
        })
    return threads, block["totalCount"], None, avatars


def _who(node):
    node = node or {}
    return node.get("login") or node.get("name") or ""


def fetch_timeline(number, entry=None):
    """Return (events, error). Events are flat dicts; commits become type 'commit'."""
    entry = entry or DEFAULT_REPO
    owner, repo = owner_repo(entry)
    events = []
    after = None
    for _ in range(5):  # up to 500 events
        data, error = gql(TIMELINE_QUERY, {"owner": owner, "repo": repo, "n": number, "after": after}, entry=entry)
        if error:
            return events, error
        block = ((data.get("repository") or {}).get("pullRequest") or {}).get("timelineItems") or {}
        for n in block.get("nodes") or []:
            kind = n.get("__typename")
            _remember_avatar(None, n.get("actor"))
            ev = {"type": kind, "at": n.get("createdAt"), "actor": _who(n.get("actor"))}
            if kind in ("LabeledEvent", "UnlabeledEvent"):
                lab = n.get("label") or {}
                ev.update(label=lab.get("name") or "", color=lab.get("color") or "")
            elif kind in ("AssignedEvent", "UnassignedEvent"):
                ev["target"] = _who(n.get("assignee"))
            elif kind in ("ReviewRequestedEvent", "ReviewRequestRemovedEvent"):
                ev["target"] = _who(n.get("requestedReviewer"))
            elif kind == "PullRequestCommit":
                c = n.get("commit") or {}
                for a in (c.get("authors") or {}).get("nodes") or []:
                    _remember_avatar(None, a.get("user"))
                authors = [(_who(a.get("user")) or a.get("name") or "") for a in (c.get("authors") or {}).get("nodes") or []]
                ev.update(at=c.get("committedDate"), actor=authors[0] if authors else "", authors=authors,
                          sha=c.get("abbreviatedOid") or "", headline=c.get("messageHeadline") or "",
                          url=c.get("url") or "")
            elif kind == "HeadRefForcePushedEvent":
                ev.update(before=(n.get("beforeCommit") or {}).get("abbreviatedOid") or "",
                          after=(n.get("afterCommit") or {}).get("abbreviatedOid") or "")
            elif kind == "HeadRefDeletedEvent":
                ev["ref"] = n.get("headRefName") or ""
            elif kind == "MergedEvent":
                ev.update(ref=n.get("mergeRefName") or "", sha=(n.get("commit") or {}).get("abbreviatedOid") or "")
            elif kind == "RenamedTitleEvent":
                ev.update(before=n.get("previousTitle") or "", after=n.get("currentTitle") or "")
            elif kind in ("MilestonedEvent", "DemilestonedEvent"):
                ev["target"] = n.get("milestoneTitle") or ""
            elif kind == "BaseRefChangedEvent":
                ev.update(before=n.get("previousRefName") or "", after=n.get("currentRefName") or "")
            events.append(ev)
        info = block.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return events, None
        after = info.get("endCursor")
    return events, None


def fetch_pr_detail(number, entry=None):
    """Combine `gh pr view` (body, status, CI, reviews, conversation) with review threads."""
    entry = entry or DEFAULT_REPO
    slug, _ = _ensure_repo_meta(entry)
    view_cmd = ["gh", "pr", "view", str(number), "--json", VIEW_FIELDS]
    if slug and _REPO_SLUG_RE.fullmatch(slug):
        view_cmd += ["--repo", slug]
    view_future = _DETAIL_POOL.submit(run, view_cmd, _repo_cwd(entry), 60)
    threads_future = _DETAIL_POOL.submit(fetch_threads, number, entry)
    timeline_future = _DETAIL_POOL.submit(fetch_timeline, number, entry)
    rc, out, err = view_future.result()
    threads, threads_total, threads_error, avatars = threads_future.result()
    events, events_error = timeline_future.result()
    if rc != 0:
        return None, (err or out).strip() or "gh pr view failed"
    try:
        pr = json.loads(out)
    except ValueError:
        return None, "Invalid JSON from gh pr view"
    keep = (
        "number", "title", "body", "state", "isDraft", "url", "createdAt", "updatedAt", "mergedAt", "closedAt",
        "mergeable", "mergeStateStatus", "reviewDecision", "headRefName", "baseRefName",
        "additions", "deletions", "changedFiles",
    )
    detail = {k: pr.get(k) for k in keep}
    detail["commitCount"] = len(pr.get("commits") or [])
    detail["author"] = login_of(pr.get("author"))
    detail["assignees"] = [login_of(a) for a in pr.get("assignees") or []]
    detail["labels"] = slim_labels(pr.get("labels"))
    detail["reviewRequests"] = [login_of(r) for r in pr.get("reviewRequests") or []]
    detail["latestReviews"] = [
        {"author": login_of(r.get("author")), "state": r.get("state"), "submittedAt": r.get("submittedAt")}
        for r in pr.get("latestReviews") or []
    ]
    detail["reviews"] = [
        {
            "id": r.get("id") or "",
            "author": login_of(r.get("author")),
            "state": r.get("state"),
            "body": r.get("body") or "",
            "submittedAt": r.get("submittedAt"),
            "url": r.get("url") or "",
        }
        for r in pr.get("reviews") or []
    ]
    detail["comments"] = [
        {
            "author": login_of(c.get("author")),
            "body": c.get("body") or "",
            "createdAt": c.get("createdAt"),
            "url": c.get("url") or "",
        }
        for c in pr.get("comments") or []
    ]
    detail["checks"] = normalize_checks(pr.get("statusCheckRollup"))
    detail["repo"] = slug
    detail["repoName"] = entry.get("name") or (slug.split("/", 1)[1] if "/" in slug else slug)
    detail["threads"] = threads
    detail["threadsTotal"] = threads_total
    detail["threadsError"] = threads_error
    detail["events"] = events
    detail["eventsError"] = events_error
    with _avatar_lock:
        merged_avatars = dict(_avatar_cache)
    merged_avatars.update(avatars)
    detail["avatars"] = merged_avatars
    return detail, None


class Handler(BaseHTTPRequestHandler):
    server_version = "PRDashboard/3.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[pr-dashboard] %s\n" % (fmt % args))

    # ---- helpers -------------------------------------------------------
    def _send(self, status, body, ctype):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status, payload):
        self._send(status, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8")

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        return host in ("%s:%d" % (HOST, PORT), "localhost:%d" % PORT)

    # ---- open a GitHub link in the system browser -----------------------
    def do_POST(self):
        if not self._host_ok():
            return self._json(403, {"error": "Invalid Host header"})
        origin = self.headers.get("Origin")
        if origin and origin not in ("http://%s:%d" % (HOST, PORT), "http://localhost:%d" % PORT):
            return self._json(403, {"error": "Invalid Origin"})
        if urlparse(self.path).path != "/api/open":
            return self._json(404, {"error": "Not found"})
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json(415, {"error": "JSON required"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 4096:
                return self._json(413, {"error": "Bad body size"})
            url = str((json.loads(self.rfile.read(length)) or {}).get("url") or "")
        except (ValueError, AttributeError):
            return self._json(400, {"error": "Invalid body"})
        try:
            browser = open_in_browser(url)
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        except OSError as exc:
            return self._json(500, {"error": "Could not start a browser: %s" % exc})
        return self._json(200, {"ok": True, "browser": browser})

    # ---- routes (GET) --------------------------------------------------
    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"error": "Invalid Host header"})
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/":
            return self._send(200, INDEX_HTML_BYTES, "text/html; charset=utf-8")
        if url.path == "/api/meta":
            raw_repo = query.get("repo", [""])[0]
            try:
                entry, is_all = resolve_repo_param(raw_repo)
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(200, get_meta(None if is_all else entry))
        if url.path == "/api/prs":
            return self._api_prs(query)
        if url.path == "/api/pr":
            return self._api_pr(query)
        return self._json(404, {"error": "Not found"})

    def _api_prs(self, query):
        state = (query.get("state", ["open"])[0] or "open").lower()
        if state not in VALID_STATES:
            return self._json(400, {"error": "Invalid state"})
        try:
            limit = max(1, min(500, int(query.get("limit", ["20"])[0])))
        except ValueError:
            limit = 20
        lite = query.get("lite", [""])[0] == "1"
        try:
            entry, is_all = resolve_repo_param(query.get("repo", [""])[0])
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        if is_all:
            prs, error, ci_ok, ci_error, repo_errors = list_prs_all(state, limit, lite)
            repo_label = "all"
        else:
            prs, error, ci_ok, ci_error = list_prs(state, limit, lite, entry)
            repo_errors = {}
            repo_label = _ensure_repo_meta(entry)[0]
        if error:
            return self._json(502, {"error": error})
        with _avatar_lock:
            avatars_snapshot = dict(_avatar_cache)
        return self._json(200, {
            "prs": prs,
            "state": state,
            "limit": limit,
            "repo": repo_label,
            "ciAvailable": ci_ok,
            "ciError": ci_error,
            "repoErrors": repo_errors,
            "avatars": avatars_snapshot,
        })

    def _api_pr(self, query):
        number = parse_number(query.get("number", [""])[0])
        if number is None:
            return self._json(400, {"error": "Invalid PR number"})
        try:
            entry, is_all = resolve_repo_param(query.get("repo", [""])[0])
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        if is_all:
            return self._json(400, {"error": "Specific repo required for /api/pr"})
        try:
            pr, error = fetch_pr_detail(number, entry)
        except RuntimeError as exc:
            return self._json(502, {"error": str(exc)})
        if error:
            return self._json(502, {"error": error})
        return self._json(200, pr)


INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PR Dashboard</title>
<style>
:root {
  --bg: #0d1117; --panel: #161b22; --panel2: #1c2230; --border: #30363d; --text: #e6edf3;
  --cardb: #30363d99; --muted: #8b949e; --accent: #58a6ff; --green: #3fb950; --red: #f85149; --purple: #a371f7;
  --yellow: #d29922; --gray: #6e7681; --tabsH: 41px;
  --add-bg: rgba(46,160,67,.18); --add-fg: #7ee787; --del-bg: rgba(248,81,73,.18); --del-fg: #ffa198;
  --hunk-bg: rgba(56,139,253,.12);
}
* { box-sizing: border-box; }
/* Thin dark scrollbars (Chromium); 5px keeps them out of the way in a narrow pane. */
::-webkit-scrollbar { width: 5px; height: 5px; }
::-webkit-scrollbar-thumb { background: #3d444d; border-radius: 3px; }
::-webkit-scrollbar-thumb:hover { background: #57606a; }
::-webkit-scrollbar-track, ::-webkit-scrollbar-corner { background: transparent; }
html, body { height: 100%; }
body { margin: 0; background: var(--bg); color: var(--text); display: flex; flex-direction: column;
  font: 12px/1.5 -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif; }
header.bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 10px 14px;
  background: var(--panel); border-bottom: 1px solid var(--border); }
input, select, button { background: var(--bg); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 6px 10px; font: inherit; }
input:focus, select:focus, button:focus-visible { outline: 2px solid var(--accent); outline-offset: -1px; }
input[type=search] { flex: 1 1 200px; min-width: 150px; }
/* Own arrow so it can sit a little inside the border (the native one hugs the edge). */
select { text-overflow: ellipsis; appearance: none; -webkit-appearance: none; padding-right: 28px;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' viewBox='0 0 10 6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%238b949e' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E");
  background-repeat: no-repeat; background-position: right 11px center; background-size: 10px 6px; }
#fState { flex: none; }
button { cursor: pointer; }
button:hover { background: var(--panel2); }
button:disabled { opacity: .5; cursor: default; }
main { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(320px, 420px) 1fr; }
#list { overflow: auto; border-right: 1px solid var(--border); }
#detail { overflow: auto; min-width: 0; scroll-padding-top: var(--tabsH); }
.count { padding: 8px 14px; color: var(--muted); font-size: 11px; border-bottom: 1px solid var(--border);
  position: sticky; top: 0; background: var(--bg); z-index: 1; display: flex; justify-content: space-between; gap: 8px; }
.pr { padding: 10px 14px; border-bottom: 1px solid var(--border); cursor: pointer; }
.pr:hover { background: var(--panel); }
.pr.active { background: var(--panel2); box-shadow: inset 3px 0 0 var(--accent); }
.row1 { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.pr .num { color: var(--muted); font-variant-numeric: tabular-nums; }
.pr .title { margin: 3px 0; font-weight: 600; word-break: break-word; }
.meta { color: var(--muted); font-size: 11px; display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
.branch, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }
.add { color: var(--green); } .del { color: var(--red); }
.badge { display: inline-flex; align-items: center; gap: 5px; padding: 1px 8px; border-radius: 999px;
  font-size: 10px; font-weight: 600; border: 1px solid currentColor; line-height: 16px; white-space: nowrap; }
.badge::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.c-green { color: var(--green); } .c-red { color: var(--red); } .c-purple { color: var(--purple); }
.c-yellow { color: var(--yellow); } .c-gray { color: var(--gray); } .c-blue { color: var(--accent); }
.dot { width: 10px; height: 10px; border-radius: 50%; background: currentColor; flex: none; display: inline-block; }
.lbl { display: inline-block; padding: 0 8px; border-radius: 999px; font-size: 10px; font-weight: 600; line-height: 16px; }
.labels { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
.empty, .error { padding: 24px 16px; color: var(--muted); }
.error { color: var(--del-fg); white-space: pre-wrap; }
.more { padding: 8px 16px; }

/* ---- detail header, tabs ---- */
.dtop { padding: 8px 14px 6px; background: var(--panel); }
.drow { display: flex; align-items: center; gap: 8px; min-width: 0; }
.dtop h2 { margin: 0; flex: 1 1 auto; min-width: 0; font-size: 14px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dtop h2 .n { color: var(--muted); font-weight: 400; }
.dtop .meta { font-size: 11.5px; margin-top: 4px; flex-wrap: nowrap; min-width: 0; }
.hpill { flex: none; display: inline-flex; }
.dtop .spill { padding: 1px 10px 1px 7px; font-size: 11.5px; line-height: 18px; }
.dtop .drow .ib { padding: 3px 6px; flex: none; }
.spill { display: inline-flex; align-items: center; gap: 5px; padding: 3px 12px 3px 9px; border-radius: 999px;
  font-size: 12px; font-weight: 600; color: #fff; line-height: 18px; }
.bg-green { background: #238636; } .bg-purple { background: #8957e5; } .bg-red { background: #da3633; } .bg-gray { background: #6e7681; }
.mline { display: flex; align-items: center; flex-wrap: nowrap; gap: 4px; color: var(--muted); min-width: 0; white-space: nowrap; }
.mline > b { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.mline .bchip { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.mline b { color: var(--text); font-weight: 600; }
.bchip { background: #388bfd26; color: var(--accent); border-radius: 6px; padding: 1px 6px; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
a.btn { display: inline-block; text-decoration: none; background: var(--bg); color: var(--text);
  border: 1px solid var(--border); border-radius: 6px; padding: 5px 10px; font-size: 11.5px; }
a.btn:hover { background: var(--panel2); }
a.lnk { color: var(--accent); text-decoration: none; } a.lnk:hover { text-decoration: underline; }
.ico { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; flex: none; }
.ib { display: inline-flex; align-items: center; justify-content: center; padding: 4px 7px; line-height: 1; }
.mk { display: inline-flex; align-items: center; }
.ilink { display: inline-flex; align-items: center; color: var(--muted); }
.ilink:hover { color: var(--accent); text-decoration: none; }
.cp.ib { padding: 2px 4px; }
.spin .ico { animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.ftool button.ib { padding: 3px 7px; }
.back { display: none; }
.dhead { position: sticky; top: 0; z-index: 5; background: var(--panel); }
.tabs { display: flex; gap: 2px; padding: 0 12px;
  background: var(--panel); border-bottom: 1px solid var(--border); }
.tab { background: none; border: 0; border-bottom: 2px solid transparent; border-radius: 0; padding: 6px 12px; color: var(--muted); }
.tab:hover { background: none; color: var(--text); }
.tab.active { color: var(--text); border-bottom-color: #f78166; font-weight: 600; }
.tab .cnt { margin-left: 6px; padding: 0 7px; border-radius: 999px; background: var(--panel2); font-size: 10px; }
.pane[hidden] { display: none; }
.md, .cm, .ch { user-select: text; }
.cp { margin-left: auto; background: none; border: 0; color: var(--muted); padding: 0 4px; font-size: 10px; }
.cp:hover { background: none; color: var(--text); text-decoration: underline; }

/* ---- conversation layout ---- */
.convwrap { container-type: inline-size; }
.conv { display: grid; gap: 14px; padding: 16px; grid-template-columns: minmax(0, 1fr);
  grid-template-areas: "labels" "desc" "tl"; align-items: start; }
.cfchip { flex: none; display: inline-flex; align-items: center; gap: 4px; margin-left: 6px; padding: 0 7px; border-radius: 999px;
  border: 1px solid #f8514966; background: #f851491a; color: var(--red); font-size: 10.5px; line-height: 16px; }
.conflictbox { display: flex; gap: 10px; align-items: flex-start; margin-top: 12px; padding: 10px 12px; border: 1px solid #f8514966;
  border-radius: 4px; background: #f851490d; font-size: 12px; }
.conflictbox .cfic { color: var(--red); display: inline-flex; flex: none; margin-top: 1px; }
.conflictbox .meta { margin-top: 2px; }
.labelsrow { grid-area: labels; min-width: 0; display: flex; align-items: center; gap: 8px; }
.labelsrow .labels { margin-top: 0; }
.labelsrow .tagic { color: var(--muted); display: inline-flex; flex: none; }
.desc { grid-area: desc; min-width: 0; }
.tlcol { grid-area: tl; min-width: 0; }
.side { grid-area: side; min-width: 0; }
.card { border: 1px solid var(--cardb); border-radius: 4px; margin-bottom: 14px; background: var(--bg); overflow: hidden; }
.card > .ch { padding: 8px 12px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
  border-bottom: 1px solid var(--cardb); background: var(--panel); font-size: 11.5px; }
.card > .ch.only { border-bottom: 0; }
.path { word-break: break-all; min-width: 0; }
.cm { padding: 10px 12px; border-bottom: 1px solid var(--border); }
.cm:last-child { border-bottom: 0; }
.cm .who { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; flex-wrap: wrap; font-size: 11.5px; }
.cm .who b { font-weight: 600; }
.nodesc { color: var(--muted); font-style: italic; }
details.resolvedbox { margin-bottom: 14px; border: 1px solid var(--cardb); border-radius: 4px; background: var(--bg); }
details.resolvedbox > summary { cursor: pointer; list-style: none; font-size: 11px; padding: 5px 10px; display: flex; align-items: center; gap: 8px; min-width: 0;
  background: var(--panel); border-radius: 3px; }
details.resolvedbox > summary::-webkit-details-marker { display: none; }
details.resolvedbox > summary::before { content: "\25B8"; color: var(--muted); flex: none; }
details.resolvedbox[open] > summary::before { content: "\25BE"; }
details.resolvedbox[open] > summary { border-bottom: 1px solid var(--cardb); border-radius: 3px 3px 0 0; }
details.revbox > summary .rtext { flex: none; color: var(--muted); }
details.revbox > summary .meta { flex: none; display: inline; }
.revgroup > .revthreads { margin-left: 22px; }
details.revbox[open] > summary .snip { display: none; }
details.revbox > summary .revacts { display: none; margin-left: auto; gap: 6px; align-items: center; flex: none; }
details.revbox[open] > summary .revacts { display: inline-flex; }
details.revbox > summary .snip { flex: 1 1 60px; min-width: 0; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
details.resolvedbox > summary .path { flex: 0 1 auto; min-width: 0; display: flex; white-space: nowrap; overflow: hidden; }
details.resolvedbox > summary .pdir { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
details.resolvedbox > summary .pbase { flex: none; }
details.resolvedbox > summary b { flex: 0 1 auto; font-weight: 600; max-width: 40%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rpill { flex: none; border: 1px solid var(--border); border-radius: 999px; padding: 0 7px; font-size: 10px; line-height: 15px; color: var(--muted); }
.code details.resolvedbox.inl { margin: 6px 12px 8px 64px; font-family: -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif; font-size: 11.5px; }
details.resolvedbox .resby { padding: 6px 12px 0; word-break: break-all; }
details.resolvedbox > .card { margin: 0; border: 0; border-radius: 0; }
.hunk { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; overflow-x: auto;
  border-bottom: 1px solid var(--border); }
.ev { display: flex; gap: 10px; align-items: flex-start; margin: 0 0 14px; padding-left: 4px; font-size: 11.5px; color: var(--muted); }
.evic { flex: none; width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center;
  background: var(--panel2); color: var(--muted); border: 1px solid var(--border); }
.evic[class*="bg-"] { color: #fff; border-color: transparent; }
.evtx { min-width: 0; padding-top: 3px; line-height: 1.9; word-break: break-word; }
.evtx b { color: var(--text); font-weight: 600; }
.evtx .meta { display: inline; }
.evtx .bchip { margin: 0 1px; }
.evold { opacity: .7; }
.evcommits { margin: 0 0 14px 4px; border-left: 2px solid var(--border); padding-left: 12px; font-size: 11.5px; }
.evch { display: flex; align-items: center; gap: 6px; color: var(--muted); margin-bottom: 4px; }
.evcm { display: flex; gap: 8px; align-items: baseline; padding: 3px 0; min-width: 0; }
.evcm .who { color: var(--muted); flex: none; max-width: 28%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.evcm .msg { flex: 1 1 auto; min-width: 0; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.evcm .sha { color: var(--muted); flex: none; }
.evcm .meta { flex: none; }
.aitag { border: 1px solid var(--border); border-radius: 999px; padding: 0 6px; font-size: 10px; line-height: 15px; color: var(--muted); }
.hunk .hw { width: max-content; min-width: 100%; }
.hunk .ln { min-width: 0; }

/* ---- sidebar ---- */
.side .sec { padding: 12px 0; border-bottom: 1px solid var(--border); }
.side .sec:first-child { padding-top: 0; }
.side h4 { margin: 0 0 8px; font-size: 11px; font-weight: 600; color: var(--muted); }
.checksbox { margin-top: 8px; border-top: 1px solid var(--border); }
.side.checksbox .sec, .side.checksbox .sec:first-child { border-bottom: 0; padding-top: 12px; }
.chkhead { margin-bottom: 2px; }
.chkic { display: inline-flex; }
.chkic.c-gray { color: var(--muted); }
.side .none { color: var(--muted); font-size: 11.5px; }
.person { display: flex; gap: 8px; align-items: center; padding: 2px 0; font-size: 11.5px; }
.person .st { margin-left: auto; color: var(--muted); font-size: 11px; text-align: right; }
.sidechk { display: flex; gap: 8px; align-items: center; padding: 3px 0; font-size: 11.5px; }
.sidechk .nm { flex: 1; min-width: 0; word-break: break-word; }
.sidechk .wf { color: var(--muted); }
.sidechk .dur { color: var(--muted); white-space: nowrap; }
.sec details > summary { cursor: pointer; color: var(--muted); font-size: 11px; padding: 4px 0; }

/* ---- markdown ---- */
.md { word-break: break-word; font-size: 12px; }
.md > :first-child { margin-top: 0; } .md > :last-child { margin-bottom: 0; }
.md h1, .md h2, .md h3, .md h4, .md h5, .md h6 { margin: 16px 0 8px; font-weight: 600; line-height: 1.3; }
.md h1 { font-size: 1.5em; border-bottom: 1px solid var(--border); padding-bottom: .25em; }
.md h2 { font-size: 1.3em; border-bottom: 1px solid var(--border); padding-bottom: .25em; }
.md h3 { font-size: 1.15em; } .md h4, .md h5, .md h6 { font-size: 1em; }
.md p { margin: 0 0 10px; }
.md ul, .md ol { margin: 0 0 10px; padding-left: 24px; }
.md li { margin: 2px 0; }
.md li.task { list-style: none; margin-left: -20px; }
.md li.task input { margin-right: 6px; vertical-align: middle; padding: 0; }
.md code { background: rgba(110,118,129,.35); border-radius: 4px; padding: .1em .35em; font-size: 85%;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.md pre { background: var(--panel); border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px;
  overflow: auto; margin: 0 0 10px; max-height: 420px; }
.md pre code { background: none; padding: 0; font-size: 11px; white-space: pre; }
.md pre[data-lang]::before { content: attr(data-lang); display: block; color: var(--muted); font-size: 10px; margin-bottom: 4px; }
.md blockquote { margin: 0 0 10px; padding: 0 12px; color: var(--muted); border-left: 3px solid var(--border); }
.md hr { border: 0; border-top: 1px solid var(--border); margin: 14px 0; }
.md a { color: var(--accent); text-decoration: none; } .md a:hover { text-decoration: underline; }
.md .tablewrap { overflow-x: auto; margin: 0 0 10px; }
.md table { border-collapse: collapse; }
.md th, .md td { border: 1px solid var(--border); padding: 4px 10px; text-align: left; vertical-align: top; }
.md th { background: var(--panel); }

/* ---- files changed ---- */
.ftool { position: sticky; top: var(--tabsH); z-index: 4; background: var(--panel); border-bottom: 1px solid var(--border);
  padding: 8px 16px; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; font-size: 11.5px; }
.ftool .sp { flex: 1; }
.ftool label { display: inline-flex; gap: 6px; align-items: center; color: var(--muted); cursor: pointer; }
.ftool input[type=checkbox] { padding: 0; }
.ftool button { padding: 3px 10px; font-size: 11px; }
details.flist { border-bottom: 1px solid var(--border); }
details.flist > summary { cursor: pointer; padding: 8px 16px; color: var(--muted); font-size: 11.5px; }
.flist .scroll { max-height: 260px; overflow: auto; padding: 0 16px 10px; }
.fdir { color: var(--muted); font-size: 10px; margin-top: 6px; word-break: break-all; }
.frow { display: flex; gap: 8px; align-items: center; padding: 2px 0 2px 10px; cursor: pointer; font-size: 11.5px; }
.frow:hover { background: var(--panel); }
.frow .fn { flex: 1; min-width: 0; word-break: break-all; }
details.file { border-bottom: 1px solid var(--border); }
details.file > summary { cursor: pointer; padding: 7px 16px; background: var(--panel); display: flex; gap: 10px;
  align-items: center; list-style: none; }
details.file > summary::-webkit-details-marker { display: none; }
details.file > summary::before { content: "\25B8"; color: var(--muted); }
details.file[open] > summary::before { content: "\25BE"; }
.fname { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11.5px; word-break: break-all; flex: 1; }
.code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }
.seg { overflow-x: auto; }
.ln { display: flex; min-width: max-content; white-space: pre; }
.ln .g { width: 48px; flex: none; text-align: right; padding-right: 8px; color: var(--gray); user-select: none; }
.ln .s { width: 16px; flex: none; text-align: center; user-select: none; }
.ln .t { padding-right: 16px; }
.ln.a { background: var(--add-bg); color: var(--add-fg); }
.ln.d { background: var(--del-bg); color: var(--del-fg); }
.ln.h { background: var(--hunk-bg); color: var(--accent); }
.ln.m { color: var(--muted); }
.code .card.inl { margin: 8px 12px 10px 64px; font-family: -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif; font-size: 11.5px; }
.code .card.inl .md { font-size: 11.5px; }
.flash { box-shadow: 0 0 0 2px var(--yellow); }
.note { padding: 6px 16px; color: var(--muted); font-size: 11px; border-bottom: 1px solid var(--border); }

#toast { position: fixed; right: 16px; bottom: 16px; max-width: 520px; background: var(--panel2);
  border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; display: none; z-index: 10;
  white-space: pre-wrap; box-shadow: 0 8px 24px rgba(0,0,0,.5); }
#toast.ok { border-color: var(--green); } #toast.err { border-color: var(--red); }

@media (max-width: 800px) {
  /* Narrow pane: one screen at a time (list, or detail with a Back button). */
  header.bar { padding: 6px 10px; gap: 6px; }
  input, select, button { padding: 4px 8px; }
  select { padding-right: 26px; background-position: right 9px center; }
  input[type=search] { min-width: 0; flex: 1 1 0; }
  main { grid-template-columns: 1fr; }
  #detail { display: none; }
  main.detail-open #list { display: none; }
  main.detail-open #detail { display: block; }
  .back { display: inline-flex; }
  .dtop { padding: 8px 12px 6px; }
  .conv { padding: 10px 12px; }
  .code .card.inl, .code details.resolvedbox.inl { margin-left: 12px; }
}
</style>
</head>
<body>
<header class="bar">
  <input type="search" id="q" placeholder="Search by number, title or branch" autocomplete="off">
  <select id="fState" title="State">
    <option value="open">open</option><option value="merged">merged</option>
    <option value="closed">closed</option><option value="all">all</option>
  </select>
</header>
<main>
  <section id="list"></section>
  <section id="detail"><div class="empty">Select a pull request on the left.</div></section>
</main>
<div id="toast"></div>
<script>
"use strict";
const $ = (s) => document.querySelector(s);
const PAGE = 20;
const INITIAL_LINES = 1200;
const S = {
  prs: [], ciAvailable: true, selected: null, detail: null, tab: "conv", limit: PAGE,
  meta: { repo: "", branch: "" }, listReq: 0, detailReq: 0, diffReq: 0,
  diffFor: null, files: null, filesStale: true, listScroll: 0, navList: [], navIdx: -1, extra: {}, lastLoad: 0,
  pool: null, poolState: "", poolLoading: false, poolReq: 0, 
};
const POOL_LIMIT = 300;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function toast(msg, kind, ms) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = kind || "";
  t.style.display = "block";
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.style.display = "none"; }, ms || 4000);
}

async function api(url) {
  const res = await fetch(url);
  let data = null;
  try { data = await res.json(); } catch (e) { /* non-JSON body */ }
  if (!res.ok) throw new Error((data && data.error) || ("HTTP " + res.status));
  return data;
}

function relTime(iso) {
  if (!iso) return "";
  const sec = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (sec < 60) return "just now";
  if (sec < 3600) return Math.floor(sec / 60) + "m ago";
  if (sec < 86400) return Math.floor(sec / 3600) + "h ago";
  if (sec < 86400 * 60) return Math.floor(sec / 86400) + "d ago";
  return new Date(iso).toLocaleDateString();
}

function timeEl(iso) {
  const s = el("span", "", relTime(iso));
  if (iso) s.title = new Date(iso).toLocaleString();
  return s;
}

function fmtDur(a, b) {
  if (!a || !b) return "";
  const sec = Math.max(0, Math.round((new Date(b) - new Date(a)) / 1000));
  if (sec < 60) return sec + "s";
  const m = Math.floor(sec / 60);
  return m < 60 ? m + "m " + (sec % 60) + "s" : Math.floor(m / 60) + "h " + (m % 60) + "m";
}

function extLink(text, url, cls) {
  const a = el("a", cls || "lnk", text);
  // GitHub links are intercepted by the click handler below and opened in the system browser (Edge).
  if (/^https?:\/\//i.test(url || "")) a.href = url;
  return a;
}

async function openExternal(url) {
  try {
    const r = await fetch("/api/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || "HTTP " + r.status);
  } catch (e) {
    toast("Could not open the link in the system browser.\n" + e.message, "err", 5000);
  }
}

// Any link to github.com (buttons, markdown links) opens in the system browser instead of inside this pane.
function githubTarget(e) {
  const a = e.target && e.target.closest && e.target.closest("a[href]");
  if (!a) return null;
  try {
    const u = new URL(a.href);
    return u.protocol === "https:" && u.hostname === "github.com" ? u.href : null;
  } catch (err) { return null; }
}
document.addEventListener("click", (e) => {
  if (e.button !== 0) return;
  const url = githubTarget(e);
  if (!url) return;
  e.preventDefault();
  openExternal(url);
});
document.addEventListener("auxclick", (e) => {
  if (e.button !== 1) return;
  const url = githubTarget(e);
  if (!url) return;
  e.preventDefault();
  openExternal(url);
});

function badge(text, color) { return el("span", "badge c-" + color, text); }
function dot(color) { return el("span", "dot c-" + color); }

// Monochrome line icons (24x24 grid), drawn with DOM APIs.
const SVG_NS = "http://www.w3.org/2000/svg";
const USER_BODY = "M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2";
const ICONS = {
  back: [["path", { d: "M19 12H5M12 19l-7-7 7-7" }]],
  external: [["path", { d: "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" }], ["path", { d: "M15 3h6v6M10 14L21 3" }]],
  github: [["path", { d: "M9 19c-5 1.5-5-2.5-7-3m14 6v-3.87a3.37 3.37 0 0 0-.94-2.61c3.14-.35 6.44-1.54 6.44-7A5.44 5.44 0 0 0 20 4.77 5.07 5.07 0 0 0 19.91 1S18.73.65 16 2.48a13.38 13.38 0 0 0-7 0C6.27.65 5.09 1 5.09 1A5.07 5.07 0 0 0 5 4.77a5.44 5.44 0 0 0-1.5 3.78c0 5.42 3.3 6.61 6.44 7A3.37 3.37 0 0 0 9 18.13V22" }]],
  copy: [["rect", { x: 9, y: 9, width: 13, height: 13, rx: 2 }], ["path", { d: "M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" }]],
  check: [["path", { d: "M20 6L9 17l-5-5" }]],
  x: [["path", { d: "M18 6L6 18M6 6l12 12" }]],
  up: [["path", { d: "M18 15l-6-6-6 6" }]],
  down: [["path", { d: "M6 9l6 6 6-6" }]],
  bottom: [["path", { d: "M12 3v13M6 11l6 6 6-6M5 21h14" }]],
  refresh: [["path", { d: "M23 4v6h-6M1 20v-6h6" }], ["path", { d: "M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" }]],
  pr: [["circle", { cx: 18, cy: 18, r: 3 }], ["circle", { cx: 6, cy: 6, r: 3 }], ["path", { d: "M13 6h3a2 2 0 0 1 2 2v7M6 9v12" }]],
  merge: [["circle", { cx: 18, cy: 18, r: 3 }], ["circle", { cx: 6, cy: 6, r: 3 }], ["path", { d: "M6 21V9a9 9 0 0 0 9 9" }]],
  checkCircle: [["path", { d: "M22 11.08V12a10 10 0 1 1-5.93-9.14" }], ["path", { d: "M22 4L12 14.01l-3-3" }]],
  xCircle: [["circle", { cx: 12, cy: 12, r: 10 }], ["path", { d: "M15 9l-6 6M9 9l6 6" }]],
  clock: [["circle", { cx: 12, cy: 12, r: 10 }], ["path", { d: "M12 6v6l4 2" }]],
  minusCircle: [["circle", { cx: 12, cy: 12, r: 10 }], ["path", { d: "M8 12h8" }]],
  userCheck: [["path", { d: USER_BODY }], ["circle", { cx: 8.5, cy: 7, r: 4 }], ["path", { d: "M17 11l2 2 4-4" }]],
  userX: [["path", { d: USER_BODY }], ["circle", { cx: 8.5, cy: 7, r: 4 }], ["path", { d: "M18 8l5 5M23 8l-5 5" }]],
  user: [["path", { d: USER_BODY }], ["circle", { cx: 8.5, cy: 7, r: 4 }]],
  tag: [["path", { d: "M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" }], ["circle", { cx: 7, cy: 7, r: 1.2 }]],
  commit: [["circle", { cx: 12, cy: 12, r: 4 }], ["path", { d: "M1.05 12H8M16 12h6.95" }]],
  eye: [["path", { d: "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" }], ["circle", { cx: 12, cy: 12, r: 3 }]],
  edit: [["path", { d: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" }]],
  trash: [["path", { d: "M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" }]],
  flag: [["path", { d: "M4 22V4M4 4h13l-2 4 2 4H4" }]],
  warn: [["path", { d: "M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01" }]],
  branch: [["path", { d: "M6 3v12" }], ["circle", { cx: 18, cy: 6, r: 3 }], ["circle", { cx: 6, cy: 18, r: 3 }], ["path", { d: "M18 9a9 9 0 0 1-9 9" }]],
};

function icon(name, size) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", String(size || 14));
  svg.setAttribute("height", String(size || 14));
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "ico");
  ICONS[name].forEach(([tag, attrs]) => {
    const n = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs).forEach((k) => n.setAttribute(k, String(attrs[k])));
    svg.appendChild(n);
  });
  return svg;
}

function iconButton(name, label, cls) {
  const b = el("button", cls || "");
  b.type = "button";
  b.title = label;
  b.setAttribute("aria-label", label);
  b.appendChild(icon(name));
  return b;
}

function iconLink(name, label, url, cls) {
  const a = extLink("", url, cls || "lnk ilink");
  a.title = label;
  a.setAttribute("aria-label", label);
  a.appendChild(icon(name, 13));
  return a;
}

function mark(name, color, label) {
  const s = el("span", "mk c-" + color);
  s.title = label;
  s.setAttribute("aria-label", label);
  s.appendChild(icon(name, 14));
  return s;
}

// Icon-only status marks for the PR list (tooltips carry the wording).
function stateIcon(pr) {
  const st = (pr.state || "").toUpperCase();
  if (pr.isDraft) return mark("pr", "gray", "draft");
  if (st === "MERGED") return mark("merge", "purple", "merged");
  if (st === "CLOSED") return mark("pr", "red", "closed");
  return mark("pr", "green", "open");
}

function ciIcon(pr) {
  if (!S.ciAvailable || !pr.ci) return null;
  const m = {
    pass: ["checkCircle", "green", "CI passed"], fail: ["xCircle", "red", "CI failed"],
    pending: ["clock", "yellow", "CI pending"], none: ["minusCircle", "gray", "no CI"],
  }[pr.ci.state];
  return m ? mark(m[0], m[1], m[2]) : null;
}

// An open PR whose branch can no longer be merged cleanly into its base.
function hasConflict(pr) {
  return (pr.state || "").toUpperCase() === "OPEN" && (pr.mergeable === "CONFLICTING" || pr.mergeStateStatus === "DIRTY");
}

function conflictIcon(pr) {
  return hasConflict(pr) ? mark("warn", "red", "merge conflicts") : null;
}

function reviewIcon(decision) {
  const m = {
    APPROVED: ["userCheck", "green", "approved"], CHANGES_REQUESTED: ["userX", "red", "changes requested"],
    REVIEW_REQUIRED: ["user", "yellow", "review required"],
  }[decision];
  return m ? mark(m[0], m[1], m[2]) : null;
}

function stateBadge(pr) {
  const st = (pr.state || "").toUpperCase();
  const frag = document.createDocumentFragment();
  frag.appendChild(badge(st.toLowerCase(), { OPEN: "green", MERGED: "purple", CLOSED: "red" }[st] || "gray"));
  if (pr.isDraft) frag.appendChild(badge("draft", "gray"));
  return frag;
}

// Solid GitHub-style state pill for the detail header.
function statePill(pr) {
  const st = (pr.state || "").toUpperCase();
  let name = "pr", color = "green", text = "Open";
  if (pr.isDraft) { color = "gray"; text = "Draft"; }
  else if (st === "MERGED") { name = "merge"; color = "purple"; text = "Merged"; }
  else if (st === "CLOSED") { color = "red"; text = "Closed"; }
  const s = el("span", "spill bg-" + color);
  s.appendChild(icon(name, 14));
  s.appendChild(document.createTextNode(text));
  return s;
}

// GitHub label chip: real hex colour, text colour chosen for contrast.
function labelChip(l) {
  const c = /^[0-9a-fA-F]{6}$/.test(l.color || "") ? l.color : "6e7681";
  const r = parseInt(c.slice(0, 2), 16), g = parseInt(c.slice(2, 4), 16), b = parseInt(c.slice(4, 6), 16);
  const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  const e = el("span", "lbl", l.name);
  e.style.background = "#" + c;
  e.style.color = lum > 0.6 ? "#1f2328" : "#ffffff";
  if (l.description) e.title = l.description;
  return e;
}

// ---------------------------------------------------------------- markdown
function cleanHtml(s) {
  const tags = "details|summary|picture|source|img|strong|b|em|i|p|div|span|a|sub|sup|ul|ol|li|hr|h[1-6]|blockquote|table|thead|tbody|tr|td|th|code|pre|kbd";
  return (s || "")
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<picture[\s\S]*?<\/picture>/gi, "")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<li(\s[^>]*)?>/gi, "\n- ")
    .replace(new RegExp("</?(?:" + tags + ")(?:\\s[^>]*)?/?>", "gi"), "")
    .replace(/\n{3,}/g, "\n\n");
}
function cleanBody(s) { return cleanHtml(s).trim(); }

const INLINE_SRC = /(`+)([\s\S]*?[^`])\1(?!`)|\*\*([^*\n][\s\S]*?)\*\*|~~([^~\n]+?)~~|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>\]]*[^\s<>\].,;:!?)"'])|(?<![\w*])\*([^\s*][^*\n]*?)\*(?![\w*])/.source;

function inlineMd(parent, text) {
  const re = new RegExp(INLINE_SRC, "g");
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
    if (m[1]) parent.appendChild(el("code", "", m[2]));
    else if (m[3] !== undefined) { const s = el("strong"); inlineMd(s, m[3]); parent.appendChild(s); }
    else if (m[4] !== undefined) { const s = el("del"); inlineMd(s, m[4]); parent.appendChild(s); }
    else if (m[5] !== undefined) { const a = extLink("", m[6], ""); inlineMd(a, m[5]); parent.appendChild(a); }
    else if (m[7] !== undefined) parent.appendChild(extLink(m[7], m[7], ""));
    else if (m[8] !== undefined) { const s = el("em"); inlineMd(s, m[8]); parent.appendChild(s); }
    last = re.lastIndex;
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
}

const RE_FENCE = /^\s*(`{3,}|~{3,})\s*([^\s`]*)\s*$/;
const RE_HEAD = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const RE_HR = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const RE_LI = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const RE_QUOTE = /^\s{0,3}>/;
const RE_TSEP = /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function splitRow(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  // Split on unescaped pipes, but keep pipes inside a backtick code span.
  const cells = [];
  let cur = "";
  for (let i = 0; i < s.length; ) {
    const ch = s[i];
    if (ch === "\\" && i + 1 < s.length) { cur += ch + s[i + 1]; i += 2; continue; }
    if (ch === "`") {
      let n = 1;
      while (s[i + n] === "`") n++;
      const ticks = "`".repeat(n);
      const close = s.indexOf(ticks, i + n);
      if (close !== -1) {
        cur += s.slice(i, close + n);
        i = close + n;
        continue;
      }
      cur += ticks;
      i += n;
      continue;
    }
    if (ch === "|") { cells.push(cur); cur = ""; i++; continue; }
    cur += ch;
    i++;
  }
  cells.push(cur);
  return cells.map((c) => c.trim().replace(/\\\|/g, "|"));
}

function startsBlock(line, next) {
  return RE_FENCE.test(line) || RE_HEAD.test(line) || RE_HR.test(line) || RE_QUOTE.test(line) || RE_LI.test(line)
    || (line.includes("|") && next !== undefined && RE_TSEP.test(next) && next.includes("-"));
}

function mdList(lines, start, root) {
  let i = start;
  const stack = [];
  while (i < lines.length) {
    let line = lines[i];
    if (!line.trim()) {
      let j = i;
      while (j < lines.length && !lines[j].trim()) j++;
      if (j < lines.length && RE_LI.test(lines[j]) && stack.length) { i = j; continue; }
      break;
    }
    const m = RE_LI.exec(line);
    if (!m) {
      if (stack.length && /^\s{2,}\S/.test(line) && !startsBlock(line, lines[i + 1])) {
        const li = stack[stack.length - 1].li;
        li.appendChild(el("br"));
        inlineMd(li, line.trim());
        i++;
        continue;
      }
      break;
    }
    const indent = m[1].replace(/\t/g, "    ").length;
    const ordered = /\d/.test(m[2]);
    while (stack.length && indent < stack[stack.length - 1].indent) stack.pop();
    let top = stack[stack.length - 1];
    if (!top || indent > top.indent) {
      const list = el(ordered ? "ol" : "ul");
      if (top && top.li) top.li.appendChild(list); else root.appendChild(list);
      top = { indent, list, li: null };
      stack.push(top);
    }
    const li = el("li");
    let text = m[3];
    const tm = /^\[([ xX])\]\s+(.*)$/.exec(text);
    if (tm) {
      const cb = document.createElement("input");
      cb.type = "checkbox"; cb.disabled = true; cb.checked = tm[1] !== " ";
      li.className = "task";
      li.appendChild(cb);
      text = tm[2];
    }
    inlineMd(li, text);
    top.list.appendChild(li);
    top.li = li;
    i++;
  }
  return i;
}

function mdBlocks(lines, root) {
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    let m = RE_FENCE.exec(line);
    if (m) {
      const ch = m[1][0], body = [];
      i++;
      while (i < lines.length && !(RE_FENCE.test(lines[i]) && lines[i].trim()[0] === ch && !RE_FENCE.exec(lines[i])[2])) { body.push(lines[i]); i++; }
      i++;
      const pre = el("pre");
      if (m[2]) pre.dataset.lang = m[2];
      pre.appendChild(el("code", "", body.join("\n")));
      root.appendChild(pre);
      continue;
    }
    m = RE_HEAD.exec(line);
    if (m) { const h = el("h" + m[1].length); inlineMd(h, m[2]); root.appendChild(h); i++; continue; }
    if (RE_HR.test(line)) { root.appendChild(el("hr")); i++; continue; }
    if (RE_QUOTE.test(line)) {
      const q = [];
      while (i < lines.length && RE_QUOTE.test(lines[i])) { q.push(lines[i].replace(/^\s{0,3}>\s?/, "")); i++; }
      const bq = el("blockquote");
      mdBlocks(q, bq);
      root.appendChild(bq);
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && RE_TSEP.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      const wrap = el("div", "tablewrap"), table = el("table");
      const head = el("tr");
      splitRow(line).forEach((c) => { const th = el("th"); inlineMd(th, c); head.appendChild(th); });
      table.appendChild(head);
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        const tr = el("tr");
        splitRow(lines[i]).forEach((c) => { const td = el("td"); inlineMd(td, c); tr.appendChild(td); });
        table.appendChild(tr);
        i++;
      }
      wrap.appendChild(table);
      root.appendChild(wrap);
      continue;
    }
    if (RE_LI.test(line)) { i = mdList(lines, i, root); continue; }
    const p = el("p");
    let first = true;
    while (i < lines.length && lines[i].trim() && (first || !startsBlock(lines[i], lines[i + 1]))) {
      if (!first) p.appendChild(el("br"));
      inlineMd(p, lines[i].trim());
      first = false;
      i++;
    }
    root.appendChild(p);
  }
}

function renderMarkdown(src) {
  const root = el("div", "md");
  mdBlocks(mdSource(src).split("\n"), root);
  return root;
}

// Markdown source with GitHub's HTML wrappers stripped (outside fenced code), ready to paste elsewhere.
function mdSource(src) {
  const text = String(src || "").replace(/\r\n?/g, "\n");
  const parts = text.split(/(^```[^\n]*\n[\s\S]*?\n```[ \t]*$)/m);
  return parts.map((p, idx) => (idx % 2 ? p : cleanHtml(p))).join("").trim();
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (e) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
    ta.remove();
    return ok;
  }
}

function copyMd(src) { return copyButton(() => mdSource(src), "Copy markdown"); }

function copyButton(getText, label) {
  const b = iconButton("copy", label, "cp ib");
  b.addEventListener("click", async () => {
    const ok = await copyText(getText());
    b.textContent = "";
    b.appendChild(icon(ok ? "check" : "x"));
    b.style.color = ok ? "var(--green)" : "var(--red)";
    b.title = ok ? "Copied" : "Copy failed";
    setTimeout(() => { b.textContent = ""; b.appendChild(icon("copy")); b.style.color = ""; b.title = label; }, 1500);
  });
  return b;
}

// ---------------------------------------------------------------- list
function getFilters() {
  return {
    q: $("#q").value.trim().toLowerCase().replace(/^#/, ""),
  };
}

function matches(pr, f) {
  if (f.q) {
    const hay = [String(pr.number), pr.title || "", pr.headRefName || "", pr.baseRefName || ""].join("\n").toLowerCase();
    if (!hay.includes(f.q)) return false;
  }
  return true;
}

// While searching, the box looks through a wider (lighter) set of PRs than the 20 shown by default.
function searching() { return !!getFilters().q; }
function poolFresh() { return !!S.pool && S.poolState === $("#fState").value; }
function sourcePRs() { return searching() && poolFresh() ? S.pool : S.prs; }
function findPR(n) {
  return S.prs.find((p) => p.number === n) || (S.pool || []).find((p) => p.number === n) || S.extra[n];
}

async function loadPool() {
  const state = $("#fState").value;
  const my = ++S.poolReq;
  S.poolLoading = true;
  renderList();
  try {
    const data = await api("/api/prs?lite=1&state=" + encodeURIComponent(state) + "&limit=" + POOL_LIMIT);
    if (my !== S.poolReq) return;
    S.pool = data.prs;
    S.poolState = state;
  } catch (e) {
    if (my !== S.poolReq) return;
    toast("Could not search all pull requests, showing only the loaded ones.\n" + e.message, "err", 6000);
  }
  S.poolLoading = false;
  renderList();
}

function numberQuery() {
  const m = /^\d{1,7}$/.exec(getFilters().q);
  return m ? parseInt(m[0], 10) : 0;
}

// Typing a PR number finds that PR directly, even if it is older than anything fetched for the list.
const numMiss = new Set();
async function lookupNumber() {
  const n = numberQuery();
  if (!n || findPR(n) || numMiss.has(n)) return;
  try { S.extra[n] = pseudoPr(await api("/api/pr?number=" + n)); } catch (e) { numMiss.add(n); return; }
  if (numberQuery() === n) renderList();
}

function applySearch() {
  if (searching() && !poolFresh() && !S.poolLoading) loadPool();
  else renderList();
  lookupNumber();
}

function statNode(pr) {
  const stat = el("span");
  stat.appendChild(el("span", "add", "+" + pr.additions));
  stat.appendChild(document.createTextNode(" "));
  stat.appendChild(el("span", "del", "-" + pr.deletions));
  stat.appendChild(document.createTextNode(" · " + pr.changedFiles + (pr.changedFiles === 1 ? " file" : " files")));
  return stat;
}

function renderList() {
  const box = $("#list");
  const keepScroll = box.scrollTop;
  box.textContent = "";
  const f = getFilters();
  const src = sourcePRs();
  const shown = src.filter((p) => matches(p, f));
  const hit = numberQuery() && S.extra[numberQuery()];
  if (hit && !shown.some((p) => p.number === hit.number) && (!S.meta.author || hit.author === S.meta.author)
      && ($("#fState").value === "all" || String(hit.state).toLowerCase() === $("#fState").value)) shown.unshift(hit);
  const head = el("div", "count");
  const wide = src !== S.prs;
  head.appendChild(el("span", "", (S.meta.repo ? S.meta.repo + (S.meta.author ? " · " + S.meta.author : "") + "   " : "") + shown.length + " / " + src.length + " PRs"
    + (S.poolLoading ? "   searching all..." : wide && src.length >= POOL_LIMIT ? "   (latest " + POOL_LIMIT + ")" : "")));
  if (!S.ciAvailable) head.appendChild(el("span", "", "CI unavailable (GitHub error), press Refresh"));
  box.appendChild(head);
  if (!shown.length) { box.appendChild(el("div", "empty", "No pull requests match the filters.")); }
  const frag = document.createDocumentFragment();
  shown.forEach((pr) => {
    const item = el("div", "pr" + (S.selected === pr.number ? " active" : ""));
    item.dataset.number = String(pr.number);
    item.tabIndex = 0;
    const row1 = el("div", "row1");
    row1.appendChild(el("span", "num", "#" + pr.number));
    row1.appendChild(stateIcon(pr));
    const ci = ciIcon(pr);
    if (ci) row1.appendChild(ci);
    const rv = reviewIcon(pr.reviewDecision);
    if (rv) row1.appendChild(rv);
    const cf = conflictIcon(pr);
    if (cf) row1.appendChild(cf);
    item.appendChild(row1);
    item.appendChild(el("div", "title", pr.title));
    const meta = el("div", "meta");
    meta.appendChild(el("span", "", pr.author));
    meta.appendChild(el("span", "branch", pr.headRefName + " → " + pr.baseRefName));
    if (typeof pr.additions === "number") meta.appendChild(statNode(pr));
    const upd = el("span", "", "updated ");
    upd.appendChild(timeEl(pr.updatedAt));
    meta.appendChild(upd);
    item.appendChild(meta);
    if (pr.labels && pr.labels.length) {
      const lw = el("div", "labels");
      pr.labels.forEach((l) => lw.appendChild(labelChip(l)));
      item.appendChild(lw);
    }
    frag.appendChild(item);
  });
  box.appendChild(frag);
  if (!wide && S.prs.length >= S.limit) {
    const more = el("div", "more");
    const b = el("button", "", "Load " + PAGE + " more (currently " + S.prs.length + ")");
    b.type = "button";
    b.addEventListener("click", () => { S.limit += PAGE; loadPRs(); });
    more.appendChild(b);
    box.appendChild(more);
  }
  box.scrollTop = keepScroll;
}

async function loadPRs(silent) {
  const my = ++S.listReq;
  const box = $("#list");
  if (!silent) {
    box.textContent = "";
    box.appendChild(el("div", "empty", "Loading pull requests (limit " + S.limit + ")..."));
  }
  try {
    const data = await api("/api/prs?state=" + encodeURIComponent($("#fState").value) + "&limit=" + S.limit);
    if (my !== S.listReq) return;
    S.prs = data.prs;
    S.pool = null;
    S.ciAvailable = data.ciAvailable;
    S.lastLoad = Date.now();
    applySearch();
    if (!data.ciAvailable && !silent) toast("CI status is unavailable for this request (GitHub API error).\n" + (data.ciError || ""), "err", 7000);
  } catch (e) {
    if (my !== S.listReq || silent) return;
    box.textContent = "";
    box.appendChild(el("div", "error", "Failed to load pull requests:\n" + e.message));
  }
}

// ---------------------------------------------------------------- detail shell
const TABS = [["conv", "Conversation"], ["files", "Files changed"]];

function renderShell(pr) {
  const box = $("#detail");
  box.textContent = "";
  const head = el("div", "dhead");
  head.id = "dhead";
  const top = el("div", "dtop");
  const row = el("div", "drow");
  const back = iconButton("back", "Back to list", "back ib");
  back.addEventListener("click", goBack);
  row.appendChild(back);
  const pill = el("span", "hpill");
  pill.id = "hpill";
  row.appendChild(pill);
  const h = el("h2");
  h.title = pr.title + " #" + pr.number;
  h.appendChild(document.createTextNode(pr.title + " "));
  h.appendChild(el("span", "n", "#" + pr.number));
  row.appendChild(h);
  row.appendChild(iconLink("github", "Open on GitHub", pr.url, "btn ib"));
  const bt = iconButton("bottom", "Scroll to bottom (CI checks)", "ib");
  bt.addEventListener("click", () => box.scrollTo({ top: box.scrollHeight, behavior: "smooth" }));
  row.appendChild(bt);
  const rf = iconButton("refresh", "Refresh this pull request", "ib");
  rf.addEventListener("click", () => refreshCurrent(rf));
  row.appendChild(rf);
  top.appendChild(row);
  const meta = el("div", "meta");
  meta.id = "hmeta";
  top.appendChild(meta);
  head.appendChild(top);

  const tabs = el("div", "tabs");
  tabs.id = "tabs";
  TABS.forEach(([key, label]) => {
    const b = el("button", "tab", label);
    b.type = "button";
    b.dataset.tab = key;
    const n = el("span", "cnt");
    n.hidden = true;
    b.appendChild(n);
    b.addEventListener("click", () => showTab(key));
    tabs.appendChild(b);
  });
  head.appendChild(tabs);
  box.appendChild(head);
  TABS.forEach(([key]) => {
    const p = el("div", "pane");
    p.id = "pane-" + key;
    box.appendChild(p);
  });
  renderHeaderMeta(pr);
  setTabCount("files", pr.changedFiles);
  syncTabsHeight();
  showTab(S.tab);
}

function syncTabsHeight() {
  const t = $("#dhead");
  if (t && t.offsetHeight) document.documentElement.style.setProperty("--tabsH", t.offsetHeight + "px");
}

function renderHeaderMeta(pr) {
  const meta = $("#hmeta");
  if (!meta) return;
  const d = S.detail || pr;
  meta.textContent = "";
  const pill = $("#hpill");
  if (pill) { pill.textContent = ""; pill.appendChild(statePill(d)); }
  const n = d.commitCount;
  const merged = (d.state || "").toUpperCase() === "MERGED";
  const line = el("span", "mline");
  line.appendChild(el("b", "", pr.author));
  let verb = merged ? " merged " : " wants to merge ";
  if (typeof n === "number") verb += n + (n === 1 ? " commit" : " commits");
  else verb += "changes";
  line.appendChild(document.createTextNode(verb + " into "));
  const bc = el("span", "branch bchip", pr.baseRefName); bc.title = pr.baseRefName;
  line.appendChild(bc);
  line.appendChild(document.createTextNode(" from "));
  const hc = el("span", "branch bchip", pr.headRefName); hc.title = pr.headRefName;
  line.appendChild(hc);
  line.appendChild(copyButton(() => pr.headRefName, "Copy branch name"));
  if (hasConflict(d)) {
    const cf = el("span", "cfchip");
    cf.title = "This branch has conflicts that must be resolved";
    cf.appendChild(icon("warn", 12));
    cf.appendChild(document.createTextNode("Conflicts"));
    line.appendChild(cf);
  }
  meta.appendChild(line);
}

function showTab(key) {
  S.tab = key;
  saveHash();
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === key));
  TABS.forEach(([k]) => { const p = $("#pane-" + k); if (p) p.hidden = k !== key; });
  if (key === "files") {
    if (S.diffFor !== S.selected) loadDiff();
    else if (S.filesStale) maybeRenderFiles();
  }
}

function setTabCount(key, n) {
  const b = document.querySelector('.tab[data-tab="' + key + '"] .cnt');
  if (!b) return;
  b.hidden = n === null || n === undefined;
  b.textContent = String(n);
}

function showList() {
  $("main").classList.remove("detail-open");
  $("#list").scrollTop = S.listScroll || 0;
}

// Nothing selected: back to the list view, and the URL no longer names a PR.
function deselect() {
  S.selected = null;
  S.detail = null;
  S.detailReq++;
  document.querySelectorAll(".pr.active").forEach((n) => n.classList.remove("active"));
  const box = $("#detail");
  box.textContent = "";
  box.appendChild(el("div", "empty", "Select a pull request on the left."));
  showList();
}

// The in-app Back button behaves like the browser's: it steps to the previous URL when this page pushed one.
function goBack() {
  if (history.state && history.state.pr) { history.back(); return; }
  deselect();
  saveHash();
}

// ---------------------------------------------------------------- conversation
const REVIEW_INFO = {
  APPROVED: ["approved these changes", "green"],
  CHANGES_REQUESTED: ["requested changes", "red"],
  COMMENTED: ["reviewed", "blue"],
  DISMISSED: ["had a review dismissed", "gray"],
};

function isBot(login) {
  return /copilot|\[bot\]$|^devin-ai|^github-actions$/i.test(login || "");
}

function authorName(login) {
  const b = el("b", "", login);
  if (!isBot(login)) return b;
  const f = document.createDocumentFragment();
  f.appendChild(b);
  f.appendChild(el("span", "aitag", /copilot/i.test(login) ? "AI" : "bot"));
  return f;
}

function commentBlock(c) {
  const cm = el("div", "cm");
  const who = el("div", "who");
  who.appendChild(authorName(c.author));
  const when = el("span", "meta"); when.appendChild(timeEl(c.createdAt)); who.appendChild(when);
  if (c.url) who.appendChild(iconLink("external", "View on GitHub", c.url));
  if (cleanBody(c.body)) who.appendChild(copyMd(c.body));
  cm.appendChild(who);
  const body = cleanBody(c.body);
  if (body) cm.appendChild(renderMarkdown(c.body)); else cm.appendChild(el("div", "nodesc", "(no text)"));
  return cm;
}

// Last few lines of the thread's diff hunk, with old/new line numbers, so the comment has its code context.
function hunkNode(hunk) {
  const raw = (hunk || "").replace(/\n+$/, "").split("\n");
  let o = 0, n = 0;
  const rows = [];
  raw.forEach((l) => {
    if (l.startsWith("@@")) {
      const m = /^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(l);
      if (m) { o = parseInt(m[1], 10); n = parseInt(m[2], 10); }
      return;
    }
    if (l === "" || l.startsWith("\\")) return;
    if (l.startsWith("+")) rows.push({ k: "a", g1: "", g2: String(n++), s: "+", t: l.slice(1) });
    else if (l.startsWith("-")) rows.push({ k: "d", g1: String(o++), g2: "", s: "-", t: l.slice(1) });
    else rows.push({ k: "", g1: String(o++), g2: String(n++), s: "", t: l.replace(/^ /, "") });
  });
  if (!rows.length) return null;
  const box = el("div", "hunk");
  const inner = el("div", "hw");
  rows.slice(-4).forEach((r) => inner.appendChild(lineEl(r)));
  box.appendChild(inner);
  return box;
}

function threadLoc(t) {
  const n = t.line || t.originalLine;
  return t.path + (n ? ":" + n : "");
}

function threadNode(t, opts) {
  opts = opts || {};
  const card = el("div", "card thr" + (t.resolved ? " resolved" : "") + (opts.inline ? " inl" : ""));
  if (!opts.noHead) {
    const h = el("div", "ch");
    h.appendChild(badge(t.resolved ? "resolved" : "unresolved", t.resolved ? "green" : "yellow"));
    if (t.outdated) h.appendChild(badge("outdated", "gray"));
    if (!opts.inline) h.appendChild(el("span", "mono path", threadLoc(t)));
    if (t.resolved && t.resolvedBy) h.appendChild(el("span", "meta", "resolved by " + t.resolvedBy));
    card.appendChild(h);
  }
  if (opts.hunk && t.comments.length) {
    const hk = hunkNode(t.comments[0].diffHunk);
    if (hk) card.appendChild(hk);
  }
  t.comments.forEach((c) => card.appendChild(commentBlock(c)));
  if (t.commentsTotal > t.comments.length) card.appendChild(el("div", "cm meta", (t.commentsTotal - t.comments.length) + " more comments not shown"));
  return card;
}

function threadSnippet(t) {
  const first = t.comments[0];
  const text = cleanBody(first ? first.body : "").replace(/\s+/g, " ");
  return text.length > 90 ? text.slice(0, 90) + "..." : text;
}

// A resolved thread is one collapsed line (who + start of the comment); open it to read the whole thread.
function resolvedThread(t, opts) {
  opts = opts || {};
  const det = el("details", "resolvedbox" + (opts.inline ? " inl" : ""));
  const sm = el("summary");
  const first = t.comments[0];
  // Tooltip carries who and what, so the bar itself stays a single short line.
  sm.title = (first ? first.author + ": " : "") + threadSnippet(t);
  if (!opts.inline) {
    // Folder part shrinks first, so "file:line" stays visible in a narrow pane.
    const full = threadLoc(t);
    const cut = full.lastIndexOf("/") + 1;
    const loc = el("span", "mono path");
    loc.title = full;
    if (cut) loc.appendChild(el("span", "pdir", full.slice(0, cut)));
    loc.appendChild(el("span", "pbase", full.slice(cut)));
    sm.appendChild(loc);
  } else if (first) {
    sm.appendChild(el("b", "", first.author));
  }
  sm.appendChild(el("span", "rpill", "Resolved"));
  if (t.outdated) sm.appendChild(el("span", "rpill", "Outdated"));
  det.appendChild(sm);
  const info = [];
  if (!opts.inline && first) info.push(first.author);
  if (t.resolvedBy) info.push("resolved by " + t.resolvedBy);
  if (info.length) det.appendChild(el("div", "meta resby", info.join("  \u00b7  ")));
  det.appendChild(threadNode(t, { hunk: !!opts.hunk, noHead: true }));
  return det;
}

function threadEl(t, opts) {
  return t.resolved ? resolvedThread(t, opts) : threadNode(t, opts);
}

function timelineThread(t) {
  return threadEl(t, { hunk: true });
}

// ---- timeline events (labels, assignees, review requests, commits, pushes, state changes) ----
const EV_ICON = {
  LabeledEvent: ["tag", ""], UnlabeledEvent: ["tag", ""],
  AssignedEvent: ["user", ""], UnassignedEvent: ["user", ""],
  ReviewRequestedEvent: ["eye", ""], ReviewRequestRemovedEvent: ["eye", ""],
  HeadRefForcePushedEvent: ["up", ""], HeadRefDeletedEvent: ["trash", ""], HeadRefRestoredEvent: ["refresh", ""],
  MergedEvent: ["merge", "purple"], ClosedEvent: ["xCircle", "red"], ReopenedEvent: ["pr", "green"],
  RenamedTitleEvent: ["edit", ""], ReadyForReviewEvent: ["checkCircle", "green"], ConvertToDraftEvent: ["pr", "gray"],
  MilestonedEvent: ["flag", ""], DemilestonedEvent: ["flag", ""], BaseRefChangedEvent: ["edit", ""],
};

function evRow(iconName, color, build) {
  const row = el("div", "ev");
  const ic = el("span", "evic" + (color ? " bg-" + color : ""));
  ic.appendChild(icon(iconName, 13));
  row.appendChild(ic);
  const tx = el("div", "evtx");
  build(tx);
  row.appendChild(tx);
  return row;
}

function evActor(tx, name) { tx.appendChild(el("b", "", name || "ghost")); tx.appendChild(document.createTextNode(" ")); }
function evText(tx, t) { tx.appendChild(document.createTextNode(t)); }
function evTime(tx, iso) { tx.appendChild(document.createTextNode(" ")); const w = el("span", "meta"); w.appendChild(timeEl(iso)); tx.appendChild(w); }
function evCode(tx, t) { tx.appendChild(el("span", "branch bchip", t)); }

function labelGroupRow(evs) {
  const added = evs.filter((e) => e.type === "LabeledEvent");
  const removed = evs.filter((e) => e.type === "UnlabeledEvent");
  return evRow("tag", "", (tx) => {
    evActor(tx, evs[0].actor);
    const chips = (list) => list.forEach((e, i) => { if (i) evText(tx, " "); tx.appendChild(labelChip({ name: e.label, color: e.color })); });
    if (added.length) { evText(tx, "added "); chips(added); }
    if (added.length && removed.length) evText(tx, " and ");
    if (removed.length) { evText(tx, "removed "); chips(removed); }
    evText(tx, evs.length === 1 ? " label" : " labels");
    evTime(tx, evs[0].at);
  });
}

function eventRow(e, d) {
  const ic = EV_ICON[e.type] || ["pr", ""];
  return evRow(ic[0], ic[1], (tx) => {
    evActor(tx, e.actor);
    switch (e.type) {
      case "AssignedEvent":
        if (e.target === e.actor) evText(tx, "self-assigned this");
        else { evText(tx, "assigned "); tx.appendChild(el("b", "", e.target)); }
        break;
      case "UnassignedEvent":
        if (e.target === e.actor) evText(tx, "removed their assignment");
        else { evText(tx, "unassigned "); tx.appendChild(el("b", "", e.target)); }
        break;
      case "ReviewRequestedEvent":
        if (e.target) { evText(tx, "requested a review from "); tx.appendChild(el("b", "", e.target)); } else evText(tx, "requested a review");
        break;
      case "ReviewRequestRemovedEvent":
        if (e.target) { evText(tx, "removed the review request for "); tx.appendChild(el("b", "", e.target)); } else evText(tx, "removed a review request");
        break;
      case "HeadRefForcePushedEvent":
        evText(tx, "force-pushed the "); evCode(tx, d.headRefName);
        evText(tx, " branch from "); evCode(tx, e.before || "?"); evText(tx, " to "); evCode(tx, e.after || "?");
        break;
      case "HeadRefDeletedEvent": evText(tx, "deleted the "); evCode(tx, e.ref || d.headRefName); evText(tx, " branch"); break;
      case "HeadRefRestoredEvent": evText(tx, "restored the "); evCode(tx, d.headRefName); evText(tx, " branch"); break;
      case "MergedEvent":
        evText(tx, "merged " + (e.sha ? "commit " : "this "));
        if (e.sha) evCode(tx, e.sha);
        evText(tx, " into "); evCode(tx, e.ref || d.baseRefName);
        break;
      case "ClosedEvent": evText(tx, "closed this"); break;
      case "ReopenedEvent": evText(tx, "reopened this"); break;
      case "RenamedTitleEvent":
        evText(tx, "changed the title ");
        tx.appendChild(el("s", "evold", e.before)); evText(tx, " "); tx.appendChild(el("b", "", e.after));
        break;
      case "ReadyForReviewEvent": evText(tx, "marked this pull request as ready for review"); break;
      case "ConvertToDraftEvent": evText(tx, "marked this pull request as a draft"); break;
      case "MilestonedEvent": evText(tx, "added this to the "); tx.appendChild(el("b", "", e.target)); evText(tx, " milestone"); break;
      case "DemilestonedEvent": evText(tx, "removed this from the "); tx.appendChild(el("b", "", e.target)); evText(tx, " milestone"); break;
      case "BaseRefChangedEvent": evText(tx, "changed the base branch from "); evCode(tx, e.before); evText(tx, " to "); evCode(tx, e.after); break;
      default: evText(tx, e.type);
    }
    evTime(tx, e.at);
  });
}

function commitGroupNode(commits) {
  const box = el("div", "evcommits");
  const head = el("div", "evch");
  head.appendChild(icon("commit", 13));
  head.appendChild(document.createTextNode(" " + commits.length + (commits.length === 1 ? " commit" : " commits")));
  box.appendChild(head);
  commits.forEach((c) => {
    const row = el("div", "evcm");
    row.appendChild(el("span", "who", c.actor || ""));
    const msg = extLink(c.headline || "(no message)", c.url, "lnk msg");
    msg.title = c.headline || "";
    row.appendChild(msg);
    row.appendChild(el("span", "branch sha", c.sha));
    const w = el("span", "meta"); w.appendChild(timeEl(c.at)); row.appendChild(w);
    box.appendChild(row);
  });
  return box;
}

// Merge adjacent events of the same kind: label changes by one actor within two minutes, and runs of commits.
function coalesce(items, d) {
  const out = [];
  items.forEach((it) => {
    const last = out[out.length - 1];
    const e = it.ev;
    const isLab = e && (e.type === "LabeledEvent" || e.type === "UnlabeledEvent");
    if (e && e.type === "PullRequestCommit") {
      if (last && last.commits) last.commits.push(e);
      else out.push({ t: it.t, commits: [e] });
    } else if (isLab) {
      const le = last && last.labels && last.labels[0];
      if (le && le.actor === e.actor && Math.abs(new Date(e.at) - new Date(le.at)) < 120000) last.labels.push(e);
      else out.push({ t: it.t, labels: [e] });
    } else out.push(it);
  });
  return out.map((it) => {
    if (it.commits) return { t: it.t, node: () => commitGroupNode(it.commits) };
    if (it.labels) return { t: it.t, node: () => labelGroupRow(it.labels) };
    if (it.ev) return { t: it.t, node: () => eventRow(it.ev, d) };
    return it;
  });
}

function reviewSnippet(r) {
  const first = cleanBody(r.body).split("\n").map((l) => l.trim().replace(/^#+\s*/, "").replace(/[*_`]/g, "")).find((l) => l) || "";
  return first.length > 80 ? first.slice(0, 80) + "..." : first;
}

// Bot reviews (Copilot) are long; show one bar and open it to read.
// Review threads are shown under the review that holds their first comment (like GitHub), indented.
function reviewNode(r, threads) {
  const base = isBot(r.author) ? collapsedReview(r) : reviewCard(r);
  if (!threads || !threads.length) return base;
  const g = el("div", "revgroup");
  g.appendChild(base);
  const box = el("div", "revthreads");
  threads.forEach((t) => box.appendChild(timelineThread(t)));
  g.appendChild(box);
  return g;
}

function collapsedReview(r) {
  const det = el("details", "resolvedbox revbox");
  const sm = el("summary");
  const info = REVIEW_INFO[r.state] || [String(r.state || "").toLowerCase(), "gray"];
  sm.appendChild(dot(info[1]));
  sm.appendChild(authorName(r.author));
  sm.appendChild(el("span", "rtext", info[0]));
  const when = el("span", "meta"); when.appendChild(timeEl(r.submittedAt)); sm.appendChild(when);
  const snip = reviewSnippet(r);
  if (snip) sm.appendChild(el("span", "snip", snip));
  // Actions live in the summary (visible only while open), so the card needs no header of its own.
  const acts = el("span", "revacts");
  if (r.url) acts.appendChild(iconLink("external", "View on GitHub", r.url));
  const hasBody = cleanBody(r.body).length > 0;
  if (hasBody) acts.appendChild(copyMd(r.body));
  sm.appendChild(acts);
  det.appendChild(sm);
  if (hasBody) {
    const card = el("div", "card");
    const cm = el("div", "cm");
    cm.appendChild(renderMarkdown(r.body));
    card.appendChild(cm);
    det.appendChild(card);
  }
  return det;
}

function reviewCard(r) {
  const card = el("div", "card");
  const info = REVIEW_INFO[r.state] || [String(r.state || "").toLowerCase(), "gray"];
  const hasBody = cleanBody(r.body).length > 0;
  const ch = el("div", "ch" + (hasBody ? "" : " only"));
  ch.appendChild(dot(info[1]));
  ch.appendChild(authorName(r.author));
  ch.appendChild(el("span", "", info[0]));
  const when = el("span", "meta"); when.appendChild(timeEl(r.submittedAt)); ch.appendChild(when);
  if (r.url) ch.appendChild(iconLink("external", "View on GitHub", r.url));
  if (hasBody) ch.appendChild(copyMd(r.body));
  card.appendChild(ch);
  if (hasBody) {
    const cm = el("div", "cm");
    cm.appendChild(renderMarkdown(r.body));
    card.appendChild(cm);
  }
  return card;
}

function sideSection(title) {
  const sec = el("div", "sec");
  sec.appendChild(el("h4", "", title));
  return sec;
}

function checkRow(ck) {
  const color = { fail: "red", pending: "yellow", pass: "green", skipped: "gray", unknown: "gray" }[ck.bucket];
  const row = el("div", "sidechk");
  const d = dot(color);
  d.title = ck.bucket;
  row.appendChild(d);
  const nm = el("div", "nm");
  nm.appendChild(el("span", "", ck.name));
  if (ck.workflow) nm.appendChild(el("span", "wf", "  " + ck.workflow));
  row.appendChild(nm);
  const dur = ck.bucket === "pending" ? "running" : fmtDur(ck.startedAt, ck.completedAt);
  if (dur) row.appendChild(el("span", "dur", dur));
  if (ck.url) row.appendChild(iconLink("external", "Details", ck.url));
  return row;
}

// Labels sit above the PR description. Nothing is rendered when the PR has no labels.
function renderLabels(d) {
  if (!d.labels.length) return null;
  const row = el("div", "labelsrow");
  const ic = el("span", "tagic");
  ic.title = "Labels";
  ic.setAttribute("aria-label", "Labels");
  ic.appendChild(icon("tag", 14));
  row.appendChild(ic);
  const w = el("div", "labels");
  d.labels.forEach((l) => w.appendChild(labelChip(l)));
  row.appendChild(w);
  return row;
}

// Shown below Checks (where GitHub puts the merge box) when the branch conflicts with its base.
function renderConflict(d) {
  if (!hasConflict(d)) return null;
  const box = el("div", "conflictbox");
  const ic = el("span", "cfic"); ic.appendChild(icon("warn", 18));
  box.appendChild(ic);
  const tx = el("div", "cftx");
  tx.appendChild(el("b", "", "This branch has conflicts that must be resolved"));
  tx.appendChild(el("div", "meta", "Merge " + d.baseRefName + " into " + d.headRefName + " locally and push to resolve them."));
  box.appendChild(tx);
  return box;
}

// CI checks, shown at the very bottom of the Conversation tab (below the timeline).
function renderChecks(d) {
  const side = el("div", "side checksbox");
  const checks = d.checks || [];
  const cnt = { fail: 0, pending: 0, pass: 0, skipped: 0, unknown: 0 };
  checks.forEach((c) => { cnt[c.bucket] = (cnt[c.bucket] || 0) + 1; });
  const ci = el("div", "sec");
  const title = "Checks (" + checks.length + ")";
  const head = (color, text) => {
    const r = el("div", "row1 chkhead");
    const ic = el("span", "chkic c-" + color);
    ic.title = title;
    ic.setAttribute("aria-label", title);
    ic.appendChild(icon("branch", 14));
    r.appendChild(ic);
    r.appendChild(el("b", "", text));
    return r;
  };
  if (!checks.length) {
    const r = head("gray", "No checks reported");
    r.lastChild.className = "none";
    ci.appendChild(r);
  } else {
    const parts = [];
    if (cnt.fail) parts.push(cnt.fail + " failing");
    if (cnt.pending) parts.push(cnt.pending + " pending");
    if (cnt.pass) parts.push(cnt.pass + " successful");
    if (cnt.skipped) parts.push(cnt.skipped + " skipped");
    if (cnt.unknown) parts.push(cnt.unknown + " other");
    ci.appendChild(head(cnt.fail ? "red" : cnt.pending ? "yellow" : "green", cnt.fail ? "Some checks were not successful" : cnt.pending ? "Checks are running" : "All checks have passed"));
    ci.appendChild(el("div", "meta", parts.join(", ")));
    const rank = { fail: 0, pending: 1, unknown: 2, pass: 3, skipped: 4 };
    const sorted = [...checks].sort((a, b) => (rank[a.bucket] - rank[b.bucket]) || a.name.localeCompare(b.name));
    const attention = sorted.filter((c) => c.bucket === "fail" || c.bucket === "pending" || c.bucket === "unknown");
    const okay = sorted.filter((c) => !(c.bucket === "fail" || c.bucket === "pending" || c.bucket === "unknown"));
    const wrap = el("div"); wrap.style.marginTop = "6px";
    attention.forEach((c) => wrap.appendChild(checkRow(c)));
    if (okay.length <= 6 || !attention.length) okay.forEach((c) => wrap.appendChild(checkRow(c)));
    else {
      const det = el("details");
      det.appendChild(el("summary", "", "Show " + okay.length + " successful checks"));
      okay.forEach((c) => det.appendChild(checkRow(c)));
      wrap.appendChild(det);
    }
    ci.appendChild(wrap);
  }
  side.appendChild(ci);
  return side;
}

function renderConversation() {
  const pane = $("#pane-conv");
  if (!pane) return;
  pane.textContent = "";
  const d = S.detail;
  if (!d) return;

  const wrap = el("div", "convwrap");
  const grid = el("div", "conv");

  const labelsRow = renderLabels(d);
  if (labelsRow) grid.appendChild(labelsRow);

  const desc = el("div", "desc card");
  const dh = el("div", "ch" + "");
  dh.appendChild(el("b", "", d.author));
  dh.appendChild(el("span", "", "opened this pull request"));
  const dw = el("span", "meta"); dw.appendChild(timeEl(d.createdAt)); dh.appendChild(dw);
  if (cleanBody(d.body)) dh.appendChild(copyMd(d.body));
  desc.appendChild(dh);
  const db = el("div", "cm");
  if (cleanBody(d.body)) db.appendChild(renderMarkdown(d.body)); else db.appendChild(el("div", "nodesc", "No description provided."));
  desc.appendChild(db);
  grid.appendChild(desc);

  const items = [];
  const reviews = d.reviews.filter((r) => r.state !== "PENDING");
  const rootOf = {};   // review id -> threads whose first comment belongs to it
  const touched = {};  // review id -> has any comment (own thread or reply)
  d.threads.forEach((t) => t.comments.forEach((c, i) => {
    if (!c.reviewId) return;
    touched[c.reviewId] = true;
    if (i === 0) (rootOf[c.reviewId] = rootOf[c.reviewId] || []).push(t);
  }));
  const known = new Set(reviews.map((r) => r.id).filter(Boolean));
  reviews.forEach((r) => {
    const mine = r.id ? rootOf[r.id] : null;
    // A review with no text whose only content is replies inside other threads adds nothing of its own.
    if (r.id && !cleanBody(r.body) && touched[r.id] && !mine) return;
    items.push({ t: r.submittedAt, node: () => reviewNode(r, mine) });
  });
  d.comments.forEach((c) => items.push({ t: c.createdAt, node: () => { const card = el("div", "card"); const h = el("div", "ch"); h.appendChild(el("b", "", c.author)); h.appendChild(el("span", "", "commented")); const w = el("span", "meta"); w.appendChild(timeEl(c.createdAt)); h.appendChild(w); if (c.url) h.appendChild(iconLink("external", "View on GitHub", c.url)); if (cleanBody(c.body)) h.appendChild(copyMd(c.body)); card.appendChild(h); const cm = el("div", "cm"); if (cleanBody(c.body)) cm.appendChild(renderMarkdown(c.body)); else cm.appendChild(el("div", "nodesc", "(no text)")); card.appendChild(cm); return card; } }));
  d.threads.forEach((t) => {
    const rid = t.comments.length ? t.comments[0].reviewId : "";
    if (rid && known.has(rid)) return;  // already nested under its review
    items.push({ t: t.comments.length ? t.comments[0].createdAt : null, node: () => timelineThread(t) });
  });
  setTabCount("conv", items.length);
  const merged = items.concat((d.events || []).map((e) => ({ t: e.at, ev: e })));
  merged.sort((a, b) => new Date(a.t || 0) - new Date(b.t || 0));
  const rows = coalesce(merged, d);

  const tl = el("div", "tlcol");
  if (d.eventsError) tl.appendChild(el("div", "error", "Could not load timeline events: " + d.eventsError));
  if (d.threadsError) tl.appendChild(el("div", "error", "Could not load review threads: " + d.threadsError));
  if (d.threadsTotal > d.threads.length) tl.appendChild(el("div", "meta", "Showing the first " + d.threads.length + " of " + d.threadsTotal + " review threads."));
  if (!rows.length && !d.threadsError) tl.appendChild(el("div", "meta", "No reviews or comments yet."));
  rows.forEach((it) => tl.appendChild(it.node()));
  tl.appendChild(renderChecks(d));
  const cfBox = renderConflict(d);
  if (cfBox) tl.appendChild(cfBox);
  grid.appendChild(tl);
  wrap.appendChild(grid);
  pane.appendChild(wrap);
}

// Reload the open PR (conversation, and the diff when on that tab) and the list badges, without blanking the page.
async function refreshCurrent(btn) {
  const n = S.selected;
  if (!n) return;
  btn.disabled = true;
  btn.classList.add("spin");
  try {
    S.diffFor = null;
    loadPRs(true);
    const [ok] = await Promise.all([loadDetail(n, true), S.tab === "files" ? loadDiff() : Promise.resolve()]);
    if (ok === false) toast("Refresh failed. Check the connection to GitHub and try again.", "err", 5000);
  } finally {
    btn.disabled = false;
    btn.classList.remove("spin");
  }
}

async function loadDetail(number, silent) {
  const my = ++S.detailReq;
  const pane = $("#pane-conv");
  if (!silent) {
    S.detail = null;
    if (pane) { pane.textContent = ""; pane.appendChild(el("div", "empty", "Loading...")); }
  }
  try {
    const d = await api("/api/pr?number=" + number);
    if (my !== S.detailReq || number !== S.selected) return;
    S.detail = d;
    S.filesStale = true;
    const pr = findPR(number);
    if (pr) renderHeaderMeta(pr);
    renderConversation();
    if (S.tab === "files") maybeRenderFiles();
    return true;
  } catch (e) {
    if (my !== S.detailReq || number !== S.selected) return;
    if (silent) return false;
    if (pane) { pane.textContent = ""; pane.appendChild(el("div", "error", "Failed to load PR details:\n" + e.message)); }
  }
}

// ---------------------------------------------------------------- files changed
function parseDiff(text) {
  const files = [];
  let cur = null;
  let inHunk = false;
  let o = 0, n = 0;
  for (const raw of text.split("\n")) {
    if (raw.startsWith("diff --git ")) {
      const m = /^diff --git a\/(.+?) b\/(.+)$/.exec(raw);
      cur = {
        name: m ? (m[1] === m[2] ? m[2] : m[1] + " → " + m[2]) : raw.slice(11),
        path: m ? m[2] : "", adds: 0, dels: 0, binary: false, lines: [],
        leftIdx: new Map(), rightIdx: new Map(), threadsAt: new Map(), unplaced: [],
        rendered: 0, init: false, details: null, holder: null, moreEl: null, seg: null,
      };
      cur.lines.push({ k: "m", g1: "", g2: "", s: "", t: raw });
      files.push(cur);
      inHunk = false;
      continue;
    }
    if (!cur) continue;
    if (raw.startsWith("@@")) {
      const m = /^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(raw);
      if (m) { o = parseInt(m[1], 10); n = parseInt(m[2], 10); }
      inHunk = true;
      cur.lines.push({ k: "h", g1: "", g2: "", s: "", t: raw });
    } else if (inHunk && raw.startsWith("+")) {
      cur.adds++;
      cur.rightIdx.set(n, cur.lines.length);
      cur.lines.push({ k: "a", g1: "", g2: String(n++), s: "+", t: raw.slice(1) });
    } else if (inHunk && raw.startsWith("-")) {
      cur.dels++;
      cur.leftIdx.set(o, cur.lines.length);
      cur.lines.push({ k: "d", g1: String(o++), g2: "", s: "-", t: raw.slice(1) });
    } else if (inHunk && raw.startsWith(" ")) {
      cur.leftIdx.set(o, cur.lines.length);
      cur.rightIdx.set(n, cur.lines.length);
      cur.lines.push({ k: "", g1: String(o++), g2: String(n++), s: "", t: raw.slice(1) });
    } else if (raw !== "") {
      if (raw.startsWith("Binary files") || raw.startsWith("GIT binary patch")) cur.binary = true;
      cur.lines.push({ k: "m", g1: "", g2: "", s: "", t: raw });
    }
  }
  return files;
}

function lineEl(l) {
  const d = el("div", "ln" + (l.k ? " " + l.k : ""));
  d.appendChild(el("span", "g", l.g1));
  d.appendChild(el("span", "g", l.g2));
  d.appendChild(el("span", "s", l.s));
  d.appendChild(el("span", "t", l.t));
  return d;
}

function updateMore(f) {
  if (f.moreEl) { f.moreEl.remove(); f.moreEl = null; }
  if (f.rendered < f.lines.length) {
    const more = el("div", "more");
    const b = el("button", "", "Show more (" + (f.lines.length - f.rendered) + " lines left)");
    b.type = "button";
    b.addEventListener("click", () => fillTo(f, f.rendered + INITIAL_LINES * 2));
    more.appendChild(b);
    f.code.appendChild(more);
    f.moreEl = more;
  }
}

// Render file lines up to index n (exclusive). Inline review threads are inserted after their line.
function fillTo(f, n) {
  n = Math.min(n, f.lines.length);
  if (!f.init) {
    f.init = true;
    if (f.unplaced.length) {
      const box = el("div", "card inl");
      box.style.marginLeft = "12px";
      box.appendChild(el("div", "ch", "Comments that do not match a line of the current diff"));
      f.unplaced.forEach((t) => { t.inlineEl = threadEl(t, { hunk: true }); t.inlineEl.style.margin = "0"; t.inlineEl.style.borderRadius = "0"; box.appendChild(t.inlineEl); });
      f.holder.appendChild(box);
    }
  }
  for (let i = f.rendered; i < n; i++) {
    if (!f.seg) { f.seg = el("div", "seg"); f.holder.appendChild(f.seg); }
    f.seg.appendChild(lineEl(f.lines[i]));
    const ts = f.threadsAt.get(i);
    if (ts) {
      f.seg = null;
      ts.forEach((t) => { t.inlineEl = threadEl(t, { inline: true }); f.holder.appendChild(t.inlineEl); });
    }
  }
  if (n > f.rendered) f.rendered = n;
  updateMore(f);
}

function attachThreads(files, threads) {
  const byPath = new Map(files.map((f) => [f.path, f]));
  const orphans = [];
  files.forEach((f) => { f.threadsAt = new Map(); f.unplaced = []; });
  threads.forEach((t) => { t.inlineEl = null; t.fileRef = null; t.lineIdx = -1; });
  threads.forEach((t) => {
    const f = byPath.get(t.path);
    if (!f) { orphans.push(t); return; }
    t.fileRef = f;
    const map = t.side === "LEFT" ? f.leftIdx : f.rightIdx;
    const idx = t.line ? map.get(t.line) : undefined;
    if (idx === undefined) { f.unplaced.push(t); return; }
    t.lineIdx = idx;
    if (!f.threadsAt.has(idx)) f.threadsAt.set(idx, []);
    f.threadsAt.get(idx).push(t);
  });
  return orphans;
}

function maybeRenderFiles() {
  if (S.detail && S.files && S.diffFor === S.selected) renderFilesPane();
}

function renderFilesPane() {
  const pane = $("#pane-files");
  if (!pane) return;
  S.filesStale = false;
  pane.textContent = "";
  const files = S.files;
  const d = S.detail;
  const orphans = attachThreads(files, d.threads);
  setTabCount("files", files.length);

  const adds = files.reduce((a, f) => a + f.adds, 0);
  const dels = files.reduce((a, f) => a + f.dels, 0);
  const order = new Map(files.map((f, i) => [f, i]));
  S.navList = d.threads.filter((t) => !t.resolved).sort((a, b) => {
    const fa = a.fileRef ? order.get(a.fileRef) : -1, fb = b.fileRef ? order.get(b.fileRef) : -1;
    return (fa - fb) || (a.lineIdx - b.lineIdx);
  });
  S.navIdx = -1;

  const tool = el("div", "ftool");
  const sum = el("span");
  sum.appendChild(document.createTextNode(files.length + " files changed "));
  sum.appendChild(el("span", "add", "+" + adds));
  sum.appendChild(document.createTextNode(" "));
  sum.appendChild(el("span", "del", "-" + dels));
  tool.appendChild(sum);
  tool.appendChild(el("span", "sp"));
  const counter = el("span", "meta", "Unresolved threads: " + S.navList.length);
  const prev = iconButton("up", "Previous unresolved thread", "ib");
  const next = iconButton("down", "Next unresolved thread", "ib");
  prev.disabled = next.disabled = S.navList.length === 0;
  prev.addEventListener("click", () => navThread(-1, counter));
  next.addEventListener("click", () => navThread(1, counter));
  tool.appendChild(counter);
  tool.appendChild(prev);
  tool.appendChild(next);
  pane.appendChild(tool);
  if (S.diffNote) pane.appendChild(el("div", "note", S.diffNote));

  if (d.threadsError) pane.appendChild(el("div", "error", "Could not load review threads: " + d.threadsError));

  if (orphans.length) {
    const box = el("div", "card inl");
    box.style.margin = "12px 16px";
    box.appendChild(el("div", "ch", "Comments on files that are not part of the current diff (" + orphans.length + ")"));
    orphans.forEach((t) => { t.inlineEl = threadEl(t, { hunk: true }); t.inlineEl.style.margin = "0"; t.inlineEl.style.borderRadius = "0"; box.appendChild(t.inlineEl); });
    pane.appendChild(box);
  }

  if (!files.length) { pane.appendChild(el("div", "empty", "This pull request has no diff.")); return; }

  // Changed-files list grouped by directory.
  const fl = el("details", "flist");
  fl.open = files.length <= 40;
  fl.appendChild(el("summary", "", "Changed files (" + files.length + ")"));
  const sc = el("div", "scroll");
  let lastDir = null;
  [...files].sort((a, b) => a.path.localeCompare(b.path)).forEach((f) => {
    const i = f.path.lastIndexOf("/");
    const dir = i >= 0 ? f.path.slice(0, i) : "";
    if (dir !== lastDir) { sc.appendChild(el("div", "fdir", dir || "(root)")); lastDir = dir; }
    const row = el("div", "frow");
    row.appendChild(el("span", "fn mono", i >= 0 ? f.path.slice(i + 1) : f.path));
    const un = [...f.threadsAt.values()].flat().concat(f.unplaced).filter((t) => !t.resolved).length;
    if (un) row.appendChild(badge(un + " unresolved", "yellow"));
    const st = el("span", "meta");
    st.appendChild(el("span", "add", "+" + f.adds));
    st.appendChild(el("span", "del", "-" + f.dels));
    row.appendChild(st);
    row.addEventListener("click", () => { f.details.open = true; fillTo(f, INITIAL_LINES); f.details.scrollIntoView({ block: "start" }); });
    sc.appendChild(row);
  });
  fl.appendChild(sc);
  pane.appendChild(fl);

  files.forEach((f) => {
    const det = el("details", "file");
    const sm = el("summary");
    sm.appendChild(el("span", "fname", f.name));
    if (f.binary) sm.appendChild(el("span", "lbl", "binary")).style.background = "var(--panel2)";
    const un = [...f.threadsAt.values()].flat().concat(f.unplaced).filter((t) => !t.resolved).length;
    if (un) sm.appendChild(badge(un + " unresolved", "yellow"));
    const st = el("span", "meta");
    st.appendChild(el("span", "add", "+" + f.adds));
    st.appendChild(el("span", "del", "-" + f.dels));
    sm.appendChild(st);
    det.appendChild(sm);
    f.code = el("div", "code");
    f.holder = el("div");
    f.code.appendChild(f.holder);
    det.appendChild(f.code);
    f.details = det;
    f.rendered = 0; f.init = false; f.seg = null; f.moreEl = null;
    det.addEventListener("toggle", () => { if (det.open) fillTo(f, INITIAL_LINES); });
    if (files.length <= 5 || un) det.open = true;
    pane.appendChild(det);
    if (det.open) fillTo(f, INITIAL_LINES);
  });
}

function navThread(delta, counter) {
  const list = S.navList;
  if (!list.length) return;
  S.navIdx = S.navIdx < 0 ? (delta > 0 ? 0 : list.length - 1) : (S.navIdx + delta + list.length) % list.length;
  const t = list[S.navIdx];
  if (t.fileRef) {
    t.fileRef.details.open = true;
    fillTo(t.fileRef, Math.max(t.lineIdx + 1, INITIAL_LINES));
  }
  counter.textContent = "Unresolved thread " + (S.navIdx + 1) + " / " + list.length;
  if (t.inlineEl) {
    t.inlineEl.scrollIntoView({ block: "center" });
    t.inlineEl.classList.add("flash");
    setTimeout(() => t.inlineEl && t.inlineEl.classList.remove("flash"), 1500);
  }
}

async function loadDiff() {
  const number = S.selected;
  const my = ++S.diffReq;
  const pane = $("#pane-files");
  pane.textContent = "";
  pane.appendChild(el("div", "empty", "Loading diff..."));
  try {
    const data = await api("/api/diff?number=" + number);
    if (my !== S.diffReq || number !== S.selected) return;
    S.files = parseDiff(data.diff);
    S.diffNote = data.note || "";
    S.diffFor = number;
    S.filesStale = true;
    setTabCount("files", S.files.length);
    if (S.detail) maybeRenderFiles();
    else pane.textContent = "";
  } catch (e) {
    if (my !== S.diffReq || number !== S.selected) return;
    pane.textContent = "";
    pane.appendChild(el("div", "error", "Failed to load the diff:\n" + e.message));
  }
}

function selectPR(number, noPush) {
  const pr = findPR(number);
  if (!pr) return;
  S.listScroll = $("#list").scrollTop;
  $("main").classList.add("detail-open");
  $("#detail").scrollTop = 0;
  S.selected = number;
  S.detail = null;
  S.files = null;
  S.diffFor = null;
  S.filesStale = true;
  S.tab = "conv";
  saveHash(!noPush);  // before renderShell, whose showTab rewrites the current entry
  document.querySelectorAll(".pr").forEach((n) => n.classList.toggle("active", n.dataset.number === String(number)));
  renderShell(pr);
  loadDetail(number);
}

$("#list").addEventListener("click", (ev) => {
  const item = ev.target.closest(".pr");
  if (item) selectPR(parseInt(item.dataset.number, 10));
});
$("#list").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") {
    const item = ev.target.closest(".pr");
    if (item) selectPR(parseInt(item.dataset.number, 10));
  }
});
let debounce = null;
// In the narrow single-column layout the list is hidden behind the open PR; searching or filtering brings it back.
function revealList() {
  if ($("main").classList.contains("detail-open")) showList();
}
$("#q").addEventListener("input", () => { revealList(); clearTimeout(debounce); debounce = setTimeout(applySearch, 150); });
$("#fState").addEventListener("change", () => { revealList(); S.limit = PAGE; S.pool = null; saveHash(); loadPRs(); });
window.addEventListener("resize", syncTabsHeight);

// The selection lives in the URL hash, so coming back (Back button) from a GitHub link restores it.
// `push` adds a history entry (opening a PR), otherwise the current entry is rewritten (tab, state filter).
function saveHash(push) {
  const p = new URLSearchParams();
  p.set("state", $("#fState").value);
  if (S.selected) { p.set("pr", String(S.selected)); p.set("tab", S.tab); }
  const h = "#" + p.toString();
  if (h === location.hash) return;
  try {
    if (push && S.selected) history.pushState({ pr: S.selected }, "", h);
    else history.replaceState(S.selected ? history.state : null, "", h);
  } catch (e) { /* ignore */ }
}

// Browser Back/Forward: follow the URL.
window.addEventListener("popstate", async () => {
  const p = new URLSearchParams(location.hash.slice(1));
  const n = parseInt(p.get("pr"), 10);
  if (!n) { deselect(); return; }
  if (!findPR(n)) {
    try { S.extra[n] = pseudoPr(await api("/api/pr?number=" + n)); } catch (e) { return; }
  }
  if (n !== S.selected) selectPR(n, true);
  const tab = p.get("tab") === "files" ? "files" : "conv";
  if (S.tab !== tab) showTab(tab);
});

function pseudoPr(d) {
  return {
    number: d.number, title: d.title, url: d.url, author: d.author, headRefName: d.headRefName,
    baseRefName: d.baseRefName, additions: d.additions, deletions: d.deletions, changedFiles: d.changedFiles,
    state: d.state, isDraft: d.isDraft,
  };
}

const boot = new URLSearchParams(location.hash.slice(1));
if (["open", "merged", "closed", "all"].includes(boot.get("state"))) $("#fState").value = boot.get("state");

async function restore() {
  const n = parseInt(boot.get("pr"), 10);
  if (!n) return;
  if (!S.prs.some((p) => p.number === n)) {
    try { S.extra[n] = pseudoPr(await api("/api/pr?number=" + n)); } catch (e) { return; }
  }
  selectPR(n, true);
  if (boot.get("tab") === "files") showTab("files");
}

// No refresh button: reload the page, or return to the window after a minute and it refreshes itself.
function refreshIfStale() {
  if (document.hidden || Date.now() - S.lastLoad < 60000) return;
  loadPRs(true);
  if (S.selected && S.tab === "conv") loadDetail(S.selected, true);
}
document.addEventListener("visibilitychange", refreshIfStale);
window.addEventListener("focus", refreshIfStale);

api("/api/meta").then((m) => { S.meta = m; renderList(); }).catch(() => {});
loadPRs().then(restore);
</script>
</body>
</html>
"""

INDEX_HTML_BYTES = INDEX_HTML.encode("utf-8")


def main():
    for entry in REPOS:
        slug, _ = _ensure_repo_meta(entry)
        loc = str(entry["root"]) if entry.get("root") else "(remote)"
        print("[pr-dashboard] repo: %s %s" % (slug or entry["name"], loc))
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(
            "[pr-dashboard] cannot bind %s:%d (%s). The dashboard may already be running: "
            "open http://%s:%d, or set PR_DASHBOARD_PORT to use another port." % (HOST, PORT, exc.strerror, HOST, PORT),
            file=sys.stderr,
        )
        sys.exit(1)
    server.daemon_threads = True
    print("[pr-dashboard] serving http://%s:%d (Ctrl+C to stop)" % (HOST, PORT), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
