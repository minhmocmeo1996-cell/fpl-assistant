import pytest
import requests

from fpl.client import FplClient, FplError, FplNotFoundError, FplUpdatingError
from fpl.config import HttpSettings


class Resp:
    def __init__(self, status, body=None, text="", headers=None):
        self.status_code = status
        self._body = body
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


class Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.urls = []

    def get(self, url, timeout):
        self.urls.append(url)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make(responses, **kw):
    sleeps = []
    s = HttpSettings(min_interval_s=0, backoff_base_s=1, updating_backoff_s=60, max_retries=kw.get("retries", 4))
    c = FplClient(s, session=Session(responses), sleep=sleeps.append, clock=lambda: 0.0)
    return c, sleeps


def test_ok_builds_url_with_trailing_slash():
    c, sleeps = make([Resp(200, {"ok": 1})])
    assert c.bootstrap() == {"ok": 1}
    assert c.session.urls == ["https://fantasy.premierleague.com/api/bootstrap-static/"]
    assert sleeps == []


def test_retries_with_exponential_backoff_then_succeeds():
    c, sleeps = make([Resp(502), requests.ConnectionError("boom"), Resp(200, [1])])
    assert c.fixtures() == [1]
    assert sleeps == [1, 2]
    assert c.request_count == 3


def test_retry_after_header_respected():
    c, sleeps = make([Resp(429, headers={"Retry-After": "7"}), Resp(200, {})])
    c.get("x")
    assert sleeps == [7]


def test_game_updating_waits_long_and_raises_specific_error():
    c, sleeps = make([Resp(503, text="The game is being updated.")] * 3, retries=3)
    with pytest.raises(FplUpdatingError):
        c.bootstrap()
    assert sleeps == [60, 60]


def test_updating_page_with_200_html():
    c, _ = make([Resp(200, None, text="The game is being updated.")] * 2, retries=2)
    with pytest.raises(FplUpdatingError):
        c.bootstrap()


def test_404_not_retried():
    c, sleeps = make([Resp(404)])
    with pytest.raises(FplNotFoundError):
        c.element_summary(99999)
    assert sleeps == []


def test_other_4xx_fails_fast():
    c, _ = make([Resp(403)])
    with pytest.raises(FplError):
        c.bootstrap()


def test_throttle_spaces_requests():
    t = [0.0]
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        t[0] += s

    c = FplClient(HttpSettings(min_interval_s=0.5), session=Session([Resp(200, {}), Resp(200, {})]),
                  sleep=sleep, clock=lambda: t[0])
    c.get("a")
    c.get("b")
    assert sleeps == [0.5]
