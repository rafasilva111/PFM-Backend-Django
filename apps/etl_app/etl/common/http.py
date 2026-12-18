"""
Shared HTTP client for every scraper: one Session with connect/read timeouts and
retries with backoff on connection errors, 429 and 5xx.
"""

import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_TIMEOUT = (5, 30)  # (connect, read) seconds

_local = threading.local()


def _build_session():
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "HEAD"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def get_session():
    """A Session per thread (scrapers use thread pools)."""
    session = getattr(_local, "session", None)
    if session is None:
        session = _local.session = _build_session()
    return session


def http_get(url, timeout=DEFAULT_TIMEOUT, **kwargs):
    """``requests.get`` with a timeout and retries; never hangs a worker slot forever."""
    return get_session().get(url, timeout=timeout, **kwargs)
