import httpx, respx
from tests.connectors.conftest import set_s
from core.connectors.notion import notion, notion_add_task, notion_get_tasks, notion_update_task_status

DS = {"id": "ds1", "object": "data_source", "title": [{"plain_text": "משימות"}], "properties": {
    "Name": {"type": "title"}, "Due": {"type": "date"},
    "Status": {"type": "status", "status": {"options": [{"id": "a", "name": "Todo"}, {"id": "b", "name": "Done"}],
                                            "groups": [{"name": "Complete", "option_ids": ["b"]}]}}}}
NOSTAT = {"id": "ds2", "title": [{"plain_text": "Notes"}], "properties": {"Name": {"type": "title"}}}


def page(i, title, due, status):
    return {"id": i, "url": "u", "properties": {"Name": {"title": [{"plain_text": title}]},
            "Due": {"date": {"start": due}}, "Status": {"status": {"name": status}}}}


@respx.mock
async def test_snapshot_and_tools(monkeypatch):
    set_s(monkeypatch, "NOTION_TOKEN", "secret_x")
    notion._sources = None
    respx.post("https://api.notion.com/v1/search").mock(side_effect=lambda req: httpx.Response(200, json={
        "results": [DS, NOSTAT] if b"data_source" in req.content else [{"id": "p", "object": "page", "url": "x",
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "Projects Hub"}]}}}],
        "has_more": False}))
    q = respx.post("https://api.notion.com/v1/data_sources/ds1/query").mock(return_value=httpx.Response(200, json={
        "results": [page("t1", "ללמוד לינארית", "2020-01-01", "Todo"), page("t2", "old", "2020-01-02", "Done")]}))
    snap = await notion.snapshot()
    assert q.called
    assert req_ver(respx.calls[0]) == "2025-09-03"
    assert [t["title"] for t in snap["tasks_today_or_overdue"]] == ["ללמוד לינארית"]
    assert snap["overdue_count"] == 1 and snap["projects"][0]["title"] == "Projects Hub"
    assert (await notion_get_tasks())["ok"]

    c = respx.post("https://api.notion.com/v1/pages").mock(return_value=httpx.Response(200, json={"id": "n", "url": "u"}))
    r = await notion_add_task(title="x", due="2026-12-01")
    assert r["ok"] and b"data_source_id" in c.calls[0].request.content

    respx.get("https://api.notion.com/v1/pages/t1").mock(return_value=httpx.Response(200, json={"parent": {"data_source_id": "ds1"}}))
    respx.patch("https://api.notion.com/v1/pages/t1").mock(return_value=httpx.Response(200, json={}))
    assert (await notion_update_task_status(page_id="t1", status="done"))["ok"]
    assert not (await notion_update_task_status(page_id="t1", status="bogus"))["ok"]


def req_ver(call):
    return call.request.headers["Notion-Version"]


@respx.mock
async def test_failures(monkeypatch):
    assert await notion.health() == (False, "NOTION_TOKEN is not set")
    set_s(monkeypatch, "NOTION_TOKEN", "bad")
    respx.get("https://api.notion.com/v1/users/me").mock(return_value=httpx.Response(401, json={}))
    ok, err = await notion.health()
    assert not ok and "401" in err
    notion._sources = None
    respx.post("https://api.notion.com/v1/search").mock(return_value=httpx.Response(500, json={"message": "boom"}))
    snap = await notion.snapshot()
    assert "tasks_error" in snap
