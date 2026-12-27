"""Rate sets of approved and sent offers are protected (K3, OFF-AC-15). All names, rates and amounts are made up."""
from __future__ import annotations


import pytest

from test_estimate_cli import Project
from test_estimate_market_cli import DEV, _accept, _refused, _three
from test_offer_price import build, private
from test_offer_secrets import _keep, _write
from zavisha_core.estimate_rates import RATES_REL
from zavisha_core.offer_private import private_path
from zavisha_core.offer_secrets import offer_rate_sets
from zavisha_core.results import CheckResult, CheckStatus

OFFER = "knowledge/offers/shop/offer-r1.md"


@pytest.fixture
def project(tmp_path, monkeypatch) -> Project:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    return Project(tmp_path)


def _freeze(root, how: str = "status: approved") -> None:
    text = (root / OFFER).read_text(encoding="utf-8")
    _write(root / OFFER, text.replace("status: draft", how, 1))


def _offer(root, cost_set: str = "own") -> None:
    build(root)
    _keep(root, "shop", 1, private(cost_set=cost_set))


# OFF-AC-15
@pytest.mark.parametrize("how", ["status: approved", 'status: draft\ndigest: "abc"'])
def test_a_frozen_offer_protects_the_clients_set_and_the_own_one(tmp_path, how):
    _offer(tmp_path)
    assert offer_rate_sets(tmp_path) == frozenset()
    _freeze(tmp_path, how)
    assert offer_rate_sets(tmp_path) == {"client", "own"}


def test_no_offers_and_no_own_set(tmp_path):
    assert offer_rate_sets(tmp_path) == frozenset()
    _offer(tmp_path, cost_set="")
    _freeze(tmp_path)
    assert offer_rate_sets(tmp_path) == {"client"}


def test_an_unreadable_offer_or_private_file_stops(tmp_path):
    _offer(tmp_path)
    _freeze(tmp_path)
    file = private_path(tmp_path, "shop", 1)
    good = file.read_bytes()
    _write(file, "settings: [131\n")
    result = offer_rate_sets(tmp_path)
    assert isinstance(result, CheckResult) and result.status is CheckStatus.ERROR and "131" not in result.message
    file.write_bytes(good)
    _write(tmp_path / OFFER, "no frontmatter\n")
    assert isinstance(offer_rate_sets(tmp_path), CheckResult)


def test_a_lost_private_file_leaves_the_clients_set_protected(tmp_path):
    _offer(tmp_path)
    _freeze(tmp_path)
    private_path(tmp_path, "shop", 1).unlink()
    assert offer_rate_sets(tmp_path) == {"client"}


# OFF-AC-15
def test_rates_set_refuses_to_change_the_sets_of_a_frozen_offer(project):
    root = project.root
    for name in ("client", "own", "free"):
        project.run("rates", "set", "--set", name, "--currency", "PLN", f"{DEV}=131")
    _offer(root)
    project.run("rates", "set", "--set", "client", f"{DEV}=133")  # a draft protects nothing
    _freeze(root)
    before = (root / RATES_REL).read_bytes()
    for name in ("client", "own"):
        output = project.run("rates", "set", "--set", name, f"{DEV}=137", code=1)
        assert "make a new set" in output and "137" not in output
    assert (root / RATES_REL).read_bytes() == before
    project.run("rates", "set", "--set", "free", f"{DEV}=137")
    _write(private_path(root, "shop", 1), "settings: [131\n")
    assert "131" not in project.run("rates", "set", "--set", "free", f"{DEV}=139", code=2)


# OFF-AC-15
def test_market_accept_refuses_to_change_the_set_of_a_frozen_offer(project):
    _three(project)
    _offer(project.root)
    _freeze(project.root)
    for name in ("client", "own"):  # lost from the rates file: not made again with other rates
        _refused(project, "restore", "--country", "PL", name=name)
    _write(project.root / OFFER, "no frontmatter\n")
    _refused(project, "offer-r1.md", "--country", "PL", name="other", status=2)


def test_market_accept_writes_the_set_of_a_draft_offer(project):
    _three(project)
    _offer(project.root)
    _accept(project, "--country", "PL", name="client")
