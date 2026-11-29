"""Auto-sync of the data folder (DESIGN 7f): the sync.sh steps in Python, the one server hook,
conflicts that stop cleanly, quiet failures. Temp repos with a local bare remote; no network."""

import json
import subprocess
import time

import pytest

from coderstanding import datasync
from coderstanding.apps import App, register, rescan
from coderstanding.cli import main
from coderstanding.datasync import DataSync, GitRepo, sync_now, sync_repo
from coderstanding.server import Api
from helpers import write_files
from test_tours import CODE
from test_tours_api import call, serve


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def clone(remote, folder):
    subprocess.run(["git", "clone", "-q", str(remote), str(folder)], check=True, capture_output=True)
    git(folder, "config", "user.name", "Sam")
    git(folder, "config", "user.email", "sam@example.org")
    git(folder, "checkout", "-q", "-B", "main")
    return folder


@pytest.fixture
def remote(tmp_path):
    folder = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(folder)], check=True)
    return folder


@pytest.fixture
def home(tmp_path, remote):
    """A data home (clone with a first pushed commit) and a second person's clone."""
    first = clone(remote, tmp_path / "home")
    write_files(first, {"demo/specs/a.md": "one\n"})
    git(first, "add", "-A")
    git(first, "commit", "-q", "-m", "start")
    git(first, "push", "-q", "origin", "main")
    return first


def remote_subjects(remote):
    return git(remote, "log", "--format=%s", "main").splitlines()


def test_sync_commits_pulls_and_pushes(home, remote):
    write_files(home, {"demo/specs/a.md": "two\n"})
    result = sync_repo(GitRepo(home), lambda words: f"demo: {', '.join(words)} edited (sam)")
    assert result.state == "synced"
    assert remote_subjects(remote)[0] == "demo: specs edited (sam)"
    assert git(home, "status", "--porcelain") == ""


def test_nothing_changed_makes_no_commit(home, remote):
    assert sync_repo(GitRepo(home), "x").state == "synced"
    assert remote_subjects(remote) == ["start"]


def test_files_over_the_limit_stay_local(home, remote, monkeypatch):
    monkeypatch.setenv(datasync.LIMIT_MB_ENV, "0.001")
    write_files(home, {"demo/graph.json": "x" * 5000, "demo/specs/b.md": "small\n"})
    sync_repo(GitRepo(home), "m")
    assert "/demo/graph.json" in (home / ".gitignore").read_text().splitlines()
    assert "demo/graph.json" not in git(remote, "ls-tree", "-r", "--name-only", "main")


def test_commit_words_name_what_changed(home):
    write_files(home, {"demo/specs/a.md": "x", "demo/memos/n.md": "y", "demo/notes.jsonl": "{}\n"})
    assert GitRepo(home).changed_words() == ["memos", "notes", "specs"]
    assert datasync.commit_message("demo", "sam")(["specs"]) == "demo: specs edited (sam)"


def test_conflict_stops_cleanly_and_stays_open_until_fixed(home, remote, tmp_path):
    other = clone(remote, tmp_path / "other")
    write_files(other, {"demo/specs/a.md": "theirs\n"})
    git(other, "commit", "-qam", "theirs")
    git(other, "push", "-q", "origin", "main")
    write_files(home, {"demo/specs/a.md": "mine\n"})
    result = sync_repo(GitRepo(home), "mine")
    assert result.state == "conflict" and result.files == ["demo/specs/a.md"]
    assert "Use git to sort it out" in result.text and "AI" not in result.text
    assert git(home, "status", "--porcelain") == ""  # no rebase left half done
    assert not (home / ".git" / "rebase-merge").exists()
    assert git(home, "log", "-1", "--format=%s") == "mine"  # the local commit stays
    # a later save commits but does not try again
    write_files(home, {"demo/specs/c.md": "more\n"})
    again = sync_repo(GitRepo(home), "more")
    assert again.state == "conflict" and git(home, "log", "-1", "--format=%s") == "more"
    assert remote_subjects(remote)[0] == "theirs"
    # fixed by hand, then `sync` clears it
    subprocess.run(["git", "-C", str(home), "pull", "-q", "--rebase", "origin", "main"], capture_output=True)
    (home / "demo/specs/a.md").write_text("both\n")
    git(home, "add", "-A")
    subprocess.run(["git", "-C", str(home), "-c", "core.editor=true", "rebase", "--continue"],
                   capture_output=True, check=True)
    result, top = sync_now(data_home=home)
    assert result.state == "synced" and top == home
    assert GitRepo(home).conflict_files() == []
    assert remote_subjects(remote)[0] == "more"


def test_cli_sync_prints_the_conflict_steps(home, remote, tmp_path, capsys):
    other = clone(remote, tmp_path / "other")
    write_files(other, {"demo/specs/a.md": "theirs\n"})
    git(other, "commit", "-qam", "theirs")
    git(other, "push", "-q", "origin", "main")
    write_files(home, {"demo/specs/a.md": "mine\n"})
    (tmp_path / "code").mkdir()
    register("demo", tmp_path / "code", home / "demo")
    with pytest.raises(SystemExit):
        main(["sync", "demo"])
    shown = capsys.readouterr().out
    assert "demo/specs/a.md" in shown and str(home) in shown and "git rebase --continue" in shown
    assert "AI" not in shown


def test_offline_remote_is_a_quiet_note(home):
    git(home, "remote", "set-url", "origin", str(home / "no-such-remote.git"))
    write_files(home, {"demo/specs/a.md": "x\n"})
    result = sync_repo(GitRepo(home), "m")
    assert result.state == "note" and result.text.startswith("Not synced:")
    assert result.shown["level"] == "note"
    assert git(home, "log", "-1", "--format=%s") == "m"  # committed locally, retried next time


def test_token_goes_only_into_the_env_of_network_calls(home, tmp_path):
    token_file = tmp_path / "token"
    token_file.write_text("s3cret\n")
    repo = GitRepo(home, str(token_file))
    env = repo.environment(network=True)
    assert env["GIT_CONFIG_KEY_0"] == "http.extraHeader" and "s3cret" in env["GIT_CONFIG_VALUE_0"]
    assert "GIT_CONFIG_COUNT" not in repo.environment(network=False)
    assert "GIT_CONFIG_COUNT" not in GitRepo(home).environment(network=True)
    assert "s3cret" not in (home / ".git" / "config").read_text()


def test_repo_for_needs_a_remote_and_not_the_code_repo(home, tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    own = App("demo", code, home / "demo")
    assert datasync.repo_for(own).top == home
    nowhere = App("demo", code, tmp_path / "plain" / "demo")
    assert datasync.repo_for(nowhere) is None
    local = tmp_path / "local"
    subprocess.run(["git", "init", "-q", str(local)], check=True)
    assert datasync.repo_for(App("demo", code, local / "demo")) is None  # no remote
    subprocess.run(["git", "init", "-q", str(code)], check=True)  # data inside the app's own repo
    assert datasync.repo_for(App("demo", code, code / ".coderstanding")) is None


def settings(tmp_path, monkeypatch, **values):
    monkeypatch.setenv("CODERSTANDING_CONFIG_DIR", str(tmp_path / "cfg"))
    (tmp_path / "cfg").mkdir(exist_ok=True)
    (tmp_path / "cfg" / "settings.json").write_text(json.dumps(values))


def wait_for(check, seconds=10):
    for _ in range(int(seconds * 50)):
        if check():
            return True
        time.sleep(0.02)
    return False


def test_off_by_default_and_saves_merge_into_one_commit(home, remote, tmp_path, monkeypatch):
    app = App("demo", tmp_path / "code", home / "demo")
    sync = DataSync(delay=0.2)
    write_files(home, {"demo/specs/a.md": "x\n"})
    sync.touch(app, "sam")
    assert not sync.pending()  # opt-in: no timer without the setting
    settings(tmp_path, monkeypatch, auto_sync=True)
    sync.touch(app, "sam")
    sync.touch(app, "sam")
    assert sync.pending()
    assert wait_for(lambda: len(remote_subjects(remote)) == 2 and not sync.pending())
    assert remote_subjects(remote) == ["demo: specs edited (sam)", "start"]
    assert sync.statuses() == {}


def test_a_failed_sync_is_shown_then_cleared(home, tmp_path, monkeypatch):
    app = App("demo", tmp_path / "code", home / "demo")
    settings(tmp_path, monkeypatch, auto_sync=True)
    good = git(home, "remote", "get-url", "origin")
    git(home, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    sync = DataSync(delay=0.05)
    write_files(home, {"demo/specs/a.md": "x\n"})
    sync.touch(app, "sam")
    assert wait_for(lambda: sync.statuses() and not sync.pending())
    assert sync.statuses()["demo"]["text"].startswith("Not synced:")
    git(home, "remote", "set-url", "origin", good)
    sync.touch(app, "sam")
    assert wait_for(lambda: not sync.statuses() and not sync.pending())


def test_a_viewer_write_reaches_the_remote_through_the_one_server_hook(home, remote, tmp_path, monkeypatch):
    settings(tmp_path, monkeypatch, auto_sync=True)
    monkeypatch.setattr(datasync, "DELAY_SECONDS", 0.1)
    write_files(tmp_path / "repo", {"m.py": CODE})
    app = App("app", tmp_path / "repo", home / "app")
    srv, base = serve(Api(app, graph=rescan(app)))
    try:
        assert call(base, "/api/specs?app=app", {"title": "Save games"}, "POST")["title"] == "Save games"
        assert wait_for(lambda: remote_subjects(remote)[0] == "app: scan, specs edited (you)"), (git(home, "log", "--format=%s"), call(base, "/api/alive"))
        assert call(base, "/api/alive") == {"alive": True, "sync": {}}
    finally:
        srv.shutdown()
        srv.server_close()
