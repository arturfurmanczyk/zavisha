"""Skill texts of the diagram plugin and the places in zavisha that point to /diagram:setup."""
import re
from pathlib import Path

from zavisha_core.results import CheckStatus
from zavisha_core.skill_lint import _next_steps_section, lint_next_steps, lint_skill, lint_user_commands, repo_commands

REPO = Path(__file__).resolve().parents[1]
SETUP = REPO / "plugins" / "diagram" / "skills" / "setup"
ZAVISHA = REPO / "plugins" / "zavisha" / "skills"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _outside_fences(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.DOTALL)


def _description(text: str) -> str:
    return next(ln[len("description:"):].strip() for ln in text.splitlines() if ln.startswith("description:"))


def test_setup_skill_passes_lint():
    results = (lint_skill(SETUP) + lint_next_steps(SETUP, repo_commands(REPO / "plugins"))
               + lint_user_commands(SETUP))
    assert all(r.status is CheckStatus.PASSED for r in results), [r for r in results if r.status is not CheckStatus.PASSED]


def test_setup_skill_description():
    desc = _description(_text(SETUP / "SKILL.md"))
    assert desc.startswith("Zavisha workshop (the user may write Zawisza).")
    assert "(obrazki diagramów, PNG, SVG, draw.io)" in desc
    assert "Do not use" in desc and len(desc) <= 1024


def test_setup_skill_never_installs():
    text = _text(SETUP / "SKILL.md")
    outside = _outside_fences(text)
    assert "winget install" not in outside and "brew install" not in outside
    fenced = "".join(re.findall(r"```.*?```", text, flags=re.DOTALL))
    assert "winget install JGraph.Draw" in fenced and "brew install --cask drawio" in fenced
    lower = outside.lower()
    assert "the user runs" in lower and "never installs" in lower
    for cmd in ("diagram.py\" renderers", "setup --pictures auto", "setup --pictures off"):
        assert cmd in text, cmd
    for option in ("Turn pictures on (Recommended)", "No pictures", "Install draw.io Desktop (Recommended)",
                   "Pictures later"):
        assert option in text, option
    # "Pictures later" writes nothing
    later = next(ln for ln in text.splitlines() if "Pictures later" in ln and "writes nothing" in ln.lower())
    assert later


def test_init_offers_diagram_setup():
    text = _text(ZAVISHA / "init" / "SKILL.md")
    line = next(ln for ln in text.splitlines() if "/diagram:setup" in ln)
    assert "optional" in line.lower() and "diagram" in line
    assert len(_description(text)) <= 1024 and "Do not use" in _description(text)


def test_upgrade_offers_diagram_setup_without_editing_config():
    text = _text(ZAVISHA / "upgrade" / "SKILL.md")
    section = _next_steps_section(text)
    line = next(ln for ln in section.splitlines() if "/diagram:setup" in ln)
    assert "`diagrams`" in line and "config" in line
    assert "Never edit `knowledge/` files, `.zavisha/config.yml`" in text  # the rule stays
    assert "/diagram:setup" not in text.split("## Next steps")[0]  # only offered in What next


def test_doctor_skill_lists_pictures_row():
    text = " ".join(_text(ZAVISHA / "doctor" / "SKILL.md").split())
    assert "`doctor.diagram.pictures` (only with the `diagram` plugin installed, otherwise skipped; " \
           "the fix is `/diagram:setup`)" in text
