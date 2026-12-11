"""
ICE servers for live calls.

STUN alone lets two devices find each other only when their networks allow a direct path. Between
different networks (mobile data, many home and office routers) the audio and video must go through a
TURN relay. TURN_CREDENTIALS_URL is a provider's credentials API (for example Metered / Open Relay:
https://<app>.metered.live/api/v1/turn/credentials?apiKey=...). It returns short-lived credentials,
fetched here on the server and cached for an hour, so the key never reaches the browser.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

CACHE_SECONDS = 3600
_lock = threading.Lock()
_cache: dict = {'at': 0.0, 'servers': []}


def _fetch(url: str) -> list[dict]:
    request = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'SpeakUp/1.0'})
    with urllib.request.urlopen(request, timeout=6) as response:  # noqa: S310 — URL comes from server settings
        data = json.load(response)
    servers = data.get('iceServers', data) if isinstance(data, dict) else data
    if not isinstance(servers, list) or not all(isinstance(s, dict) and s.get('urls') for s in servers):
        raise ValueError('unexpected TURN credentials response')
    return servers


def ice_servers() -> list[dict]:
    """STUN from RTC_ICE_SERVERS plus TURN relays from TURN_CREDENTIALS_URL (blocking: call off the event loop)."""
    base = list(settings.SPEAKUP['RTC_ICE_SERVERS'])
    url = settings.SPEAKUP.get('TURN_CREDENTIALS_URL') or ''
    if not url:
        return base
    with _lock:
        if not _cache['servers'] or time.time() - _cache['at'] > CACHE_SECONDS:
            try:
                _cache.update(at=time.time(), servers=_fetch(url))
            except Exception as exc:  # the call still works on networks where STUN is enough
                logger.warning('TURN credentials could not be fetched: %s', exc)
        return base + list(_cache['servers'])


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, servers=[])
