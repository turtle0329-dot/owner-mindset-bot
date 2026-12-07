from __future__ import annotations

import time

import requests

_SESSION = requests.Session()
_LAST: dict[str, float] = {}


def get(url: str, *, host_key: str, min_interval: float = 0.0, headers: dict | None = None,
        params: dict | None = None, timeout: int = 30, retries: int = 4) -> requests.Response:
    """간단한 재시도 + 호스트별 요청 간격 제한."""
    h = {"User-Agent": "Mozilla/5.0 (compatible; OwnerMindsetBot/0.1)"}
    if headers:
        h.update(headers)
    last_exc: Exception | None = None
    for attempt in range(retries):
        wait = _LAST.get(host_key, 0) + min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        _LAST[host_key] = time.time()
        try:
            r = _SESSION.get(url, headers=h, params=params, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            return r
        except requests.RequestException as e:
            last_exc = e
            time.sleep(2 ** attempt)
    if last_exc:
        raise last_exc
    return r  # 마지막 응답(429 등)
