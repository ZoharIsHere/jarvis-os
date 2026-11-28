import pytest
from core.connectors import garmin as G


class TooManyRequests(Exception):
    pass


class FakeClient:
    def dump(self, path):
        import pathlib
        pathlib.Path(path, "garmin_tokens.json").write_text("{}")


class FakeGarmin:
    fail = None
    def __init__(self, email=None, password=None):
        self.client = FakeClient()
    def login(self, tokenstore=None):
        if FakeGarmin.fail:
            raise FakeGarmin.fail
    def get_sleep_data(self, d):
        return {"dailySleepDTO": {"sleepTimeSeconds": 27000, "sleepScores": {"overall": {"value": 81}}}}
    def get_user_summary(self, d):
        return {"restingHeartRate": 52, "averageStressLevel": 30, "bodyBatteryMostRecentValue": 70}
    def get_hrv_data(self, d):
        return {"hrvSummary": {"lastNightAvg": 60, "status": "BALANCED"}}
    def get_training_readiness(self, d):
        return [{"score": 77, "level": "HIGH"}]
    def get_activities_by_date(self, a, b):
        return [{"activityName": "ריצה", "activityType": {"typeKey": "running"}, "distance": 5000, "duration": 1500}]


@pytest.fixture(autouse=True)
def patch(monkeypatch):
    FakeGarmin.fail = None
    monkeypatch.setattr(G, "_garmin_cls", lambda: FakeGarmin)
    monkeypatch.setattr(G, "BACKOFF_SECONDS", [])
    G.garmin._api = None


async def test_happy_and_tokens_saved():
    await G.garmin.login(username="a@b.c", password="pw")
    assert list(G.garmin.tokdir().glob("*.json"))
    snap = await G.garmin.snapshot()
    assert snap["sleep"]["score"] == 81 and snap["sleep"]["hours"] == 7.5
    assert snap["hrv"]["status"] == "BALANCED" and snap["training_readiness"]["score"] == 77
    assert snap["activities_7d"][0]["name"] == "ריצה"
    assert (await G.garmin_activities())["ok"] and (await G.garmin_today())["ok"]
    assert "pw" not in "".join(p.read_text() for p in G.garmin.tokdir().glob("*"))


async def test_rate_limit_cooldown():
    FakeGarmin.fail = TooManyRequests("429 Too Many Requests")
    with pytest.raises(G.GarminRateLimited):
        await G.garmin.login(username="a", password="b")
    ok, err = await G.garmin.health()
    assert not ok and "429" in err


async def test_bad_password():
    class AuthenticationError(Exception):
        pass
    FakeGarmin.fail = AuthenticationError("nope")
    with pytest.raises(Exception, match="rejected"):
        await G.garmin.login(username="a", password="b")
    assert (await G.garmin.health())[0] is False
