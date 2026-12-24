"""law.py: the command line of the law module (a fake service or a cut network, never a real one)."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from zavisha_core.web_fetch import Page

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "legal" / "scripts" / "law.py"

# Name lookup fails before anything of the project is imported, so no connection is possible.
CUT = """
import runpy, socket, sys
def refuse(*args, **kwargs):
    raise OSError("offline")
socket.getaddrinfo = refuse
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def load():
    spec = importlib.util.spec_from_file_location("law_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def service(in_force):
    def get(url, accept, language):
        data = {"title": "Ustawa", "inForce": in_force, "changeDate": "v1",
                "texts": [{"type": "U", "fileName": "akt.pdf"}],
                "references": {"Akty zmieniające": [{"id": "DU/2026/1", "date": "2099-09-27"}]}}
        if url.endswith(".pdf"):
            import pymupdf

            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((72, 120), "Art. 1.", fontname="tibo", fontsize=12)
            page.insert_text((130, 120), "Przepis obowiązujący tej ustawy.", fontname="tiro", fontsize=12)
            body = doc.tobytes()
            doc.close()
            return Page(url, "application/pdf", None, body)
        return Page(url, "application/json", None, json.dumps(data).encode("utf-8"))

    return get


def test_cli_prints_no_traceback_when_offline(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(REPO / "core"), "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run(
        [sys.executable, "-c", CUT, str(SCRIPT), "read", "--act", "DU/2014/827", "--article", "27",
         "--root", str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert done.returncode == 2
    assert "law.fetch" in done.stdout
    assert "Traceback" not in done.stdout + done.stderr


def test_cli_shows_upcoming_change_date(tmp_path, capsys):
    code = load().main(["show", "--act", "DU/2014/827", "--root", str(tmp_path)], get=service("IN_FORCE"))
    out = capsys.readouterr().out
    assert code == 0
    assert "2099-09-27" in out and "Articles: 1" in out


def test_cli_refuses_repealed_act_and_writes_nothing(tmp_path, capsys):  # AC-4
    law = load()
    for command in ("read", "cite"):
        code = law.main([command, "--act", "DU/2014/827", "--article", "1", "--root", str(tmp_path)],
                        get=service("NOT_IN_FORCE"))
        assert code == 1
        assert "law.repealed" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []
