"""Publishing behind a password: the worker (run under Node), the bundle, the wrangler calls, the check that nothing
answers without the password, the record and taking down. No test contacts Cloudflare or npm."""
import base64
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "plugins" / "prototype" / "scripts"
TEMPLATES = REPO / "plugins" / "prototype" / "templates"
NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
PASSWORD = "zażółć-gęślą-jaźń"
LOCKED = (401, {"www-authenticate": 'Basic realm="Prototype"', "x-robots-tag": "noindex, nofollow"})
MAP = """screens:
  - {id: start, name: Start, purpose: Entry, source: docs/story.md, assumption: false}
"""

sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("proto_publish", SCRIPTS / "proto_publish.py")
pp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pp)


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root,
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("built") / "project"
    root.mkdir()
    git(root, "init", "-q", "-b", "change/orders")
    git(root, "commit", "-q", "--allow-empty", "-m", "start")
    git(root, "switch", "-q", "-c", "proto/orders")
    shutil.copytree(TEMPLATES / "app", root / "prototype" / "app")
    (root / "prototype" / "app" / "data" / "orders.json").write_text('[{"id": "żółw"}]', encoding="utf-8")
    (root / "prototype" / "app" / ".secret").write_text("x", encoding="utf-8")
    (root / "prototype" / "screens.yml").write_text(MAP, encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "story.md").write_text("story", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "prototype")
    git(root, "switch", "-q", "-c", "proto/unmarked")
    (root / "prototype" / "app" / "extra.html").write_text("<html></html>", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "a page without the marker")
    git(root, "switch", "-q", "change/orders")
    return root


@pytest.fixture
def project(built, tmp_path):
    return Path(shutil.copytree(built, tmp_path / "project"))


class FakeWrangler(pp.Wrangler):
    """Records the calls and what stood in the working folder; answers like wrangler does."""

    def __init__(self, fail=(), url="https://ab12cd.orders-x1.pages.dev", error="boom for anna@klient.pl"):
        self.error = error
        self.calls, self.folders, self.fail, self.url = [], [], fail, url
        super().__init__(run=self._answer, which=lambda n: "/bin/" + n)

    def _answer(self, cmd, cwd, env, timeout):
        args = cmd[3:]
        self.calls.append(cmd)
        self.folders.append(sorted(p.name for p in Path(cwd).iterdir()))
        self.env = env
        failed = any(f in args for f in self.fail)
        if "deploy" in args and not failed and self.url:
            Path(env["WRANGLER_OUTPUT_FILE_PATH"]).write_text(
                json.dumps({"type": "pages-deploy", "url": self.url}) + "\n", encoding="utf-8")
        out = pp.WRANGLER.split("@")[1] if "--version" in args else ""
        return subprocess.CompletedProcess(cmd, 1 if failed else 0, out, self.error if failed else "")

    def named(self, word):
        return [c for c in self.calls if word in c]


def locked(url):
    return LOCKED


def ready(project, wrangler=None):
    pp.setup(project, "proto/orders", "orders", TEMPLATES, NOW, wrangler or FakeWrangler())


# ----- the worker, under Node -----------------------------------------------------------------------------------

RUNNER = """
import { pathToFileURL } from "node:url";
const worker = (await import(pathToFileURL(process.argv[2]).href)).default;
const out = [];
for (const [method, path, auth, env] of JSON.parse(process.argv[3])) {
  const headers = auth === null ? {} : { Authorization: auth };
  const r = await worker.fetch(new Request("https://x.pages.dev" + path, { method, headers }), env);
  out.push([r.status, Object.fromEntries(r.headers), Buffer.from(await r.arrayBuffer()).toString("base64")]);
}
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def bundle(built, tmp_path_factory):
    out = tmp_path_factory.mktemp("bundle") / "b"
    app = tmp_path_factory.mktemp("app") / "app"
    with pp.exported_app(built, git(built, "rev-parse", "proto/orders")) as exported:
        shutil.copytree(exported, app)
    return out, pp.build_bundle(app, out, TEMPLATES), app


def ask(bundle, tmp_path, *requests):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    module = tmp_path / "worker.mjs"
    shutil.copyfile(bundle[0] / "_worker.js", module)
    runner = tmp_path / "run.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run([node, str(runner), str(module), json.dumps(requests)], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return [(s, h, base64.b64decode(b)) for s, h, b in json.loads(done.stdout)]


def basic(password, user="client"):
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def test_worker_gives_nothing_without_the_password(bundle, tmp_path):
    env = {"PROTOTYPE_PASSWORD": PASSWORD}
    bad = [None, "", basic("wrong"), basic(PASSWORD[:-1]), basic(PASSWORD + "x"), basic(""), "Basic ???",
           "Bearer token", "Basic " + base64.b64encode(PASSWORD.encode()).decode()]
    requests = [["GET", p, a, env] for a in bad for p in ("/", "/index.html", "/data/orders.json", "/robots.txt")]
    requests += [["POST", "/", None, env], ["GET", "/%zz", None, env]]
    for status, headers, body in ask(bundle, tmp_path, *requests):
        assert status == 401 and body == b"Password required."
        assert "noindex" in headers["x-robots-tag"] and headers["cache-control"] == "no-store"
        assert 'realm="Prototype"' in headers["www-authenticate"]


def test_worker_is_closed_without_a_real_password(bundle, tmp_path):
    envs = [{}, {"PROTOTYPE_PASSWORD": ""}, {"PROTOTYPE_PASSWORD": "short"}, {"PROTOTYPE_PASSWORD": "elevenchars"}]
    requests = [["GET", "/", basic(e.get("PROTOTYPE_PASSWORD", "")), e] for e in envs]
    for status, headers, body in ask(bundle, tmp_path, *requests):
        assert status == 503 and b"PROTOTYP" not in body and "noindex" in headers["x-robots-tag"]


def test_worker_serves_the_app_with_the_password(bundle, tmp_path):
    env, auth, app = {"PROTOTYPE_PASSWORD": PASSWORD}, basic(PASSWORD, "anyone"), bundle[2]
    paths = ["/", "/index.html", "/app.css", "/data/orders.json", "/data/", "/nope", "/__proto__", "/constructor",
             "/data/README.md", "/.secret", "/../screens.yml", "/%zz"]
    answers = dict(zip(paths, ask(bundle, tmp_path, *(["GET", p, auth, env] for p in paths))))
    assert answers["/"][0] == 200 and answers["/"][2] == (app / "index.html").read_bytes() == answers["/index.html"][2]
    assert answers["/"][1]["content-type"].startswith("text/html")
    assert answers["/app.css"][1]["content-type"].startswith("text/css")
    assert json.loads(answers["/data/orders.json"][2]) == [{"id": "żółw"}]
    for path in ("/data/", "/nope", "/__proto__", "/constructor", "/data/README.md", "/.secret", "/../screens.yml"):
        assert answers[path][0] == 404, path
    assert answers["/%zz"][0] == 400
    assert all("noindex" in h["x-robots-tag"] for _, h, _ in answers.values())
    head, post = ask(bundle, tmp_path, ["HEAD", "/", auth, env], ["POST", "/", auth, env])
    assert head[0] == 200 and head[2] == b"" and post[0] == 405


def test_bundle_holds_no_file_of_the_prototype_as_a_static_file(bundle):
    out, files, _ = bundle
    assert sorted(p.name for p in out.iterdir()) == ["_worker.js", "index.html"]
    static = (out / "index.html").read_text(encoding="utf-8")
    assert "not available" in static and "noindex" in static and "PROTOTYP" not in static
    assert "index.html" in files and not any(f.endswith(".md") or ".secret" in f for f in files)


def test_bundle_refuses_a_big_app_and_a_used_folder(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    (app / "index.html").write_text("x", encoding="utf-8")
    used = tmp_path / "used"
    used.mkdir()
    (used / "report.xlsx").write_bytes(b"x")
    with pytest.raises(ValueError, match="not empty"):
        pp.build_bundle(app, used, TEMPLATES)
    monkeypatch.setattr(pp, "MAX_WORKER", 10)
    with pytest.raises(ValueError, match="too big"):
        pp.build_bundle(app, tmp_path / "out", TEMPLATES)


# ----- setup and publish ----------------------------------------------------------------------------------------

def test_setup_creates_an_empty_project_and_gives_the_password_command(project):
    w = FakeWrangler()
    rows = pp.setup(project, "proto/orders", "orders", TEMPLATES, NOW, w)
    assert [r.status for r in rows] == [CheckStatus.PASSED, CheckStatus.UNVERIFIED]
    assert f"npx {pp.WRANGLER} pages secret put PROTOTYPE_PASSWORD --project-name orders" in rows[1].message
    assert not w.named("deploy") and not w.named("secret")
    assert pp.load_record(project)[0]["state"] == "created"
    with pytest.raises(ValueError, match="already in"):
        ready(project)


def test_wrangler_always_runs_from_a_folder_with_only_the_worker(project):
    # an agent-started wrangler deploys its working folder as a public site when it holds no _worker.js
    w = FakeWrangler()
    ready(project, w)
    pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, w, fetch=locked, wait=0)
    assert w.named("create") and w.named("deploy")
    assert all(f == ["_worker.js", "index.html"] for f in w.folders), w.folders


def test_wrangler_is_pinned_and_downloaded_only_with_consent(monkeypatch):
    monkeypatch.setenv("ZAVISHA", "key")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    calls = []

    def run(cmd, cwd, env, timeout):
        calls.append((cmd, env))
        return subprocess.CompletedProcess(cmd, 1, "", "")

    with pytest.raises(pp.PublishError, match="agreed to the download"):
        pp.Wrangler(run=run, which=lambda n: n).ready(Path("."))
    cmd, env = calls[0]
    assert cmd[1:3] == ["--yes=false", pp.WRANGLER] and pp.WRANGLER.split("@")[1][0].isdigit()
    assert "ZAVISHA" not in env and env["CLOUDFLARE_ACCOUNT_ID"] == "acc" and env["WRANGLER_SEND_METRICS"] == "false"
    other = lambda cmd, cwd, env, timeout: subprocess.CompletedProcess(cmd, 0, "11.19.1", "")  # noqa: E731 - npm's own
    with pytest.raises(pp.PublishError, match="agreed to the download"):
        pp.Wrangler(run=other, which=lambda n: n).ready(Path("."))
    with pytest.raises(pp.PublishError, match="Node.js"):
        pp.Wrangler(which=lambda n: None)
    with pytest.raises(pp.PublishError, match="login"):
        FakeWrangler(fail=("whoami",)).ready(Path("."))


def test_publish_records_and_checks_the_address(project):
    ready(project)
    seen = []

    def fetch(url):
        seen.append(url)
        return LOCKED

    w = FakeWrangler()
    rows = pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, w, fetch=fetch, wait=0)
    assert all(r.status is CheckStatus.PASSED for r in rows), rows
    entry = pp.load_record(project)[0]
    assert entry["state"] == "live" and entry["url"] == "https://orders-x1.pages.dev"
    assert entry["deployments"] == [{"url": "https://ab12cd.orders-x1.pages.dev", "date": "2026-12-23",
                                     "branch": "proto/orders", "commit": git(project, "rev-parse", "proto/orders"),
                                     "files": entry["deployments"][0]["files"]}]
    assert "data/orders.json" in entry["deployments"][0]["files"]
    assert "https://orders-x1.pages.dev/data/orders.json" in seen and "https://ab12cd.orders-x1.pages.dev/" in seen
    cmd = w.named("deploy")[0]
    assert cmd[cmd.index("--branch") + 1] == "production" and cmd[cmd.index("--commit-message") + 1] == "prototype"
    assert git(project, "branch", "--show-current") == "change/orders"


def test_publish_needs_setup_and_a_checked_prototype(project):
    w = FakeWrangler()
    with pytest.raises(ValueError, match="not an open project"):
        pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, w, fetch=locked)
    rows = pp.setup(project, "proto/unmarked", "orders", TEMPLATES, NOW, w)
    assert [r.check_id for r in rows] == ["prototype.marker"] and rows[0].status is CheckStatus.FAILED
    ready(project)
    rows = pp.publish(project, "proto/unmarked", "orders", TEMPLATES, NOW, w, fetch=locked)
    assert rows[0].status is CheckStatus.FAILED and not w.calls
    for name in ("Orders", "-x", "a b", "../x", "x" * 60):
        with pytest.raises(ValueError):
            pp.setup(project, "proto/orders", name, TEMPLATES, NOW, w)


def test_a_failed_wrangler_step_is_an_error_without_personal_data(project):
    with pytest.raises(pp.PublishError) as err:
        pp.setup(project, "proto/orders", "orders", TEMPLATES, NOW, FakeWrangler(fail=("create",)))
    assert "boom" in str(err.value) and "klient.pl" not in str(err.value)
    assert pp.load_record(project) == []
    ready(project)
    with pytest.raises(pp.PublishError):
        pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, FakeWrangler(fail=("deploy",)), fetch=locked)
    # wrangler may have uploaded before it failed, so the record and the check do not call it unpublished
    assert pp.load_record(project)[0]["state"] == "deploying"
    assert [r.status for r in pp.verify_recorded(project, "orders", fetch=locked)] == [CheckStatus.UNVERIFIED]
    with pytest.raises(pp.PublishError, match="named no address"):
        pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, FakeWrangler(url=None), fetch=locked)
    pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, FakeWrangler(), fetch=locked, wait=0)
    entry = pp.load_record(project)[0]
    assert entry["state"] == "live" and len(entry["deployments"]) == 1


def test_a_folder_and_a_file_in_it_can_both_be_sources(project):
    git(project, "switch", "-q", "proto/orders")
    screens = project / "prototype" / "screens.yml"
    doc = yaml.safe_load(screens.read_text(encoding="utf-8"))
    (project / "notes").mkdir()
    (project / "notes" / "a.md").write_text("x", encoding="utf-8")
    doc["screens"] = [dict(doc["screens"][0], id=i, source=s) for i, s in (("a", "notes"), ("b", "notes/a.md"))]
    screens.write_text(yaml.safe_dump(doc), encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "x")
    rows = pp.check_shown(project, git(project, "rev-parse", "HEAD"))
    assert next(r for r in rows if r.check_id.endswith("sources")).status is CheckStatus.PASSED


# ----- the check without a password -----------------------------------------------------------------------------

def check(answers, default=LOCKED):
    rows = pp.verify(["https://a.pages.dev"], ["index.html", "data/a b.json"], wait=0,
                     fetch=lambda u: answers.get(u.removeprefix("https://a.pages.dev"), default))
    return rows[0]


def test_verify_states():
    assert check({}).status is CheckStatus.PASSED
    leak = check({"/data/a%20b.json": (200, {})})
    assert leak.status is CheckStatus.FAILED and "data/a b.json (200)" in leak.message and "take it down" in leak.message
    assert check({"/": (200, {})}).status is CheckStatus.FAILED
    assert check({"/index.html": (308, {})}).status is CheckStatus.FAILED
    assert check({"/index.html": (401, {})}).status is CheckStatus.FAILED  # somebody else's 401
    assert "noindex" in check({}, (401, {"www-authenticate": 'Basic realm="Prototype"'})).message
    assert check({"/index.html": (None, {})}).status is CheckStatus.UNVERIFIED
    assert check({"/index.html": (503, {})}).status is CheckStatus.UNVERIFIED
    assert "no password" in check({"/": (503, {})}).message
    assert check({"/": (522, {})}).status is CheckStatus.UNVERIFIED


def test_verify_waits_for_a_new_address():
    answers = iter([(None, {}), (522, {}), LOCKED])
    rows = pp.verify(["https://a.pages.dev"], [], fetch=lambda u: next(answers), wait=60, sleep=lambda s: None)
    assert rows[0].status is CheckStatus.PASSED


def test_verify_covers_every_old_deployment(project):
    ready(project)
    assert pp.verify_recorded(project, "orders")[0].status is CheckStatus.SKIPPED
    for n in ("one", "two"):
        pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, FakeWrangler(url=f"https://{n}.orders.pages.dev"),
                   fetch=locked, wait=0)
    rows = pp.verify_recorded(project, "orders", fetch=lambda u: (200, {}) if "//one." in u else LOCKED)
    assert [(r.location, r.status) for r in rows] == [
        ("https://orders.pages.dev", CheckStatus.PASSED), ("https://two.orders.pages.dev", CheckStatus.PASSED),
        ("https://one.orders.pages.dev", CheckStatus.FAILED)]


# ----- taking down ----------------------------------------------------------------------------------------------

def published(project):
    ready(project)
    pp.publish(project, "proto/orders", "orders", TEMPLATES, NOW, FakeWrangler(), fetch=locked, wait=0)


def test_take_down_deletes_only_a_recorded_project(project):
    published(project)
    w = FakeWrangler()
    with pytest.raises(ValueError, match="not an open project"):
        pp.take_down(project, "company-site", NOW, w)
    assert not w.calls
    rows = pp.take_down(project, "orders", NOW, w, fetch=lambda u: (404, {}), wait=0)
    assert all(r.status is CheckStatus.PASSED for r in rows) and w.named("delete")
    entry = pp.load_record(project)[0]
    assert entry["state"] == "taken-down" and entry["taken_down"] == "2026-12-23" and entry["deployments"]
    with pytest.raises(ValueError):
        pp.take_down(project, "orders", NOW, w)


def test_take_down_says_when_an_address_still_answers(project):
    published(project)
    rows = pp.take_down(project, "orders", NOW, FakeWrangler(), fetch=lambda u: LOCKED if "ab12cd" in u else (404, {}),
                        wait=0)
    assert [r.location for r in rows if r.status is CheckStatus.UNVERIFIED] == ["https://ab12cd.orders-x1.pages.dev"]
    # still open in the record: it can be checked and taken down again, also when the project is already deleted
    assert pp.load_record(project)[0]["state"] == "deleting"
    assert pp.verify_recorded(project, "orders", fetch=locked)
    again = FakeWrangler(fail=("delete",), error="Project not found. [code: 8000007]")
    rows = pp.take_down(project, "orders", NOW, again, fetch=lambda u: (522, {}), wait=0)
    assert rows[-1].status is CheckStatus.PASSED and pp.load_record(project)[0]["state"] == "taken-down"


@pytest.mark.parametrize("answer", [200, 302, 403, 429, 500, 503])
def test_take_down_calls_an_unclear_answer_not_gone(project, answer):
    published(project)
    rows = pp.take_down(project, "orders", NOW, FakeWrangler(), fetch=lambda u: (answer, {}), wait=0)
    assert [r.status for r in rows[1:]] == [CheckStatus.UNVERIFIED] * 2
    assert pp.load_record(project)[0]["state"] == "deleting"


def test_silence_counts_as_gone_only_when_this_computer_is_online(project):
    published(project)
    rows = pp.take_down(project, "orders", NOW, FakeWrangler(), fetch=lambda u: (None, {}), wait=0)
    assert rows[-1].status is CheckStatus.UNVERIFIED
    online = lambda u: (200, {}) if u == pp.CONTROL_URL else (None, {})  # noqa: E731
    rows = pp.take_down(project, "orders", NOW, FakeWrangler(), fetch=online, wait=0)
    assert rows[-1].status is CheckStatus.PASSED and pp.load_record(project)[0]["state"] == "taken-down"


def test_a_failed_deletion_stays_live(project):
    published(project)
    with pytest.raises(pp.PublishError):
        pp.take_down(project, "orders", NOW, FakeWrangler(fail=("delete",)))
    assert pp.load_record(project)[0]["state"] == "live"


def test_command_line_refuses_an_unconfirmed_deletion_and_lists(tmp_path):
    def run(*args):
        return subprocess.run([sys.executable, str(SCRIPTS / "proto.py"), *args, "--root", str(tmp_path)],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    done = run("take-down", "orders")
    assert done.returncode == 2 and "--confirmed" in done.stderr
    assert "no published prototype" in run("published").stdout
    (tmp_path / "prototype").mkdir()
    (tmp_path / "prototype" / "deployments.yml").write_text(yaml.safe_dump({"projects": "x"}), encoding="utf-8")
    assert run("published").returncode == 2
