"""OpenFIGI v3 mapping client: ISIN/CUSIP -> exchange listings. Sends identifiers only."""

from __future__ import annotations

import os
import time

import requests

URL = "https://api.openfigi.com/v3/mapping"
_MAX_RETRIES = 2


class RateLimited(Exception):
    """OpenFIGI kept answering 429 after the allowed retries."""


class OpenFigiClient:
    def __init__(self, api_key: str | None = None, session=None, sleep=time.sleep, clock=time.monotonic):
        self.api_key = api_key or os.environ.get("OPENFIGI_API_KEY") or None
        self.session = session if session is not None else requests.Session()
        self._sleep = sleep
        self._clock = clock
        self.batch_size = 100 if self.api_key else 10
        self.min_interval = 0.25 if self.api_key else 2.4
        self._last_call: float | None = None

    def map(self, jobs: list[dict]) -> list[dict]:
        body = [{"idType": j["idType"], "idValue": j["idValue"]} for j in jobs]
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-OPENFIGI-APIKEY"] = self.api_key
        retries = 0
        while True:
            if self._last_call is not None:
                wait = self.min_interval - (self._clock() - self._last_call)
                if wait > 0:
                    self._sleep(wait)
            resp = self.session.post(URL, json=body, headers=headers, timeout=30)
            self._last_call = self._clock()
            if resp.status_code == 429:
                if retries >= _MAX_RETRIES:
                    raise RateLimited("OpenFIGI rate limit reached")
                retries += 1
                try:
                    reset = float(resp.headers.get("ratelimit-reset", 60))
                except (TypeError, ValueError):
                    reset = 60.0
                self._sleep(min(reset, 60.0))
                continue
            if resp.status_code != 200:
                raise RuntimeError(f"OpenFIGI request failed with HTTP {resp.status_code}")
            out = resp.json()
            if not isinstance(out, list) or len(out) != len(jobs):
                n = len(out) if isinstance(out, list) else 0
                raise RuntimeError(f"OpenFIGI returned {n} results for {len(jobs)} jobs")
            return out
