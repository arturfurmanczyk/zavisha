"""The architect plugin ships its own chain.py (vendored from analyst) and it works from its own folder."""
import importlib.util
from pathlib import Path

from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
ARCH = REPO / "plugins" / "architect"


def _cli():
    spec = importlib.util.spec_from_file_location("arch_chain_cli", ARCH / "scripts" / "chain.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_vendored_chain_is_identical_to_analyst_copy():
    assert (ARCH / "scripts" / "chain.py").read_bytes() == (REPO / "plugins" / "analyst" / "scripts" / "chain.py").read_bytes()


def test_vendored_chain_creates_register_and_asks(tmp_path):
    cli = _cli()
    assert cli.PLUGIN == ARCH
    lines, results = cli.run(["ask", "--skill", "adr", "--question", "Which store?", "--default", "no data"], root=tmp_path)
    assert all(r.status is CheckStatus.PASSED for r in results), results
    assert (tmp_path / "knowledge" / "analysis" / "assumptions.md").is_file()
    assert any(line.startswith("Q-") for line in lines)
