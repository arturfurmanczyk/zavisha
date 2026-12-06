"""Conformance of the ClickUp and Jira adapters. Synthetic tool results only; no tracker is ever called."""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from zavisha_core.adapters.clickup import ClickUpAdapter
from zavisha_core.adapters.jira import JiraAdapter
from zavisha_core.adapters.tracker import ToolCall, adapter_for
from zavisha_core.publish_config import Destination
from zavisha_core.publish_units import Unit

FIX = Path(__file__).parent / "fixtures" / "publish" / "mcp"
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
FORBIDDEN = {"status", "assignees", "assignee", "priority", "tags", "labels", "due_date", "parent"}

DEST = {
    "clickup": Destination("clickup", {"list_id": "L1"}, "f-id"),
    "jira": Destination("jira", {"cloud_id": "c-1", "project_key": "PRJ", "issue_type": "Story"}, "customfield_10050"),
}
BODY = "Intro line.\n\n- first\n- **second**\n"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def unit(uid="US-001", title="A title", body=BODY):
    return Unit(uid, "story", title, body, "knowledge/analysis/user-stories/a.md")


def read_result(target, uid="US-001", name="A title", description=BODY, ident="__same__", drop_description=False):
    ident = uid if ident == "__same__" else ident
    if target == "clickup":
        r = {"id": "86abc001", "name": name, "custom_fields": [{"id": "f-id", "name": "Zavisha ID", "value": ident}]}
        if not drop_description:
            r["markdown_description"] = description
        return r
    r = {"id": "10001", "key": "PRJ-7", "fields": {"summary": name, "customfield_10050": ident}}
    if not drop_description:
        r["fields"]["description"] = description
    return r


def hit(target, ident, key="1"):
    if target == "clickup":
        return {"id": "86abc00" + key, "custom_fields": [{"id": "f-id", "value": ident}]}
    return {"id": "1000" + key, "key": "PRJ-" + key, "fields": {"customfield_10050": ident}}


def page(target, hits, more=False):
    if target == "clickup":
        return {"tasks": hits, "has_more": more, "next_page": 1}
    r = {"issues": hits}
    if more:
        r["nextPageToken"] = "tok"
    return r


def observe(target, result, error=None, kind="search", uid="US-001"):
    return adapter_for(target).observe(uid, result, error, NOW, kind=kind, identity_field=DEST[target].identity_field)


TARGETS = pytest.mark.parametrize("target", ["clickup", "jira"])


def test_adapter_for():
    assert isinstance(adapter_for("clickup"), ClickUpAdapter) and isinstance(adapter_for("jira"), JiraAdapter)
    with pytest.raises(ValueError):
        adapter_for("trello")


def test_fixtures_have_the_documented_shapes():
    assert ClickUpAdapter().parse_write(load("clickup_create_task.json")) == ("86abc001", "https://app.clickup.com/t/86abc001")
    assert JiraAdapter().parse_write(load("jira_create_issue.json"))[0] == "PRJ-7"
    assert observe("clickup", load("clickup_get_task.json"), kind="read").status == "found"
    assert observe("jira", load("jira_get_issue.json"), kind="read").remote_id == "PRJ-7"
    o = observe("clickup", load("clickup_filter_tasks_hit.json"))  # a real hit has no custom_fields
    assert (o.status, o.detail) == ("error", "unverified candidates: 86abc001")
    assert observe("jira", load("jira_search_hit.json")).remote_id == "PRJ-7"
    assert observe("clickup", load("clickup_filter_tasks_empty.json")).status == "absent"
    assert observe("jira", load("jira_search_empty.json")).status == "absent"
    assert observe("clickup", load("clickup_filter_tasks_more.json")).detail == "incomplete search"
    assert observe("jira", load("jira_search_more.json")).detail == "incomplete search"


@TARGETS
def test_create_call_sets_identity_field_not_title(target):
    u, d = unit(), DEST[target]
    call = adapter_for(target).create_call(u, d)
    assert isinstance(call, ToolCall)
    a = call.arguments
    if target == "clickup":
        assert call.tool == "clickup_create_task"
        assert a["custom_fields"] == [{"id": "f-id", "value": "US-001"}]
        assert a["list_id"] == "L1" and a["name"] == "A title" and a["markdown_description"] == BODY
    else:
        assert call.tool == "createJiraIssue"
        assert a["additional_fields"] == {"customfield_10050": "US-001"}
        assert a["summary"] == "A title" and a["description"] == BODY and a["contentFormat"] == "markdown"
        assert (a["cloudId"], a["projectKey"], a["issueType"]) == ("c-1", "PRJ", "Story")
    assert "US-001" not in json.dumps({k: v for k, v in a.items() if k not in ("custom_fields", "additional_fields")})


@TARGETS
def test_create_call_has_no_status_tags_assignees(target):
    a = adapter_for(target).create_call(unit(), DEST[target]).arguments
    assert not FORBIDDEN & set(a)


@TARGETS
def test_update_call_touches_only_name_description_identity(target):
    call = adapter_for(target).update_call(unit(), DEST[target], "RID")
    flat = set(call.arguments) | set(call.arguments.get("fields", {}))
    assert not FORBIDDEN & flat
    if target == "clickup":
        assert call.tool == "clickup_update_task"
        assert set(call.arguments) == {"task_id", "name", "markdown_description", "custom_fields"}
        assert call.arguments["task_id"] == "RID"
        assert call.arguments["custom_fields"] == [{"id": "f-id", "value": "US-001"}]
    else:
        assert call.tool == "editJiraIssue"
        assert set(call.arguments) == {"cloudId", "issueIdOrKey", "fields", "additional_fields", "contentFormat"}
        assert set(call.arguments["fields"]) == {"summary", "description"}
        assert call.arguments["additional_fields"] == {"customfield_10050": "US-001"}
        assert call.arguments["contentFormat"] == "markdown" and call.arguments["issueIdOrKey"] == "RID"


def test_read_calls():
    c = adapter_for("clickup").read_call(DEST["clickup"], "T1")
    assert (c.tool, c.arguments) == ("clickup_get_task", {"task_id": "T1", "include": ["custom_fields", "description"]})
    j = adapter_for("jira").read_call(DEST["jira"], "PRJ-7")
    assert j.tool == "getJiraIssue" and j.arguments["responseContentFormat"] == "markdown"
    assert j.arguments["issueIdOrKey"] == "PRJ-7" and j.arguments["cloudId"] == "c-1"


def test_search_calls():
    c = adapter_for("clickup").search_call(DEST["clickup"], "US-001")
    assert c.tool == "clickup_filter_tasks"
    assert c.arguments == {"list_ids": ["L1"], "custom_fields": [{"field_id": "f-id", "operator": "==", "value": "US-001"}],
                           "include_closed": True, "subtasks": True}
    assert adapter_for("clickup").search_call(DEST["clickup"], "US-001", 2).arguments["page"] == 2
    j = adapter_for("jira").search_call(DEST["jira"], "US-001")
    assert j.tool == "searchJiraIssuesUsingJql" and j.arguments["cloudId"] == "c-1"
    assert j.arguments["jql"] == 'project = "PRJ" AND cf[10050] ~ "\\"US-001\\""'
    assert "customfield_10050" in j.arguments["fields"] and "nextPageToken" not in j.arguments
    assert adapter_for("jira").search_call(DEST["jira"], "US-001", "tok").arguments["nextPageToken"] == "tok"


@TARGETS
def test_parse_write_requires_id(target):
    ad = adapter_for(target)
    ok = {"id": "9", "url": "https://x/9"} if target == "clickup" else {"key": "PRJ-9", "id": "9"}
    assert ad.parse_write(ok)[0] in ("9", "PRJ-9")
    for bad in ({}, {"url": "https://x"}, {"id": ""}, {"error": "boom"}, {"errors": {"a": "b"}}):
        with pytest.raises(ValueError):
            ad.parse_write(bad)
    if target == "jira":
        with pytest.raises(ValueError):
            ad.parse_write(load("jira_create_error200.json"))
        with pytest.raises(ValueError):
            ad.parse_write({"id": "10001"})  # an id without a key is not a success


def test_clickup_parse_write_reads_the_live_create_result():
    # the live clickup_create_task result of the ClickUp MCP server (Task 13)
    live = {"success": True, "task_id": "1249zq72z5c", "task_url": "https://app.clickup.com/t/1249zq72z5c"}
    assert ClickUpAdapter().parse_write(live) == ("1249zq72z5c", "https://app.clickup.com/t/1249zq72z5c")
    with pytest.raises(ValueError):
        ClickUpAdapter().parse_write({"success": False, "task_id": "1249zq72z5c"})


@TARGETS
def test_observe_error_is_error_not_absent(target):
    assert observe(target, None, "tool failed").status == "error"
    assert observe(target, None, None).status == "error"
    assert observe(target, {"error": "403"}).status == "error"
    assert observe(target, {"error": "403"}, kind="read").status == "error"
    o = observe(target, page(target, []), "timeout")
    assert o.status == "error" and o.detail == "timeout" and o.remote_id is None


@TARGETS
def test_observe_empty_search_is_absent(target):
    o = observe(target, page(target, []))
    assert (o.status, o.remote_id, o.remote_sha) == ("absent", None, None)


@TARGETS
def test_observe_malformed_search_is_error_not_absent(target):
    assert observe(target, {}).status == "error"  # 200 without the list key


@TARGETS
def test_observe_duplicate_identity_is_error(target):
    o = observe(target, page(target, [hit(target, "US-001", "1"), hit(target, "US-001", "2")]))
    assert o.status == "error" and "duplicate identity" in o.detail


@TARGETS
def test_observe_duplicate_across_pages_is_error(target):
    pages = [page(target, [hit(target, "US-001", "1")], more=True), page(target, [hit(target, "US-001", "2")])]
    assert observe(target, pages).detail == "duplicate identity"


@TARGETS
def test_observe_incomplete_pages_is_error(target):
    assert observe(target, page(target, [hit(target, "US-001")], more=True)).detail == "incomplete search"
    pages = [page(target, [], more=True), page(target, [hit(target, "US-001")], more=True)]
    assert observe(target, pages).detail == "incomplete search"
    done = [page(target, [], more=True), page(target, [hit(target, "US-001")])]
    assert observe(target, done).status == "found"


@TARGETS
def test_observe_search_verifies_identity_client_side(target):
    wrong = [hit(target, "US-002", "1"), hit(target, "", "2"), hit(target, None, "3")]
    assert observe(target, page(target, wrong)).status == "absent"
    mixed = page(target, [hit(target, "US-002", "1"), hit(target, "US-001", "2")])
    o = observe(target, mixed)
    assert o.status == "found" and o.remote_id in ("86abc002", "PRJ-2")
    assert observe(target, page(target, [hit(target, "us-001")])).status == "absent"  # exact, case-sensitive
    assert observe(target, page(target, [hit(target, "US-0011")])).status == "absent"


@TARGETS
def test_observe_search_hit_without_content_has_no_sha(target):
    o = observe(target, page(target, [hit(target, "US-001")]))
    assert o.status == "found" and o.remote_sha is None and o.observed_at == NOW


@TARGETS
def test_observe_search_hit_with_content_has_sha(target):
    h = hit(target, "US-001")
    full = read_result(target)
    if target == "clickup":
        h.update(name=full["name"], markdown_description=full["markdown_description"])
    else:
        h["fields"].update(summary="A title", description=BODY)
    o = observe(target, page(target, [h]))
    assert o.remote_sha == adapter_for(target).remote_sha(full)


@TARGETS
def test_observe_read_found_has_sha(target):
    r = read_result(target)
    o = observe(target, r, kind="read")
    assert o.status == "found" and o.remote_sha == adapter_for(target).remote_sha(r) and o.remote_sha


@TARGETS
def test_observe_read_identity_mismatch_is_error(target):
    for ident in ("US-002", "", None):
        o = observe(target, read_result(target, ident=ident), kind="read")
        assert o.status == "error" and o.detail == "identity field mismatch"


@TARGETS
def test_observe_missing_description_gives_no_sha(target):
    r = read_result(target, drop_description=True)
    o = observe(target, r, kind="read")
    assert o.status == "found" and o.remote_sha is None
    assert adapter_for(target).remote_sha(r) is None
    empty = adapter_for(target).remote_sha(read_result(target, description=""))
    assert empty is not None  # empty is not missing


@TARGETS
def test_observe_rejects_naive_now(target):
    with pytest.raises(ValueError):
        adapter_for(target).observe("US-001", None, "x", datetime(2026, 12, 6), kind="read",
                                    identity_field=DEST[target].identity_field)


@TARGETS
def test_remote_sha_stable_across_format(target):
    ad = adapter_for(target)
    sent = "## Heading\n\nA **bold** word and `code` and 1\\*2.\n\n- one\n- two\n"
    variants = [
        sent,
        sent.replace("- ", "* "),
        sent.replace("**bold**", "__bold__"),
        sent.replace("\n", "\r\n"),
        sent.replace("\n\n", "\n\n\n\n"),
        sent.replace("1\\*2", "1*2").replace("1*2", "1\\*2"),
        sent.replace("**bold**", "bold").replace("`code`", "code"),  # ClickUp plain text
        "\n" + sent + "\n\n",
    ]
    shas = {ad.remote_sha(read_result(target, description=v)) for v in variants}
    assert len(shas) == 1 and None not in shas
    assert ad.remote_sha(read_result(target, description=sent + "More.\n")) not in shas
    assert ad.remote_sha(read_result(target, name="Other", description=sent)) not in shas


def test_clickup_description_key_order():
    ad = ClickUpAdapter()
    base = {"name": "N"}
    md = ad.remote_sha({**base, "markdown_description": "x"})
    assert ad.remote_sha({**base, "text_content": "x"}) == md
    assert ad.remote_sha({**base, "description": "x"}) == md
    assert ad.remote_sha({**base, "markdown_description": "", "text_content": "x"}) == md
    assert ad.remote_sha({**base, "markdown_description": "x", "description": "y"}) == md


def test_jira_adf_description_is_not_comparable():
    r = read_result("jira")
    r["fields"]["description"] = {"type": "doc", "version": 1, "content": []}
    assert JiraAdapter().remote_sha(r) is None


@TARGETS
def test_too_long_rejected(target):
    ad = adapter_for(target)
    long_name = unit(title="t" * (ad.name_limit + 1))
    long_body = unit(body="b" * (ad.description_limit + 1))
    assert ad.limits_check(long_name) == ["too long: name"]
    assert ad.limits_check(long_body) == ["too long: description"]
    assert ad.limits_check(unit(title="t" * ad.name_limit, body="b" * ad.description_limit)) == []
    for u in (long_name, long_body):
        with pytest.raises(ValueError, match="too long"):
            ad.create_call(u, DEST[target])
        with pytest.raises(ValueError, match="too long"):
            ad.update_call(u, DEST[target], "RID")


def test_limits_values():
    assert (ClickUpAdapter.name_limit, ClickUpAdapter.description_limit) == (255, 50000)
    assert (JiraAdapter.name_limit, JiraAdapter.description_limit) == (255, 30000)


def test_clickup_search_includes_closed_and_subtasks():
    a = adapter_for("clickup").search_call(DEST["clickup"], "US-001").arguments
    assert a["include_closed"] is True and a["subtasks"] is True


def bare(target, key="1"):
    """A search hit that does not expose the identity field (what a real search returns)."""
    if target == "clickup":
        return {"id": "86abc00" + key, "name": "A title"}
    return {"id": "1000" + key, "key": "PRJ-" + key, "fields": {}}


def bare_id(target, key="1"):
    return "86abc00" + key if target == "clickup" else "PRJ-" + key


@TARGETS
def test_observe_unexposed_hit_is_unverified_candidate_with_calls(target):
    ad = adapter_for(target)
    res = page(target, [bare(target)])
    o = observe(target, res)
    assert (o.status, o.detail) == ("error", "unverified candidates: " + bare_id(target))
    calls = ad.candidate_calls(DEST[target], res)
    assert [c.arguments for c in calls] == [ad.read_call(DEST[target], bare_id(target)).arguments]


@TARGETS
def test_observe_exposed_other_value_is_non_match(target):
    o = observe(target, page(target, [hit(target, "US-002"), hit(target, None, "2")]))
    assert o.status == "absent"
    assert adapter_for(target).candidate_calls(DEST[target], page(target, [hit(target, "US-002")])) == []


@TARGETS
def test_observe_too_many_candidates_is_error_without_calls(target):
    res = page(target, [bare(target, str(i)) for i in range(6)])
    o = observe(target, res)
    assert (o.status, o.detail) == ("error", "too many unverified candidates")
    assert adapter_for(target).candidate_calls(DEST[target], res) == []
    five = page(target, [bare(target, str(i)) for i in range(5)])
    assert len(adapter_for(target).candidate_calls(DEST[target], five)) == 5


@TARGETS
def test_observe_verified_plus_candidate_is_error_and_reads_both(target):
    res = page(target, [hit(target, "US-001", "1"), bare(target, "2")])
    o = observe(target, res)
    assert o.status == "error" and o.detail == "unverified candidates: " + bare_id(target, "2")
    ids = {c.arguments.get("task_id") or c.arguments.get("issueIdOrKey")
           for c in adapter_for(target).candidate_calls(DEST[target], res)}
    assert ids == {bare_id(target, "2"), bare_id(target, "1")}


@TARGETS
def test_observe_candidates_kinds(target):
    ad = adapter_for(target)
    mine, other = read_result(target), read_result(target, ident="US-002")
    o = observe(target, [other, mine], kind="candidates")
    assert o.status == "found" and o.remote_sha == ad.remote_sha(mine) and o.remote_id in ("86abc001", "PRJ-7")
    assert observe(target, [other], kind="candidates").status == "absent"
    assert observe(target, [read_result(target, ident=None)], kind="candidates").status == "absent"
    two = observe(target, [mine, read_result(target)], kind="candidates")
    assert (two.status, two.detail) == ("error", "duplicate identity")
    assert observe(target, [mine, {"error": "404"}], kind="candidates").status == "error"
    assert observe(target, [mine], None, kind="candidates").status == "found"
    assert observe(target, [], kind="candidates").status == "error"
    assert observe(target, None, "boom", kind="candidates").status == "error"


@TARGETS
def test_observe_unknown_kind_raises(target):
    for kind in ("find", "", "READ"):
        with pytest.raises(ValueError):
            observe(target, page(target, []), kind=kind)


@TARGETS
def test_observe_error_messages_body_is_error(target):
    for kind in ("read", "search"):
        o = observe(target, {"errorMessages": ["Issue does not exist"]}, kind=kind)
        assert o.status == "error" and "Issue does not exist" in o.detail
