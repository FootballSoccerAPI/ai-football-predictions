"""Talking to footballsoccerapi.com.

Three things this does that a naive client would not:

  * validates the key before any work, so a wrong key fails in one call
    rather than a hundred
  * paces itself from the rate-limit headers the API returns, rather than
    guessing a delay
  * caches every response under data/, so a range fetched once is never
    fetched again

The last one matters most. Walking ten seasons is thousands of rows, and
doing it twice because a script was re-run is somebody's rate limit spent on
nothing.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

from . import config

BASE = "https://api.footballsoccerapi.com"
CACHE = Path(__file__).resolve().parent.parent / "data"


class ApiError(RuntimeError):
    def __init__(self, status: int, message: str, detail: Optional[dict] = None):
        super().__init__(message)
        self.status = status
        self.detail = detail or {}


class Api:
    def __init__(self, key: Optional[str] = None, use_cache: bool = True) -> None:
        self.key = key or config.get("fsapi_key") or ""
        self.use_cache = use_cache

        # Filled from the response headers on the first call, then honoured.
        self.per_minute: Optional[int] = None
        self.remaining_today: Optional[int] = None
        self._recent: list[float] = []

        CACHE.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ pacing

    def _wait_turn(self) -> None:
        """Stay under the per-minute limit the API told us about.

        Sleeping a little before the limit is reached is cheaper than being
        refused and backing off after it.
        """
        if not self.per_minute:
            return

        now = time.time()
        self._recent = [t for t in self._recent if now - t < 60]

        # Leave a tenth of the allowance spare so a burst elsewhere, a cron
        # job, another terminal, does not push us over.
        ceiling = max(1, int(self.per_minute * 0.9))

        if len(self._recent) >= ceiling:
            sleep = 60 - (now - self._recent[0]) + 0.2
            if sleep > 0:
                time.sleep(sleep)
            self._recent = []

    def _note_headers(self, headers: Any) -> None:
        for name, attr, cast in (
            ("x-ratelimit-limit", "per_minute", int),
            ("x-ratelimit-remaining-day", "remaining_today", int),
        ):
            raw = headers.get(name)
            if raw:
                try:
                    setattr(self, attr, cast(raw))
                except (TypeError, ValueError):
                    pass

    # ------------------------------------------------------------ requests

    def _cache_path(self, path: str, params: Dict[str, Any]) -> Path:
        stamp = hashlib.sha1(
            (path + "?" + urllib.parse.urlencode(sorted(params.items()))).encode()
        ).hexdigest()[:16]
        safe = path.strip("/").replace("/", "-")
        return CACHE / f"{safe}-{stamp}.json"

    def get(self, path: str, cache: bool = True, **params: Any) -> Dict[str, Any]:
        clean = {
            k: ("true" if v is True else "false" if v is False else v)
            for k, v in params.items()
            if v is not None and v != ""
        }

        cached = self._cache_path(path, clean)
        if cache and self.use_cache and cached.exists():
            try:
                return json.loads(cached.read_text())
            except json.JSONDecodeError:
                cached.unlink(missing_ok=True)

        if not self.key:
            raise ApiError(0, "No API key. Run setup first.")

        self._wait_turn()

        url = BASE + "/" + path.lstrip("/")
        if clean:
            url += "?" + urllib.parse.urlencode(clean)

        req = urllib.request.Request(
            url, headers={"X-API-Key": self.key, "Accept": "application/json",
                          "User-Agent": "ai-football-predictions/1.0"}
        )

        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                self._note_headers(res.headers)
                payload = json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            try:
                body = json.loads(err.read().decode("utf-8"))
                detail = body.get("error", {})
            except Exception:
                raise ApiError(
                    err.code,
                    f"The API returned {err.code} without a JSON body. Something between "
                    "you and it may have intercepted the request.",
                ) from err

            message = detail.get("message", f"Request failed with {err.code}")
            if "needs_plan" in detail:
                message += (f"\nNeeds the {detail['needs_plan']} plan; "
                            f"you have {detail.get('your_plan', 'none')}.")

            raise ApiError(err.code, message, detail) from err
        except (OSError, http.client.HTTPException) as err:  # no connection, or one that stopped part way
            raise ApiError(0, f"Could not reach the API: {getattr(err, 'reason', err)}") from err

        self._recent.append(time.time())

        out = {"data": payload.get("data"), "meta": payload.get("meta", {})}

        if cache and self.use_cache:
            cached.write_text(json.dumps(out))

        return out

    def walk(self, path: str, **params: Any) -> Iterator[Dict[str, Any]]:
        """Every row, following the cursor.

        Each page is cached separately, so an interrupted walk resumes from
        where it stopped rather than starting again.
        """
        cursor = None
        params.setdefault("limit", 100)

        while True:
            page = self.get(path, cursor=cursor, **params)

            for row in page["data"] or []:
                yield row

            following = page["meta"].get("next_cursor")
            # The same cursor twice would go round for ever.
            if not following or following == cursor:
                return
            cursor = following

    # ------------------------------------------------------------ the key

    def check(self) -> Dict[str, Any]:
        """Is this key real, and what does it reach?

        Called before any work. One call to find out beats a thousand
        failures.
        """
        res = self.get("/v1/usage", cache=False)
        return res["data"] or {}
