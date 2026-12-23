from zavisha_core.reference_reviews import (
    families_of, family_rounds, governing_decision, load_reviews, reference_source_ids, unreadable_reviews,
)


def _write(tmp_path, name, status="draft", context="First round.", features=(), decisions=(), sources=(),
           raw=None):
    folder = tmp_path / "knowledge" / "analysis" / "references"
    folder.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        (folder / name).write_text(raw, encoding="utf-8")
        return folder / name
    parts = [f"---\nstatus: {status}\nartifact: reference-review\n---\n",
             f"<!-- section: context -->\n{context}\n",
             "<!-- section: sources -->\n| Source | Shows | Checked |\n|---|---|---|\n"
             + "".join(f"| {s} | Product | 2026-01-01 |\n" for s in sources),
             "<!-- section: features -->\n| ID | Feature | Certainty | Source |\n|---|---|---|---|\n"
             + "".join(f"| {f} | Name of {f} | Seen | S-1 |\n" for f in features),
             "<!-- section: decisions -->\n| Feature | Question | Decision | Why |\n|---|---|---|---|\n"
             + "".join(f"| {f} | Q? | {d} | because |\n" for f, d in decisions)]
    path = folder / name
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def _kd(tmp_path):
    return tmp_path / "knowledge"


def test_reads_features_sources_and_decisions(tmp_path):
    _write(tmp_path, "booking.md", features=["FEA-1"], sources=["S-1", "INT-2"], decisions=[("FEA-1", "Want")])
    [r] = load_reviews(_kd(tmp_path))
    assert r.family == "booking" and r.round == 1 and not r.approved
    assert r.features[0].id == "FEA-1" and r.features[0].certainty == "seen"
    assert r.features[0].name == "Name of FEA-1"
    assert reference_source_ids([r]) == {"S-1", "INT-2"}
    assert r.sources[0].shows == "product"
    assert r.decisions[0].decision == "want"
    assert governing_decision([r], "FEA-1").decision == "want"


def test_template_placeholder_rows_are_ignored(tmp_path):
    path = _write(tmp_path, "t.md", features=["FEA-1", "FEA-9"])
    path.write_text(path.read_text(encoding="utf-8").replace("Name of FEA-9", "Example: something"), encoding="utf-8")
    [r] = load_reviews(_kd(tmp_path))
    assert [f.id for f in r.features] == ["FEA-1"]


def test_real_rows_that_start_with_example_are_kept(tmp_path):
    path = _write(tmp_path, "t.md", features=["FEA-1"], sources=["S-1"], decisions=[("FEA-1", "want")])
    path.write_text(path.read_text(encoding="utf-8").replace("| Q? |", "| Example: which day? |")
                    .replace("| 2026-01-01 |", "| Example: one page |"), encoding="utf-8")
    [r] = load_reviews(_kd(tmp_path))
    assert reference_source_ids([r]) == {"S-1"}
    assert governing_decision([r], "FEA-1").decision == "want"


def test_no_folder_gives_no_reviews(tmp_path):
    assert load_reviews(_kd(tmp_path)) == []
    assert unreadable_reviews(_kd(tmp_path)) == []


def test_numbered_file_naming_the_earlier_one_is_a_later_round(tmp_path):
    _write(tmp_path, "booking.md", features=["FEA-1"])
    _write(tmp_path, "booking-2.md", context="Follows analysis/references/booking.md.", features=["FEA-1"])
    reviews = load_reviews(_kd(tmp_path))
    assert [(r.family, r.round) for r in reviews] == [("booking", 1), ("booking", 2)]
    assert len(family_rounds(reviews, "booking")) == 2
    assert families_of(reviews, "FEA-1") == ["booking"]


def test_numbered_slug_without_the_earlier_name_is_its_own_review(tmp_path):
    _write(tmp_path, "step.md")
    _write(tmp_path, "step-2.md", context="Follows my-step.md and step.mdx and the slug step.")
    reviews = load_reviews(_kd(tmp_path))
    assert [(r.family, r.round) for r in reviews] == [("step", 1), ("step-2", 1)]


def test_numbered_slug_without_a_base_file_is_its_own_review(tmp_path):
    _write(tmp_path, "plan-2024.md", context="See plan.md")
    [r] = load_reviews(_kd(tmp_path))
    assert (r.family, r.round) == ("plan-2024", 1)


def test_third_round_may_name_the_second(tmp_path):
    _write(tmp_path, "b.md")
    _write(tmp_path, "b-2.md", context="Follows b.md")
    _write(tmp_path, "b-3.md", context="Follows b-2.md")
    assert [(r.family, r.round) for r in load_reviews(_kd(tmp_path))] == [("b", 1), ("b", 2), ("b", 3)]


def test_latest_approved_round_governs(tmp_path):
    _write(tmp_path, "b.md", status="approved", features=["FEA-1"], decisions=[("FEA-1", "want")])
    _write(tmp_path, "b-2.md", status="approved", context="Follows b.md", features=["FEA-1"],
           decisions=[("FEA-1", "reject")])
    g = governing_decision(load_reviews(_kd(tmp_path)), "FEA-1")
    assert g.decision == "reject" and g.path.name == "b-2.md" and g.approved and g.newer == ()


def test_newer_draft_with_another_decision_is_listed_with_both_files(tmp_path):
    _write(tmp_path, "b.md", status="approved", features=["FEA-1"], decisions=[("FEA-1", "want")])
    _write(tmp_path, "b-2.md", context="Follows b.md", features=["FEA-1"], decisions=[("FEA-1", "reject")])
    g = governing_decision(load_reviews(_kd(tmp_path)), "FEA-1")
    assert g.path.name == "b.md" and g.decision == "want"
    assert [(p.name, d) for p, d in g.newer] == [("b-2.md", "reject")]


def test_newer_draft_with_the_same_decision_is_not_listed(tmp_path):
    _write(tmp_path, "b.md", status="approved", features=["FEA-1"], decisions=[("FEA-1", "want")])
    _write(tmp_path, "b-2.md", context="Follows b.md", features=["FEA-1"], decisions=[("FEA-1", "want")])
    assert governing_decision(load_reviews(_kd(tmp_path)), "FEA-1").newer == ()


def test_without_an_approved_round_the_latest_draft_decides(tmp_path):
    _write(tmp_path, "b.md", features=["FEA-1"], decisions=[("FEA-1", "want")])
    _write(tmp_path, "b-2.md", context="Follows b.md", features=["FEA-1"], decisions=[("FEA-1", "change")])
    g = governing_decision(load_reviews(_kd(tmp_path)), "FEA-1")
    assert g.decision == "change" and g.path.name == "b-2.md" and not g.approved and g.newer == ()


def test_fea_in_two_unrelated_reviews_has_no_governing_decision(tmp_path):
    _write(tmp_path, "a.md", features=["FEA-1"], decisions=[("FEA-1", "want")])
    _write(tmp_path, "c.md", features=["FEA-1"], decisions=[("FEA-1", "want")])
    reviews = load_reviews(_kd(tmp_path))
    assert families_of(reviews, "FEA-1") == ["a", "c"]
    assert governing_decision(reviews, "FEA-1") is None
    assert governing_decision(reviews, "FEA-5") is None


def test_two_disagreeing_rows_give_no_decision(tmp_path):
    _write(tmp_path, "a.md", features=["FEA-1"], decisions=[("FEA-1", "want"), ("FEA-1", "reject")])
    assert governing_decision(load_reviews(_kd(tmp_path)), "FEA-1").decision == ""


def test_unreadable_review_is_reported(tmp_path):
    _write(tmp_path, "good.md")
    bad = _write(tmp_path, "bad.md", raw="---\nstatus: [oops\n---\nbody\n")
    assert unreadable_reviews(_kd(tmp_path)) == [bad]
    assert [r.path.name for r in load_reviews(_kd(tmp_path))] == ["good.md"]
