from core.connectors import load_all
from core.connectors.base import CONNECTORS
from core.tools.registry import REGISTRY, Tier


def test_all_register():
    load_all()
    assert set(CONNECTORS) == {"notion", "garmin", "calendar", "lemida", "mashov", "inbar", "realit", "weather", "gmail"}
    for c in CONNECTORS.values():
        for s in c.secrets:
            assert s.help_url.startswith("https://") and s.label
    assert CONNECTORS["gmail"].private and REGISTRY["gmail_needs_reply"].private and REGISTRY["notion_set_task_done"].tier == Tier.CONFIRM
    assert CONNECTORS["garmin"].private and CONNECTORS["mashov"].private and not CONNECTORS["notion"].private
    assert REGISTRY["notion_add_task"].tier == Tier.CONFIRM
    assert REGISTRY["garmin_today"].private and REGISTRY["garmin_today"].tier == Tier.SAFE
    assert REGISTRY["calendar_upcoming"].tier == Tier.SAFE
    assert not any(n.startswith("calendar_") and REGISTRY[n].tier != Tier.SAFE for n in REGISTRY)
