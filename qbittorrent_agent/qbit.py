"""qBittorrent Web API v2: the torrent list, and removing a torrent with its files.

The LAN is usually on the Web UI's auth whitelist, so no login is needed. With a username set the client
logs in first; after a 403 (session expired) it logs in once more and retries.
"""

from __future__ import annotations

import requests

TIMEOUT = 20


class QBitError(Exception):
    pass


class QBit:
    def __init__(self, url: str, username: str = "", password: str = "", session=None):
        self.url = url.rstrip("/")
        self.username, self.password = username, password
        self.session = session or requests.Session()
        self.logged_in = False

    def _login(self) -> None:
        r = self._send("post", "/api/v2/auth/login", {"username": self.username, "password": self.password})
        if r.status_code >= 300 or r.text.strip() != "Ok.":
            raise QBitError("qBittorrent refused the login (check QBIT_USERNAME and QBIT_PASSWORD)")
        self.logged_in = True

    def _send(self, method: str, path: str, data: dict | None = None):
        try:
            if method == "get":
                return self.session.get(self.url + path, timeout=TIMEOUT)
            return self.session.post(self.url + path, data=data, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise QBitError(f"can't reach qBittorrent at {self.url}: {type(exc).__name__}") from None

    def _call(self, method: str, path: str, data: dict | None = None):
        if self.username and not self.logged_in:
            self._login()
        r = self._send(method, path, data)
        if r.status_code == 403:
            self._login()
            r = self._send(method, path, data)
        if r.status_code >= 300:
            raise QBitError(f"qBittorrent answered HTTP {r.status_code} to {path}: {r.text[:120]}")
        return r

    def torrents(self) -> list[dict]:
        r = self._call("get", "/api/v2/torrents/info")
        try:
            out = r.json()
        except ValueError:
            out = None
        if not isinstance(out, list):
            raise QBitError("qBittorrent's torrent list isn't a list")
        return out

    def delete(self, hashes: list[str]) -> None:
        """Remove the torrents and their files (qBittorrent deletes the files itself)."""
        self._call("post", "/api/v2/torrents/delete", {"hashes": "|".join(hashes), "deleteFiles": "true"})
