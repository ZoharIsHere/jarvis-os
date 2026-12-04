import pytest
from pydantic import ValidationError

from core.briefing import schema

ART = {"title": "t", "dek": "d", "minutes": 4, "by": "b", "tldr": ["a", "b", "c"],
       "blocks": [["p", "x"], ["h", "y"], ["q", "z"], ["steps", "cap", ["1", "2"]],
                  ["bars", "cap", [["a", 8, "~8GB", False], ["b", 3, "~3GB", True]], False]],
       "you": "u", "sources": [{"title": "s", "url": "https://x.example/a"}]}


def world(i="w1", **over):
    w = {"id": i, "field": "cyber", "tag": "CYBER", "title": "t", "why": None,
         "briefing": {"title": "b", "summary": "s", "points": ["p"], "basis": "x"}, "article": dict(ART)}
    w.update(over)
    return w


def base(**o):
    b = {"issue": 3, "generated_at": "2026-12-04T01:30:12+02:00", "opening": "שלום עולם"}
    b.update(o)
    return b


def test_minimal_brief_defaults():
    out = schema.validate_brief(base())
    assert out["v"] == 1 and out["lead"] is None and out["school"] == [] and out["dial"] is None


def test_invalid_world_items_are_dropped_not_fatal():
    bad_tldr = world("w2"); bad_tldr["article"] = {**ART, "tldr": ["only one"]}
    bad_block = world("w3"); bad_block["article"] = {**ART, "blocks": [["bars", "c", [["a", "x", "d", False]]]]}
    out = schema.validate_brief(base(world=[world("w1"), bad_tldr, bad_block, {"id": "junk"}, "str", world("w1"),
                                            world("w4", field="sports")]))
    assert [w["id"] for w in out["world"]] == ["w1"]
    blocks = out["world"][0]["article"]["blocks"]
    assert blocks[3] == ["steps", "cap", ["1", "2"]] and blocks[4][3] is False


def test_filter_world_counts():
    good, dropped = schema.filter_world([world(), {"x": 1}])
    assert len(good) == 1 and dropped == 1


def test_grade_scale_and_kind():
    ok = {"id": "inbar:1", "kind": "grade", "title": "t", "source": "inbar", "grade": 92}
    assert schema.validate_brief(base(school=[ok]))["school"][0]["grade"] == 92
    over = {**ok, "id": "x", "grade": 192}
    nog = {**ok, "id": "y", "grade": None}
    out = schema.validate_brief(base(school=[ok, over, nog]))
    assert len(out["school"]) == 1
    a = {"id": "z", "kind": "assignment", "title": "t", "source": "lemida", "grade": 50}
    assert schema.validate_brief(base(school=[a]))["school"][0]["grade"] is None


def test_time_format_enforced():
    out = schema.validate_brief(base(today=[{"start": "9:30", "title": "x"}, {"start": "09:30", "end": "10:15", "title": "y"}]))
    assert [t["title"] for t in out["today"]] == ["y"]
    with pytest.raises(ValidationError):
        schema.Dial.model_validate({"sleep": {"start": "25:00"}})


def test_reply_uses_from_key():
    r = {"id": "gmail:1", "from": "דפנה", "summary": "s", "source": "gmail"}
    assert schema.validate_brief(base(replies=[r]))["replies"][0]["from"] == "דפנה"


def test_action_url_must_be_http():
    lead = {"title": "t", "source": "lemida", "action": {"label": "l", "url": "javascript:alert(1)"}}
    with pytest.raises(ValidationError):
        schema.validate_brief(base(lead=lead))
