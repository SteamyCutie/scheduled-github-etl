"""Read only public GitHub repository metadata, following server-supplied pagination."""

import re
import time
from urllib.parse import urlparse

import requests

API = "https://api.github.com"
NAME = re.compile(r"[A-Za-z0-9_.-]+")


class GitHub:
    def __init__(self, token=None, pause=time.sleep):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "scheduled-github-etl",
            }
        )
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        self.pause = pause

    def page(self, url):
        for attempt in range(4):
            if (
                urlparse(url).scheme != "https"
                or urlparse(url).netloc != "api.github.com"
            ):
                raise ValueError("Unexpected API host")
            response = self.session.get(url, timeout=(10, 35))
            status = response.status_code
            limited = status == 429 or (
                status == 403
                and (
                    response.headers.get("X-RateLimit-Remaining") == "0"
                    or "Retry-After" in response.headers
                    or "rate limit" in response.text.lower()
                )
            )
            if not limited and status not in (500, 502, 503, 504):
                response.raise_for_status()
                return response
            if attempt == 3:
                response.raise_for_status()
            if limited and "Retry-After" in response.headers:
                delay = int(response.headers["Retry-After"])
            elif limited and response.headers.get("X-RateLimit-Remaining") == "0":
                delay = (
                    int(response.headers.get("X-RateLimit-Reset", time.time() + 60))
                    - time.time()
                    + 1
                )
            else:
                delay = (60 if limited else 1) * 2**attempt
            if delay > 120:
                raise RuntimeError(
                    f"GitHub requested a wait of {delay:.0f}s; retry the run after reset"
                )
            self.pause(max(1, delay))

    def repositories(self, organizations, repositories):
        for org in organizations:
            if not NAME.fullmatch(org):
                raise ValueError(f"Invalid organization: {org}")
            url = f"{API}/orgs/{org}/repos?type=public&per_page=100&sort=full_name"
            seen = set()
            while url:
                if url in seen:
                    raise RuntimeError("GitHub repeated a pagination link")
                seen.add(url)
                response = self.page(url)
                for repo in response.json():
                    if repo["private"] is False:
                        yield repo
                url = response.links.get("next", {}).get("url")
        for name in repositories:
            parts = name.split("/")
            if len(parts) != 2 or not all(NAME.fullmatch(p) for p in parts):
                raise ValueError(f"Expected owner/repo: {name}")
            repo = self.page(f"{API}/repos/{name}").json()
            if repo["private"] is not False:
                raise ValueError("Explicit repository must be public")
            yield repo
