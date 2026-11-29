"""Branch diff (`coderstanding diff`, GET /api/diff): a branch's structure against main's."""

import json
import subprocess
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from coderstanding.apps import find_app
from coderstanding.cli import main
from coderstanding.server import HOST, Api, make_server
from helpers import write_files

MAIN = {
    "net.py": "class Net:\n    def join(self, room):\n        return room\n\n"
              "    def leave(self):\n        return None\n",
    "old.py": "class Old:\n    pass\n",
    "util.py": "class Util:\n    pass\n",
    "lobby.py": "from net import Net\nfrom util import Util\n\n\nclass Lobby:\n    def start(self):\n"
                '        Net().join("a")\n        Util()\n',
    "tests/test_net.py": "from net import Net\n\n\ndef test_join():\n    Net().join(1)\n\n\n"
                         "def test_leave():\n    Net().leave()\n",
}
BRANCH = {
    "net.py": "class Net:\n    def join(self, room):\n        return room.strip()\n\n"
              "    def ping(self):\n        return 1\n",
    "chat.py": "class Chat:\n    def send(self):\n        return 1\n",
    "lobby.py": "from net import Net\nfrom chat import Chat\n\n\nclass Lobby:\n    def start(self):\n"
                '        Net().join("a")\n        Chat().send()\n',
    "tests/test_net.py": "from net import Net\n\n\ndef test_join():\n    Net().join(1)\n",
    "tests/test_chat.py": "from chat import Chat\n\n\ndef test_send():\n    Chat().send()\n\n\n"
                          "def test_send_twice():\n    Chat().send()\n",
}
SPEC = ("---\nid: lobby\ntitle: Lobby\nby: sam\n---\nThe lobby.\n\n"
        "- WHEN you join → you are in the room <!-- {id: l1, by: sam, links: [Net#join]} -->\n"
        "- WHEN you leave → you are out <!-- {id: l2, by: sam, links: [Old]} -->\n"
        "- WHEN you start → it begins <!-- {id: l3, by: sam, links: [Lobby]} -->\n")


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd,
                   check=True, capture_output=True)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("CODERSTANDING_REGISTRY", str(tmp_path / "apps.json"))
    monkeypatch.setenv("CODERSTANDING_DATA_HOME", str(tmp_path / "data"))
    repo, tree, data = tmp_path / "repo", tmp_path / "wt", tmp_path / "data" / "t"
    write_files(repo, MAIN)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "start")
    git(repo, "worktree", "add", "-q", "-b", "feat", str(tree))
    (tree / "old.py").unlink()
    (tree / "util.py").unlink()
    write_files(tree, BRANCH)
    write_files(data / "specs", {"lobby.md": SPEC})
    main(["add", "t", str(repo), "--data", str(data)])
    main(["rescan", "t"])
    monkeypatch.chdir(tmp_path)
    return repo, tree, data


def run(capsys, *argv):
    capsys.readouterr()
    main(list(argv))
    return capsys.readouterr().out


def test_summary_and_lists(setup, capsys):
    _, tree, _ = setup
    out = run(capsys, "diff", "t", "--repo", str(tree)).splitlines()
    assert out[0] == "t diff feat vs main: +1 class · −2 classes · ~3 changed · +2 links · −2 links · 3 spec lines touched · +2 tests · −1 test"
    text = "\n".join(out)
    assert "classes added (1)\n  Chat  chat.py" in text
    assert "classes removed (2)\n  Old  old.py\n  Util  util.py" in text
    assert "Net  net.py" in text and "+ping" in text and "-leave" in text
    assert "Lobby > Chat" in text and "Lobby > Util" in text
    assert "Lobby l1: WHEN you join → you are in the room  [Net#join changed]" in text
    assert "Lobby l2: WHEN you leave → you are out  [Old removed]" in text
    assert "tests/test_chat.py" in text and "test_leave" in text


def test_branch_name_finds_the_worktree_and_all_lists_members(setup, capsys):
    out = run(capsys, "diff", "t", "--branch", "feat", "--all")
    assert out.startswith("t diff feat vs main:") and "more (--all)" not in out


def test_current_worktree_is_the_default(setup, capsys, monkeypatch):
    _, tree, _ = setup
    monkeypatch.chdir(tree)
    assert run(capsys, "diff", "t").startswith("t diff feat vs main:")


def test_unchecked_branch_and_base_checkout_are_plain_errors(setup, capsys):
    repo, _, _ = setup
    with pytest.raises(SystemExit) as error:
        main(["diff", "t", "--branch", "ghost"])
    assert "branch ghost has no checkout" in str(error.value) and "feat" in str(error.value)
    with pytest.raises(SystemExit) as error:
        main(["diff", "t", "--repo", str(repo)])
    assert "nothing to compare" in str(error.value)
    assert not (repo / ".git" / "refs" / "heads" / "ghost").exists()


def test_same_structure_says_so(setup, capsys):
    repo, tree, _ = setup
    git(repo, "worktree", "add", "-q", "-b", "same", str(repo.parent / "same"))
    assert run(capsys, "diff", "t", "--branch", "same").splitlines()[0] == "t diff same vs main: no structure changes"


@pytest.fixture
def served(setup):
    _, _, data = setup
    srv = make_server(Api(find_app("t")), port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://{HOST}:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def test_api_returns_the_same_data(setup, served):
    with urlopen(f"{served}/api/diff?app=t&branch=feat") as response:
        data = json.loads(response.read())
    assert data["summary"]["classes_added"] == 1 and data["summary"]["spec_lines_touched"] == 3
    assert data["branch"]["name"] == "feat" and [e["id"] for e in data["classes"]["added"]] == ["chat.Chat"]
    assert {t["state"] for row in data["spec_lines"] for t in row["links"]} == {"changed", "removed"}
    with pytest.raises(HTTPError) as error:
        urlopen(f"{served}/api/diff?app=t")
    assert error.value.code == 400


def test_branch_behind_main_shows_only_its_own_changes(setup, capsys):
    repo, tree, data = setup
    write_files(repo, {"extra.py": "class Extra:\n    pass\n"})
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "main moves on")
    main(["rescan", "t"])
    since = run(capsys, "diff", "t", "--branch", "feat")
    assert "Extra" not in since and since.startswith("t diff feat vs main: +1 class")
    assert any((data / "basemaps").glob("*/graph.json"))
    assert run(capsys, "diff", "t", "--branch", "feat") == since  # the commit's map is reused
    now = run(capsys, "diff", "t", "--branch", "feat", "--against-now")
    assert now.startswith("t diff feat vs main (now):") and "classes removed (3)" in now and "Extra" in now
