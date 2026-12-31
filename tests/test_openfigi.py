import pytest

from src.data.openfigi import OpenFigiClient, RateLimited


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body or [], headers or {}

    def json(self):
        return self._body


class Session:
    def __init__(self, *resps):
        self.resps, self.posts = list(resps), []

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "json": json, "headers": headers})
        return self.resps.pop(0)


JOB = {"idType": "ID_ISIN", "idValue": "JP3633400001", "extra": "x"}


def test_no_key_throttles_and_omits_header(monkeypatch):
    monkeypatch.delenv("OPENFIGI_API_KEY", raising=False)
    sleeps = []
    s = Session(Resp(body=[{"data": []}]), Resp(body=[{"data": []}]))
    c = OpenFigiClient(session=s, sleep=sleeps.append, clock=lambda: 100.0)
    assert c.batch_size == 10 and c.min_interval == 2.4
    c.map([JOB])
    assert sleeps == []
    c.map([JOB])
    assert sleeps == [2.4]
    assert "X-OPENFIGI-APIKEY" not in s.posts[0]["headers"]
    assert s.posts[0]["url"] == "https://api.openfigi.com/v3/mapping"


def test_key_header_and_batch_size():
    s = Session(Resp(body=[{"warning": "w"}]))
    c = OpenFigiClient(api_key="k", session=s, sleep=lambda x: None)
    assert c.batch_size == 100 and c.min_interval == 0.25
    assert c.map([JOB]) == [{"warning": "w"}]
    assert s.posts[0]["headers"]["X-OPENFIGI-APIKEY"] == "k"


def test_body_only_id_fields():
    s = Session(Resp(body=[{"data": []}]))
    OpenFigiClient(api_key="k", session=s, sleep=lambda x: None).map([JOB])
    assert s.posts[0]["json"] == [{"idType": "ID_ISIN", "idValue": "JP3633400001"}]


def test_429_then_200_retries_after_reset():
    sleeps = []
    s = Session(Resp(429, headers={"ratelimit-reset": "7"}), Resp(body=[{"data": []}]))
    c = OpenFigiClient(api_key="k", session=s, sleep=sleeps.append)
    assert c.map([JOB]) == [{"data": []}]
    assert 7.0 in sleeps and len(s.posts) == 2


def test_three_429s_raise():
    s = Session(Resp(429), Resp(429), Resp(429))
    c = OpenFigiClient(api_key="k", session=s, sleep=lambda x: None)
    with pytest.raises(RateLimited):
        c.map([JOB])
    assert len(s.posts) == 3


def test_500_raises_runtime_error():
    c = OpenFigiClient(api_key="k", session=Session(Resp(500)), sleep=lambda x: None)
    with pytest.raises(RuntimeError, match="500"):
        c.map([JOB])


def test_429_sleep_capped():
    sleeps = []
    s = Session(Resp(429, headers={"ratelimit-reset": "9999"}), Resp(body=[{"data": []}]))
    OpenFigiClient(api_key="k", session=s, sleep=sleeps.append).map([JOB])
    assert 60.0 in sleeps and max(sleeps) == 60.0


@pytest.mark.parametrize("body", [[], {"error": "x"}])
def test_bad_body_shape_raises(body):
    c = OpenFigiClient(api_key="k", session=Session(Resp(body=body)), sleep=lambda x: None)
    with pytest.raises(RuntimeError, match="results for 1 jobs"):
        c.map([JOB])
