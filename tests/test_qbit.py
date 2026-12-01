import pytest
import requests

from qbittorrent_agent.qbit import QBit, QBitError

BASE = "http://q:8080"


class Resp:
    def __init__(self, status=200, text="", body=None):
        self.status_code, self.text, self.body = status, text, body

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


class FakeSession:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def _next(self, method, url, data):
        self.calls.append((method, url[len(BASE):], data))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def get(self, url, timeout=None):
        return self._next("get", url, None)

    def post(self, url, data=None, timeout=None):
        return self._next("post", url, data)


TORRENTS = [{"hash": "a", "name": "A"}]


def test_torrents_without_login():
    s = FakeSession(Resp(body=TORRENTS))
    assert QBit(BASE, session=s).torrents() == TORRENTS
    assert s.calls == [("get", "/api/v2/torrents/info", None)]


def test_login_first_when_username():
    s = FakeSession(Resp(text="Ok."), Resp(body=TORRENTS))
    assert QBit(BASE, "u", "p", session=s).torrents() == TORRENTS
    assert s.calls == [("post", "/api/v2/auth/login", {"username": "u", "password": "p"}),
                       ("get", "/api/v2/torrents/info", None)]


def test_login_refused():
    s = FakeSession(Resp(text="Fails."))
    with pytest.raises(QBitError):
        QBit(BASE, "u", "p", session=s).torrents()


def test_relogin_after_403():
    s = FakeSession(Resp(status=403), Resp(text="Ok."), Resp(body=TORRENTS))
    assert QBit(BASE, session=s).torrents() == TORRENTS
    assert [c[1] for c in s.calls] == ["/api/v2/torrents/info", "/api/v2/auth/login", "/api/v2/torrents/info"]


def test_delete_with_files():
    s = FakeSession(Resp(text=""))
    QBit(BASE, session=s).delete(["a", "b"])
    assert s.calls[-1] == ("post", "/api/v2/torrents/delete", {"hashes": "a|b", "deleteFiles": "true"})


@pytest.mark.parametrize("resp", [requests.ConnectionError("down"), Resp(status=500, text="boom"), Resp(body={})])
def test_errors_become_qbiterror(resp):
    with pytest.raises(QBitError):
        QBit(BASE, session=FakeSession(resp)).torrents()
