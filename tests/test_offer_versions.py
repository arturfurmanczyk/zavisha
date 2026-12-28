"""Versions of an offer: remarks of the client, the next version and what changed. All data is made up."""
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from test_offer_edit import freeze, offer_of, project
from test_offer_new import EFFORT, ITEMS, no_outer_repository, passed, refused, snapshot, write_estimate  # noqa: F401
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_digest import check_frozen, content_digest, mark_sent, set_meta
from zavisha_core.offer_edit import leave_out, refresh_source, set_private, set_settings, set_stage, set_terms, treat
from zavisha_core.offer_letterhead import letterhead_digest, letterhead_path
from zavisha_core.offer_private import load_private, private_path, save_private, seal
from zavisha_core.offer_spec import load_offer
from zavisha_core.offer_versions import next_version, record_remark, write_changes
from zavisha_core.results import CheckStatus

NOW = date(2027, 3, 1)


def version(root, number):
    return root / "knowledge" / "offers" / "shop" / f"offer-r{number}.md"


def changes(path):
    text = path.read_text(encoding="utf-8")
    block = text.split("section: changes")[1].split("section:")[0]
    return [[c.strip() for c in line.strip().strip("|").split("|")] for line in block.splitlines()
            if line.startswith("|")][2:]


def priced(root, prices: dict[str, str], number: int = 1) -> None:
    """Put computed prices into the private file, as part B does, and renew the seal."""
    value = load_private(root, "shop", number)
    value = replace(value, prices={k: Decimal(v) for k, v in prices.items()})
    passed(save_private(root, "shop", number, value))
    path = version(root, number)
    path.write_bytes(set_meta(path.read_bytes().decode("utf-8"), "pricing_seal", f'"{seal(value)}"').encode("utf-8"))


def first_version(tmp_path):
    root = project(tmp_path)
    passed(set_settings(root, "shop", settlement="fixed-price", rate_set="client", offer_date=date(2027, 2, 1),
                        valid_days=30))
    passed(treat(root, "shop", "COST-001", "included", stage="1"))
    passed(set_terms(root, "shop", {"payment": "Within 14 days."}, remember=False))
    passed(set_private(root, "shop", party={"client": {"name": "Example Alfa"}, "seller": {"name": "Example Beta"}},
                       settings={"reserve": "10", "step": "100", "own_total": "5000", "amounts": {"liability": "900"}}))
    priced(root, {"stage.1": "3000", "once": "3000"})
    return root


def second_version(tmp_path):
    root = first_version(tmp_path)
    freeze(root)
    path, results = next_version(root, "shop", NOW, sent=False)
    passed(results)
    assert path == version(root, 2)
    return root


# --- next version -------------------------------------------------------------------------------------

# OFF-AC-16
def test_next_version_of_an_approved_offer(tmp_path):
    root = first_version(tmp_path)
    freeze(root)
    old = snapshot(root)
    path, results = next_version(root, "shop", NOW, sent=False)
    passed(results)
    now = snapshot(root)
    for name in ("knowledge/offers/shop/offer-r1.md", ".zavisha/estimate/offers/shop-r1.yml"):
        assert now[name] == old[name], name
    offer = load_offer(path)
    meta = offer.art.meta
    assert meta["status"] == "draft" and "digest" not in meta and "sent" not in meta
    assert (offer.context["Offer date"], offer.context["Valid until"]) == ("2027-03-01", "")
    assert offer.context["Settlement"] == "fixed-price"
    private = load_private(root, "shop", 2)
    before = load_private(root, "shop", 1)
    assert meta["pricing_seal"] == seal(private)
    assert private.key != before.key
    assert (private.client, private.seller) == (before.client, before.seller)
    settings = private.settings
    assert (settings.reserve, settings.step, settings.amounts) == (Decimal(10), Decimal(100), {"liability": Decimal(900)})
    assert settings.own_total is None and settings.own_stages == {} and private.prices == {}
    assert private.looked is None
    message = " ".join(r.message for r in results)
    assert "own total" in message and "5000" not in message
    assert changes(path) == []
    assert "offers/shop/offer-r2.md" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")


def test_a_draft_nobody_received_is_corrected_in_place(tmp_path):
    root = first_version(tmp_path)
    before = snapshot(root)
    _path, results = next_version(root, "shop", NOW, sent=False)
    refused(results, "corrected in place")
    assert snapshot(root) == before


# OFF-AC-15
def test_a_sent_draft_is_frozen_first(tmp_path):
    root = first_version(tmp_path)
    path, results = next_version(root, "shop", datetime(2027, 3, 1, 10), sent=True)
    passed(results)
    old = parse_artifact(version(root, 1))
    assert str(old.meta["sent"]) == "2027-03-01" and old.meta["digest"] == content_digest(old)
    assert [(r.check_id, r.status) for r in check_frozen(old)] == [("offer.frozen", CheckStatus.PASSED)]
    assert path == version(root, 2)


def test_a_sent_draft_with_a_changed_private_file_is_not_frozen(tmp_path):
    root = first_version(tmp_path)
    value = load_private(root, "shop", 1)
    passed(save_private(root, "shop", 1, replace(value, prices={"once": Decimal(1)})))
    before = snapshot(root)
    refused(next_version(root, "shop", NOW, sent=True)[1], "seal")
    assert snapshot(root) == before


def test_without_the_old_private_file_nothing_is_made(tmp_path):
    root = first_version(tmp_path)
    freeze(root)
    private_path(root, "shop", 1).unlink()
    before = snapshot(root)
    refused(next_version(root, "shop", NOW, sent=False)[1], "private file")
    assert snapshot(root) == before


def test_a_changed_frozen_version_is_refused(tmp_path):
    root = first_version(tmp_path)
    freeze(root)
    path = version(root, 1)
    path.write_bytes(path.read_bytes().replace(b"Within 14 days.", b"Within 41 days."))
    refused(next_version(root, "shop", NOW, sent=False)[1], "digest")


def test_the_letterhead_is_copied(tmp_path):
    root = first_version(tmp_path)
    head = letterhead_path(root, "shop", 1)
    head.write_bytes(b"made-up letterhead")
    value = load_private(root, "shop", 1)
    passed(save_private(root, "shop", 1, replace(value, letterhead=letterhead_digest(head))))
    freeze(root)
    passed(next_version(root, "shop", NOW, sent=False)[1])
    assert letterhead_path(root, "shop", 2).read_bytes() == b"made-up letterhead"
    assert load_private(root, "shop", 2).letterhead == letterhead_digest(head)


def test_a_missing_letterhead_is_named(tmp_path):
    root = first_version(tmp_path)
    value = load_private(root, "shop", 1)
    passed(save_private(root, "shop", 1, replace(value, letterhead="0" * 64)))
    freeze(root)
    before = snapshot(root)
    refused(next_version(root, "shop", NOW, sent=False)[1], "shop-r1-letterhead.docx")
    assert snapshot(root) == before


# OFF-AC-15
def test_an_interrupted_second_write_leaves_everything_as_it_was(tmp_path, monkeypatch):
    root = first_version(tmp_path)
    before = snapshot(root)

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("zavisha_core.offer_versions._add_to_index", broken)
    refused(next_version(root, "shop", NOW, sent=True)[1])
    assert snapshot(root) == before


def test_a_new_approved_round_leaves_a_named_gap(tmp_path):
    root = second_version(tmp_path)
    items = ITEMS + ["| WI-005 | Export | build | first | REQ-005 | S-001 |"]
    effort = EFFORT + ["| SPEC-developer | WI-005 | 1 / 2 / 3 | a |  | proposed |  |"]
    write_estimate(root, 2, items=items, effort=effort)
    results = refresh_source(root, "shop")
    passed(results)
    assert "need a stage or to be left out: WI-005" in " ".join(r.message for r in results)


# --- remarks ------------------------------------------------------------------------------------------

def test_remarks_are_recorded_and_open_ones_carried_over(tmp_path):
    root = second_version(tmp_path)
    passed(record_remark(root, "shop", text="Asks for a lower | price", role="STK-001", outcome="open"))
    passed(record_remark(root, "shop", text="Asks for more reports", role="STK-001", outcome="rejected",
                         reason="Outside the scope"))
    assert changes(version(root, 2))[1] == ["Asks for more reports", "STK-001", "rejected", "", "Outside the scope"]
    freeze_version(root, 2)
    passed(next_version(root, "shop", NOW, sent=False)[1])
    assert len(changes(version(root, 3))) == 1
    text = version(root, 3).read_text(encoding="utf-8")
    assert "Asks for a lower \\| price" in text and "more reports" not in text


def freeze_version(root, number):
    path = version(root, number)
    text = set_meta(path.read_bytes().decode("utf-8"), "status", "approved")
    path.write_bytes(text.encode("utf-8"))
    digest = content_digest(parse_artifact(path))
    path.write_bytes(set_meta(text, "digest", f'"{digest}"').encode("utf-8"))


@pytest.mark.parametrize("arguments, fragment", [
    ({"text": "Offers 90 000 PLN", "role": "STK-001", "outcome": "open"}, "amount"),
    ({"text": "Lower it", "role": "STK-001", "outcome": "rejected", "reason": "we need 5000 zł"}, "amount"),
    ({"text": "Lower it", "role": "STK-001", "outcome": "rejected"}, "reason"),
    ({"text": "Lower it", "role": "the boss", "outcome": "open"}, "role"),
    ({"text": "Lower it", "role": "STK-001", "outcome": "maybe"}, "outcome"),
    ({"text": " ", "role": "STK-001", "outcome": "open"}, "empty"),
])
def test_wrong_remarks_change_nothing(tmp_path, arguments, fragment):
    root = second_version(tmp_path)
    before = snapshot(root)
    message = refused(record_remark(root, "shop", **arguments), fragment)
    assert "90" not in message and "5000" not in message
    assert snapshot(root) == before


def test_remarks_need_a_draft_of_a_later_version(tmp_path):
    root = first_version(tmp_path)
    refused(record_remark(root, "shop", text="x", role="STK-001", outcome="open"), "first version")
    freeze(root)
    refused(record_remark(root, "shop", text="x", role="STK-001", outcome="open"), "approved or sent")


# --- changes ------------------------------------------------------------------------------------------

# OFF-AC-16
def test_changes_need_a_cause_each(tmp_path):
    root = second_version(tmp_path)
    passed(record_remark(root, "shop", text="Asks for less", role="STK-001", outcome="accepted"))
    passed(set_stage(root, "shop", "1", "Start", "once"))
    passed(leave_out(root, "shop", ["WI-002"], "Moved to later"))
    passed(treat(root, "shop", "COST-002", "client-pays"))
    passed(set_terms(root, "shop", {"payment": "Within 30 days."}, remember=False))
    priced(root, {"stage.1": "2000", "once": "2000"}, 2)
    before = snapshot(root)
    message = refused(write_changes(version(root, 2), {"stage:1": "their wish"}), "cause")
    for key in ("scope:2", "treatment:WI-002", "treatment:COST-002", "term:payment", "settings"):
        assert key in message, key
    assert snapshot(root) == before
    causes = {key: "their wish" for key in ("stage:1", "scope:2", "treatment:WI-002", "treatment:COST-002",
                                            "term:payment", "settings")}
    refused(write_changes(version(root, 2), {**causes, "term:dates": "x"}), "term:dates")
    refused(write_changes(version(root, 2), {**causes, "settings": "now 2 000 PLN"}), "amount")
    passed(write_changes(version(root, 2), causes))
    rows = changes(version(root, 2))
    assert rows[0][:3] == ["Asks for less", "STK-001", "accepted"]
    assert [(r[3], r[4]) for r in rows[1:]] == [
        ("stage 1: changed", "their wish"), ("scope of stage 2: changed", "their wish"),
        ("treatment of COST-002: changed", "their wish"), ("treatment of WI-002: added", "their wish"),
        ("term: Payment: changed", "their wish"), ("settings of the offer: changed", "their wish"),
        ("the price changed", "")]
    assert "2000" not in version(root, 2).read_text(encoding="utf-8")
    passed(write_changes(version(root, 2), causes))
    assert changes(version(root, 2)) == rows


def test_unchanged_price_and_no_changes(tmp_path):
    root = second_version(tmp_path)
    priced(root, {"stage.1": "3000", "once": "3000"}, 2)
    passed(set_private(root, "shop", settings={"own_total": "5000"}))
    passed(write_changes(version(root, 2), {}))
    assert [r[3] for r in changes(version(root, 2))] == ["the price is unchanged"]


def test_changes_need_a_computed_price(tmp_path):
    root = second_version(tmp_path)
    refused(write_changes(version(root, 2), {}), "price")


def test_the_first_version_has_nothing_to_compare(tmp_path):
    root = first_version(tmp_path)
    refused(write_changes(version(root, 1), {}), "first version")


def test_marking_an_offer_keeps_the_message_of_estimates(tmp_path):
    root = first_version(tmp_path)
    assert mark_sent(version(root, 1), datetime(2027, 3, 1))[0].check_id == "offer.sent"
    other = root / "note.md"
    other.write_bytes(b"---\nartifact: note\nstatus: draft\n---\n")
    result = mark_sent(other, datetime(2027, 3, 1))[0]
    assert (result.check_id, result.message) == ("estimate.sent", "only an estimate or a cost case is marked as sent")


def test_a_broken_changes_table_gives_a_result(tmp_path):
    root = second_version(tmp_path)
    path = version(root, 2)
    path.write_bytes(path.read_bytes().replace(b"| What changed |", b"| Difference |"))
    refused(record_remark(root, "shop", text="x", role="STK-001", outcome="open"), "What changed")
    priced(root, {"once": "1"}, 2)
    refused(write_changes(path, {"settings": "their wish"}), "What changed")
    assert b"Difference" in path.read_bytes()


SECTION_LABELS = {"need": "what you need", "client-part": "what you provide",
                  "excluded": "what the price does not include", "assumptions": "assumptions"}


def comparable(tmp_path):
    """A version 2 that differs from version 1 in nothing that is listed."""
    root = second_version(tmp_path)
    priced(root, {"stage.1": "3000", "once": "3000"}, 2)
    passed(set_private(root, "shop", settings={"own_total": "5000"}))
    return root


def edit_section(root, section, edit):
    path = version(root, 2)
    head, marker, rest = path.read_text(encoding="utf-8").partition(f"<!-- section: {section} -->")
    body, following, tail = rest.partition("<!-- section:")
    assert marker and following
    path.write_bytes((head + marker + edit(body) + following + tail).encode("utf-8"))


# OFF-AC-16
@pytest.mark.parametrize("section", list(SECTION_LABELS))
def test_a_changed_section_is_named_and_needs_a_cause(tmp_path, section):
    root = comparable(tmp_path)
    edit_section(root, section, lambda body: body.rstrip() + "\n\nA made-up new sentence.\n\n")
    before = snapshot(root)
    refused(write_changes(version(root, 2), {}), section)
    assert snapshot(root) == before
    passed(write_changes(version(root, 2), {section: "their wish"}))
    assert [(r[3], r[4]) for r in changes(version(root, 2))] == [
        (f"{SECTION_LABELS[section]}: changed", "their wish"), ("the price is unchanged", "")]
    block = version(root, 2).read_text(encoding="utf-8").split("section: changes")[1]
    assert "made-up new sentence" not in block


def test_white_space_alone_changes_no_section(tmp_path):
    root = comparable(tmp_path)
    for section in SECTION_LABELS:
        edit_section(root, section, lambda body: "\n\n" + body.replace(" ", "  ").replace("\n", "\n\n"))
    passed(write_changes(version(root, 2), {}))
    assert [r[3] for r in changes(version(root, 2))] == ["the price is unchanged"]
