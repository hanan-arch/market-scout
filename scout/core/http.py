"""One polite way to read the web. Every fetch in the repo goes through here.

Rules: obey robots.txt, identify ourselves, wait between calls, and treat a
refusal (401/403/429) as an answer. We never try to get around a block; the
caller reports the gap instead.
"""
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests

USER_AGENT = "market-scout/1.0 (personal research project)"
REFUSED = {401, 403, 429}
REDIRECTS = {301, 302, 303, 307, 308}


class SourceRefused(Exception):
    """The site said no. Report it; do not retry."""


class PoliteClient:
    def __init__(self, session=None, min_delay=2.0, sleep=time.sleep):
        self.session = session or requests.Session()
        self.min_delay, self.sleep = min_delay, sleep
        self._robots, self._last_call = {}, {}

    def _get(self, url, **options):
        host = urlsplit(url).netloc
        if host in self._last_call:
            wait = self.min_delay - (time.monotonic() - self._last_call[host])
            if wait > 0:
                self.sleep(wait)
        self._last_call[host] = time.monotonic()
        return self.session.get(url, headers={"User-Agent": USER_AGENT}, timeout=20, **options)

    def _allowed(self, url):
        parts = urlsplit(url)
        if parts.netloc not in self._robots:
            response = self._get(f"{parts.scheme}://{parts.netloc}/robots.txt")
            rules = RobotFileParser()
            if response.status_code == 200:
                rules.parse(response.text.splitlines())
            elif response.status_code in REFUSED or response.status_code >= 500:
                rules.disallow_all = True
            else:
                rules.allow_all = True
            self._robots[parts.netloc] = rules
        return self._robots[parts.netloc].can_fetch(USER_AGENT, url)

    def text(self, url, redirects=3):
        if not self._allowed(url):
            raise SourceRefused(f"robots.txt does not allow {url}")
        response = self._get(url, allow_redirects=False)
        if response.status_code in REDIRECTS:        # the new address has its own robots.txt to obey
            if not redirects:
                raise SourceRefused(f"too many redirects from {url}")
            return self.text(urljoin(url, response.headers["Location"]), redirects - 1)
        if response.status_code in REFUSED:
            raise SourceRefused(f"{response.status_code} from {url}")
        response.raise_for_status()
        return response.text
