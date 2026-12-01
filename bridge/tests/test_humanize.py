from hermes_desk.humanize import action, detail


def test_known_tools_read_as_actions():
    assert action("patch") == "Правлю файл" and action("mcp__web_search") == "Ищу в сети"
    assert action("mcp__rea__inspect_artifact") == "inspect artifact"
    assert action("kanban_create") == "Канбан"
    assert action("tool_call", {"calls": [{"name": "browser_vault"}]}) == "Браузер"


def test_detail_prefers_hermes_context_and_strips_paths():
    assert detail({"context": "working.json"}) == "working.json"
    assert detail({"args": {"path": r"C:\\Users\\x\\firmware\\main\\ui.c"}}) == "ui.c"
    assert detail({"args": {"query": "AX41 ECC price"}}) == "AX41 ECC price"
    assert detail({"context": "docs/plan.md"}) == "plan.md"
    assert detail({}) == ""
