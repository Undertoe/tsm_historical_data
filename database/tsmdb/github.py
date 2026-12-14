"""The small slice of the GitHub REST API the update needs: list and download
Actions artifacts. Standard library only."""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
USER_AGENT = "tsm-historical-data-tsmdb"
PER_PAGE = 100
ATTEMPTS = 3
RETRY_DELAY = 5.0  # seconds, doubled after each failed attempt


class GitHubError(RuntimeError):
    """A GitHub request failed; the message is meant for the user."""


class _NoAuthRedirect(urllib.request.HTTPRedirectHandler):
    """Artifact downloads redirect to blob storage, which rejects our token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.remove_header("Authorization")
        return new


def _explain(status: int, url: str) -> str:
    if status == 401:
        return "GitHub rejected the token (401): GITHUB_TOKEN in .env is invalid or expired."
    if status in (403, 404):
        return (
            f"GitHub returned {status} for {url}: the token cannot read this repo's "
            "Actions artifacts (needs repository access to it and Actions: read)."
        )
    return f"GitHub returned HTTP {status} for {url}."


def get(url: str, token: str, timeout: float = 120) -> bytes:
    """GET with retry/backoff on transient failures; auth failures fail at once."""
    opener = urllib.request.build_opener(_NoAuthRedirect)
    delay = RETRY_DELAY
    for attempt in range(1, ATTEMPTS + 1):
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            },
        )
        req.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429:
                raise GitHubError(_explain(exc.code, url)) from None
            reason = f"HTTP {exc.code}"
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            reason = str(getattr(exc, "reason", exc))
        if attempt == ATTEMPTS:
            raise GitHubError(f"GitHub request failed after {ATTEMPTS} attempts ({reason}): {url}")
        time.sleep(delay)
        delay *= 2
    raise AssertionError("unreachable")


def list_artifacts(repo: str, token: str, api: str = API) -> list[dict]:
    """Every artifact in the repo, all pages.

    Raises GitHubError unless the number collected equals the API's
    total_count, so a short or broken page can never hide an artifact.
    """
    by_id: dict[int, dict] = {}
    total = None
    page = 1
    while total is None or len(by_id) < total:
        body = json.loads(
            get(f"{api}/repos/{repo}/actions/artifacts?per_page={PER_PAGE}&page={page}", token)
        )
        total = body["total_count"]
        batch = body.get("artifacts", [])
        if not batch:
            break
        # Keyed by id: a new upload mid-listing shifts pages and repeats one.
        by_id.update((a["id"], a) for a in batch)
        page += 1
    if len(by_id) != total:
        raise GitHubError(
            f"Artifact listing incomplete: got {len(by_id)} of {total} "
            "(an artifact may have been added mid-listing; run again)."
        )
    return list(by_id.values())


def download_artifact(artifact: dict, token: str) -> bytes:
    """The artifact's zip bytes."""
    return get(artifact["archive_download_url"], token, timeout=300)
