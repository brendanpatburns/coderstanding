"""Spec branches (spec_branches.py, DESIGN 7h "Spec branches"): the branch file round-trip, edits,
the branch view, clashes, merge through the line operations, AI vs person, batches, the API and
the CLI."""

import subprocess

import pytest

from coderstanding.apps import load_graph
from coderstanding.filewalk import git_in_history
from coderstanding.items import ItemStore
from coderstanding.server import Api
from coderstanding.spec_branches import (Branch, Edit, NeedsConfirm, SpecBranches, branch_clashes, branch_from_item,
                                         branch_to_item)
from coderstanding.spec_page import SpecPage
from test_spec_page import app, cards, run_cli  # noqa: F401 (the fixture)
from test_tours_api import call, serve

VR = "WHEN you press Start VR in the sidebar's VR tab → the headset shows the scene in Material Preview"
LAST = "WHEN you press Start VR in the sidebar's VR tab → the headset shows the scene in the last selected preview mode"


def store(app, tick=None):
    page = SpecPage(app, load_graph(app), app.load_notes())
    times = iter(f"2026-11-26 10:{n:02d}" for n in range(60))
    return SpecBranches(app.data, page, clock=tick or (lambda: next(times)))


def test_file_round_trip(tmp_path):
    branch = Branch("vr", "Remember the preview mode", why="use the last one", by="sam", state="ready",
                    created="2026-11-26 10:12", batch="batch-1", code={"worktree": "batch-1"},
                    edits=[Edit("e1", "change", "specs", "my-vr-app", "l2", before=VR, after=LAST,
                                fp={"A#f": "ab: 1"}, by="sam"),
                           Edit("e2", "add", "specs", "desk", after="ALWAYS the View page has the picker",
                                links=["A", "B>C"], after_line="l1", by="claude", ai=True, why="seen"),
                           Edit("e3", "new-card", "glossary", "preview-mode", title="preview mode",
                                text="how the scene is drawn: Solid, Material Preview or Rendered")])
    items = ItemStore(tmp_path, "branches")
    items.write(branch_to_item(branch))
    text = (tmp_path / "branches" / "vr.md").read_text()
    assert "edits:\n  - id: e1\n    kind: change\n" in text and "after_line: l1" in text
    assert branch_from_item(items.read("vr")) == branch


def test_edits_view_and_ai_rules(app):
    branches = store(app)
    with pytest.raises(ValueError, match="needs a title"):
        branches.create("  ")
    branch = branches.create("Reset says so", why="clearer", by="claude", ai=True)
    assert (branch.id, branch.state, branch.ai) == ("reset-says-so", "draft", True)
    change = branches.add_edit(branch.id, "change", by="claude", ai=True, card="card", line="l1",
                               after="WHEN you tap Reset → the time goes back to the start")
    assert change.before == "WHEN you tap Reset → it goes back" and change.ai
    branches.add_edit(branch.id, "add", by="claude", ai=True, card="card", after="IF it breaks → say so", after_line="l1")
    branches.add_edit(branch.id, "remove", by="claude", ai=True, card="card", line="l2")
    with pytest.raises(ValueError, match="the same as main"):
        branches.add_edit(branch.id, "change", card="timer", line="l1", after="WHEN you tap Start → it counts down")
    with pytest.raises(KeyError):
        branches.add_edit(branch.id, "change", card="card", line="l9", after="WHEN x → y")
    # main is untouched until merge
    assert [l.text for l in cards(app).get("card").lines] == ["you tap Reset → it goes back", "it is paused → it keeps its time"]
    view = branches.branch_view(branches.page.json(), branch.id)
    rows = view["tree"][0]["children"][0]["lines"]
    assert [(r["diff"], r["id"]) for r in rows] == [("before", "l1"), ("after", "e1"), ("added", "e2"), ("removed", "l2")]
    assert rows[1]["text"] == "you tap Reset → the time goes back to the start" and rows[1]["ai"]
    assert view["tree"][0]["children"][0]["edits"] == 3 and view["branch"]["counts"]["changed"] == 1
    # an AI drops only its own drafts and adds only to Draft branches
    person = branches.add_edit(branch.id, "add", by="sam", card="timer", after="WHEN you tap Stop → it stops")
    with pytest.raises(ValueError, match="an AI cannot"):
        store(app).drop_edit(branch.id, person.id, ai=True)
    assert store(app).drop_edit(branch.id, "e2", ai=True) == ["e2"]
    branches = store(app)
    branches.set_state(branch.id, "ready")
    with pytest.raises(ValueError, match="only to a Draft branch"):
        branches.add_edit(branch.id, "add", by="claude", ai=True, card="timer", after="WHEN x → y")


def test_clashes_with_main_and_other_branches(app):
    branches = store(app)
    one = branches.create("One")
    two = branches.create("Two")
    branches.add_edit(one.id, "change", card="card", line="l1", after="WHEN you tap Reset → time goes back")
    branches.add_edit(two.id, "remove", card="card", line="l1")
    clashes = branches.clashes()
    assert clashes["one"][0]["with"] == "two" and clashes["two"][0]["with"] == "one"
    assert not [c for c in branches.checks(one) if c["key"] == "clash"][0]["ok"]
    with pytest.raises(ValueError, match="cannot merge one"):
        branches.merge(one.id, "sam")
    branches.set_state(two.id, "closed")
    assert branches.clashes() == {}
    # main changed since the edit's base: a clash until rebased
    cards(app).edit_line("card", "l1", by="sam", text="you tap Reset → it starts again")
    branches = store(app)
    assert branches.clashes()["one"][0]["with"] == "main"
    branches.rebase(one.id)
    assert branches.clashes() == {}
    # a remove-card meets every line edit in that card
    pure = [Branch("a", "A", edits=[Edit("e1", "remove-card", card="card")]),
            Branch("b", "B", edits=[Edit("e1", "build", card="card", line="l2", before="x")])]
    found = branch_clashes(pure, lambda folder, card, line: "x" if line else "Card")
    assert found["a"][0]["with"] == "b" and found["b"][0]["with"] == "a"


def test_merge_applies_through_line_operations(app):
    branches = store(app)
    branch = branches.create("Reset words")
    branches.add_edit(branch.id, "change", card="card", line="l1", after="WHEN you tap Reset → it goes back to the start")
    branches.add_edit(branch.id, "add", by="claude", ai=True, card="card", after="IF it breaks → say so",
                      after_line="l1", links=["Player#heal"])
    branches.add_edit(branch.id, "add", card="card", after="WHEN you tap Pause → it stops", after_line="l1")
    branches.add_edit(branch.id, "remove", card="card", line="l2")
    branches.add_edit(branch.id, "new-card", folder="glossary", title="reset", text="back to the start")
    branches.add_edit(branch.id, "new-card", folder="specs", title="Sounds", parent="timer")
    branches.add_edit(branch.id, "add", card="sounds", after="WHEN time is up → it rings")
    branches.merge(branch.id, "sam", True)
    card = cards(app).get("card")
    assert [(l.id, l.text, l.approved) for l in card.lines] == [
        ("l1", "you tap Reset → it goes back to the start", True),
        ("l3", "it breaks → say so", True), ("l4", "you tap Pause → it stops", True)]
    assert card.lines[1].by == "claude"  # the AI wrote it, sam approved it
    assert card.lines[1].fp  # approving stamped its code
    assert cards(app, "term").get("reset").text == "back to the start"
    sounds = cards(app).get("sounds")
    assert (sounds.parent, [l.text for l in sounds.lines]) == ("timer", ["time is up → it rings"])
    merged = store(app).get(branch.id)
    assert merged.state == "merged" and merged.merged and merged.edits[1].made == "l3"
    with pytest.raises(ValueError, match="merged"):
        store(app).add_edit(branch.id, "remove", card="card", line="l1")


def test_ai_change_merges_as_an_approved_suggestion(app):
    branches = store(app)
    branch = branches.create("AI idea", by="claude", ai=True)
    branches.add_edit(branch.id, "change", by="claude", ai=True, card="card", line="l1",
                      after="WHEN you tap Reset → time goes back")
    branches.merge(branch.id, "sam", True)
    line = cards(app).get("card").lines[0]
    assert (line.text, line.by, line.approved, line.suggest) == ("you tap Reset → time goes back", "claude", True, [])


def test_build_edits_checks_and_batches(app):
    branches = store(app)
    branch = branches.create("Build the timer")
    with pytest.raises(ValueError, match="not approved yet"):
        branches.add_edit(branch.id, "build", card="card", line="l2")  # an AI draft on main
    cards(app).approve_line("card", "l2", by="sam")
    branches = store(app)
    made = branches.build_edits(branch.id, "specs", "timer")  # the spec and its sub-specs
    assert [(e.card, e.line, e.kind) for e in made] == [("card", "l2")  + ("build",)]
    view = branches.branch_view(branches.page.json(), branch.id)
    assert view["tree"][0]["children"][0]["lines"][1]["diff"] == "build"
    checks = {c["key"]: c for c in branches.checks(branches.get(branch.id))}
    assert not checks["links"]["ok"] and not checks["tests"]["ok"] and checks["clash"]["ok"]
    with pytest.raises(ValueError, match="only Ready"):
        branches.make_batch("Batch 1", [branch.id], "one")
    branches.set_state(branch.id, "ready")
    batch = branches.make_batch("Batch 1", [branch.id], "one")
    again = store(app)
    assert (batch.id, again.get(branch.id).state, again.get(branch.id).code) == ("batch-1", "building", {"worktree": "batch-1"})
    assert again.shown_state(again.get(branch.id)) == "building"  # not built: no code linked
    with pytest.raises(ValueError, match="in batch"):
        again.make_batch("Batch 2", [branch.id])
    # the code gets built and tested: link it on main, and the branch shows Built
    cards(app).edit_line("card", "l2", by="sam", links=["Player#hit"])
    again = store(app)
    assert again.shown_state(again.get(branch.id)) == "built"
    again.merge(branch.id, "sam", True)
    assert cards(app).get("card").lines[1].fp


def test_api_routes(app):
    srv, base = serve(Api(app))
    try:
        made = call(base, "/api/branches?app=app", {"title": "Reset words", "why": "clearer"}, "POST")
        assert (made["id"], made["state"], made["by"] != "claude") == ("reset-words", "draft", True)
        answer = call(base, "/api/branches/reset-words/edits?app=app",
                      {"kind": "change", "card": "card", "line": "l1", "after": "WHEN you tap Reset → it starts again"}, "POST")
        assert answer["edit_list"][0]["before"] == "WHEN you tap Reset → it goes back"
        call(base, "/api/branches/reset-words/edits?app=app", {"kind": "build", "card": "timer", "whole": True}, "POST")
        page = call(base, "/api/specpage?app=app")
        assert page["tree"][0]["children"][0]["lines"][0]["pending"][0]["branch"] == "reset-words"
        view = call(base, "/api/specpage?app=app&branch=reset-words")
        assert [r["diff"] for r in view["tree"][0]["children"][0]["lines"]] == ["before", "after", ""]
        assert call(base, "/api/specpage?app=app&branch=nope")["status"] == 404
        listed = call(base, "/api/branches?app=app")
        assert listed["branches"][0]["counts"]["changed"] == 1
        edit = call(base, "/api/branches/reset-words/edits/e1?app=app", {"after": "WHEN you tap Reset → it restarts"}, "PUT")
        assert edit["edit_list"][0]["after"] == "WHEN you tap Reset → it restarts"
        assert call(base, "/api/branches/reset-words/ready?app=app", {}, "POST")["state"] == "ready"
        batch = call(base, "/api/batches?app=app", {"title": "Batch 1", "branches": ["reset-words"], "code": "none"}, "POST")
        assert batch["batches"][0]["branches"] == ["reset-words"]
        brief = call(base, "/api/batches/batch-1.txt?app=app", raw=True).decode()
        assert "Reset words" in brief and "change card l1" in brief
        answer = call(base, "/api/branches/reset-words/merge?app=app", {"confirm": 1}, "POST")
        assert answer.get("state") == "merged", answer
        assert cards(app).get("card").lines[0].text == "you tap Reset → it restarts"
        assert call(base, "/api/branches/reset-words/close?app=app", {}, "POST")["status"] == 400
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli(app, capsys):
    repo = str(app.root)
    assert "new branch reset-words (AI draft)" in run_cli(capsys, "branch", repo, "--new", "Reset words", "--why", "clearer")
    assert "e1 change card l1" in run_cli(capsys, "branch", repo, "reset-words", "--change", "card", "--line-id", "l1",
                                          "--to", "WHEN you tap Reset → it starts again")
    assert "e2 add card" in run_cli(capsys, "branch", repo, "reset-words", "--add", "card", "--line", "IF it breaks → say so", "--after", "l1")
    assert "e3 remove card l2" in run_cli(capsys, "branch", repo, "reset-words", "--remove", "card", "--line-id", "l2")
    assert "e4 new-card" in run_cli(capsys, "branch", repo, "reset-words", "--new-word", "reset", "--text", "back to the start")
    for person_only in (("--ready",), ("--merge",), ("--close",)):
        with pytest.raises(SystemExit, match="only a person"):
            run_cli(capsys, "branch", repo, "reset-words", *person_only)
    shown = run_cli(capsys, "branch", repo, "reset-words")
    assert "reset-words: Reset words [draft]" in shown and "~ e1 change card l1" in shown
    assert "- WHEN you tap Reset → it goes back" in shown and "+ WHEN you tap Reset → it starts again" in shown
    assert "reset-words" in run_cli(capsys, "branch", repo)
    assert "approved e1" in run_cli(capsys, "branch", repo, "reset-words", "--approve-edit", "e1", "--by", "sam")
    assert "dropped e3" in run_cli(capsys, "branch", repo, "reset-words", "--drop-edit", "e3")
    assert "ready" in run_cli(capsys, "branch", repo, "reset-words", "--ready", "--by", "sam")
    assert "batch batch-1" in run_cli(capsys, "branch", repo, "--batch", "Batch 1", "--branches", "reset-words")
    assert "Batch 1" in run_cli(capsys, "branch", repo, "--brief", "batch-1")
    assert "merged reset-words" in run_cli(capsys, "branch", repo, "reset-words", "--merge", "--anyway", "--by", "sam")
    assert cards(app, "term").get("reset").text == "back to the start"
    run_cli(capsys, "branch", repo, "--new", "Build it", "--by", "sam")
    cards(app).approve_line("card", "l2", by="sam")
    assert "build card l2" in run_cli(capsys, "branch", repo, "build-it", "--build", "card:l2")


# --- the merge asks when the branch is not complete ---

def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


@pytest.fixture
def code_repo(tmp_path):
    """A git repo: main, a code branch merged into it, one not merged, one with no commits yet."""
    root = tmp_path / "code"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    for name in ("a", "b", "c", "d"):
        (root / f"{name}.txt").write_text(name)
        git(root, "add", "."), git(root, "commit", "-q", "-m", name)
        if name == "a":
            git(root, "branch", "fresh")
            git(root, "checkout", "-q", "-b", "done")
        if name == "b":
            git(root, "checkout", "-q", "main"), git(root, "merge", "-q", "--no-ff", "-m", "merge", "done")
            git(root, "checkout", "-q", "-b", "later")
        if name == "c":
            git(root, "checkout", "-q", "main")
    return root


def test_git_in_history_is_read_only(code_repo):
    head = (code_repo / ".git" / "HEAD").read_text()
    assert git_in_history(code_repo, "done") and not git_in_history(code_repo, "later")
    assert not git_in_history(code_repo, "main") and not git_in_history(code_repo, "no-such-branch")
    assert (code_repo / ".git" / "HEAD").read_text() == head


def test_merge_asks_when_open_and_skips_when_code_is_merged(app, code_repo, monkeypatch):
    branches = store(app)
    monkeypatch.setattr(branches.page.app, "root", code_repo)
    branch = branches.create("Ask first")
    branches.add_edit(branch.id, "add", by="sam", card="card", after="WHEN you tap Stop → it stops")
    with pytest.raises(NeedsConfirm) as raised:
        branches.merge(branch.id, "sam")
    warnings = raised.value.warnings
    assert "No code branch is linked, and none is marked as merged into main" in warnings
    assert "Not marked Ready" in warnings and "1 new or changed line has no code links yet" in warnings
    assert branches.get(branch.id).open  # nothing was written
    # a linked code branch that is not in main yet
    branches.update(branch.id, code={"branch": "later"})
    assert "The code branch later isn't merged into main yet" in branches.warnings(branches.get(branch.id))
    # marked by the AI (who and when), or found in main's history: no question at all
    branches.update(branch.id, code={"branch": "later"})
    branches.branches[branch.id].code = {"branch": "done"}  # an older branch, no recorded start
    detected = branches.branch_json(branch.id)
    assert detected["code_merged"] == "detected" and detected["warnings"] == []
    branches.update(branch.id, code={"branch": "later"})
    marked = branches.set_code_merged(branch.id, "claude")
    assert (marked.code_merged_by, marked.code_merged != "") == ("claude", True)
    assert store(app).get(branch.id).code_merged_by == "claude"  # kept in the file
    assert branches.branch_json(branch.id)["code_merged"] == "marked"
    assert branches.warnings(branches.get(branch.id)) == []
    assert branches.merge(branch.id, "sam").state == "merged"  # no confirm needed


def test_fast_forwarded_code_counts_and_an_untouched_branch_does_not(app, code_repo, monkeypatch):
    branches = store(app)
    monkeypatch.setattr(branches.page.app, "root", code_repo)
    git(code_repo, "checkout", "-q", "-b", "ff")
    (code_repo / "f.txt").write_text("f")
    git(code_repo, "add", "."), git(code_repo, "commit", "-q", "-m", "f")
    git(code_repo, "checkout", "-q", "-b", "untouched", "main")
    git(code_repo, "checkout", "-q", "main")
    ff, new = branches.create("Fast forward"), branches.create("Untouched")
    branches.update(ff.id, code={"branch": "ff"})
    branches.update(new.id, code={"branch": "untouched"})
    assert branches.get(ff.id).code["start"] and branches.get(new.id).code["start"]
    assert branches.code_merged_how(branches.get(ff.id)) == ""  # the work is not in main yet
    git(code_repo, "merge", "-q", "--ff-only", "ff")  # main's tip is now the code branch's tip
    assert branches.code_merged_how(branches.get(ff.id)) == "detected"
    assert branches.code_merged_how(branches.get(new.id)) == ""  # still at its start, not merged


def test_merge_with_nothing_open_needs_no_confirm(app, code_repo, monkeypatch):
    branches = store(app)
    monkeypatch.setattr(branches.page.app, "root", code_repo)
    branch = branches.create("Nothing to build")
    branches.add_edit(branch.id, "remove", by="sam", card="card", line="l2")
    branches.set_state(branch.id, "ready")
    branches.branches[branch.id].code = {"branch": "done"}  # no recorded start: the old rule
    assert branches.warnings(branches.get(branch.id)) == []
    assert branches.merge(branch.id, "sam").state == "merged"


def test_api_merge_answers_409_until_confirmed(app):
    srv, base = serve(Api(app))
    try:
        call(base, "/api/branches?app=app", {"title": "Ask first"}, "POST")
        call(base, "/api/branches/ask-first/edits?app=app", {"kind": "remove", "card": "card", "line": "l2"}, "POST")
        asked = call(base, "/api/branches/ask-first/merge?app=app", {}, "POST")
        assert asked["status"] == 409 and asked["needs_confirm"] and "Not marked Ready" in asked["warnings"]
        assert call(base, "/api/branches/ask-first?app=app")["state"] == "draft"
        marked = call(base, "/api/branches/ask-first/code-merged?app=app", {}, "POST")
        assert marked["code_merged"] == "marked" and marked["code_merged_by"]
        assert call(base, "/api/branches/ask-first/merge?app=app", {"confirm": 1}, "POST")["state"] == "merged"
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_merge_refuses_without_anyway_and_code_merged_is_for_an_ai(app, capsys):
    repo = str(app.root)
    run_cli(capsys, "branch", repo, "--new", "Ask first")
    run_cli(capsys, "branch", repo, "ask-first", "--remove", "card", "--line-id", "l2")
    with pytest.raises(SystemExit, match="Not marked Ready"):
        run_cli(capsys, "branch", repo, "ask-first", "--merge", "--by", "sam")
    assert "marked as merged into main by claude" in run_cli(capsys, "branch", repo, "ask-first", "--code-merged")
    assert "(marked by claude)" in run_cli(capsys, "branch", repo, "ask-first")
    assert "merged ask-first" in run_cli(capsys, "branch", repo, "ask-first", "--merge", "--anyway", "--by", "sam")


# --- every AI spec change goes through a branch (DESIGN 7h, user 2026-11-28) ---

def test_ai_edits_pick_their_branch(app):
    branches = store(app)
    first, made, how = branches.ai_edit("change", "claude", folder="specs", card="card", line="l1",
                                        after="WHEN you tap Reset → it is zero", more=["IF it runs → it stops"], why="clearer")
    assert (how, [e.kind for e in made], made[1].after_line, made[1].links) == ("new", ["change", "add"], "l1", ["Player#heal"])
    assert first.ai and first.title == "Split Timer card l1" and all(e.ai for e in made)
    named, _, how = branches.ai_edit("add", "claude", name="Pause words", card="timer", after="WHILE paused → it waits")
    assert (how, named.id) == ("new", "pause-words")
    assert branches.ai_edit("add", "claude", name="pause-words", card="card", after="WHEN x → y")[2] == "named"
    assert branches.ai_edit("remove", "claude", name="pause-words", card="card", line="l1", why="dup")[0].id == first.id  # it joins
    assert branches.ai_edit("remove-card", "claude", card="card", why="dead")[0].id == first.id  # a card: anything in it
    new_spec, made, _ = branches.ai_edit("new-card", "claude", title="Save games", parent="timer", links=["Player"])
    assert (made[0].card, made[0].links) == ("save-games", ["Player"])
    under, _, how = branches.ai_edit("new-card", "claude", title="Slots", parent="save-games")
    assert (under.id, how) == (new_spec.id, "joined")  # the branch that creates its parent
    assert branches.clashes() == {}
    with pytest.raises(ValueError, match="on main an AI deletes nothing"):
        branches.ai_drop("", "specs", "timer", "l1")
    with pytest.raises(ValueError, match="name one with --branch"):
        branches.ai_drop("", "specs", "card", "e2")  # e2 in two branches
    assert branches.ai_drop("pause-words", "specs", "card", "e2") == (named, ["e2"])
    assert branches.ai_drop("", "specs", "slots")[1] == ["e2"]
    assert branches.approve_edits(first.id, "sam") == ["e1", "e2", "e3"] and not any(e.ai for e in branches.get(first.id).edits)
    with pytest.raises(ValueError, match="cannot drop"):
        branches.ai_drop(first.id, "specs", "card", "l1")  # a person's now
    assert [l.id for l in cards(app).get("card").lines] == ["l1", "l2"]  # main never changed


def test_branch_view_queue_and_drafts_count(app):
    branches = store(app)
    branch, _, _ = branches.ai_edit("add", "claude", card="card", after="IF it breaks → say so")
    page = branches.page.json()
    assert not [q for q in page["queue"] if q["group"] == "quick"]  # main: nothing to approve in bulk
    assert branches.pending_on_main(page)["ai_edits"] == 1
    view = branches.branch_view(branches.page.json(), branch.id)
    assert [(q["group"], q["edit"]) for q in view["queue"] if q["group"] == "quick"] == [("quick", "e1")]
    assert view["ai_edits"] == 1
    srv, base = serve(Api(app))
    try:
        answer = call(base, f"/api/branches/{branch.id}/approve?app=app", {}, "POST")
        assert answer["ai_edits"] == 0 and answer["edit_list"][0]["ai"] is False
    finally:
        srv.shutdown()
        srv.server_close()


OLD_DRAFTS = {
    "specs/timer.md": "---\nid: timer\ntitle: Timer\nby: sam\n---\nTime things.\n\n"
                      "- WHEN you tap Start → it counts down <!-- {id: l1, by: sam, suggest: [\"WHEN you tap Go → it counts down\"], why: Go is the button} -->\n"
                      "- WHEN it hits zero → it rings <!-- {id: l2, by: claude, ai: true, ask: \"How loud?\"} -->\n"
                      "- WHILE it rings → the screen flashes <!-- {id: l3, by: sam, remove: true, why: no screen} -->\n"
                      "- IF it is paused → it keeps its time <!-- {id: l4, by: sam, ask: \"Even after a restart?\"} -->\n",
    "specs/idea.md": "---\nid: idea\ntitle: Idea\nparent: timer\nby: claude\nai: true\n---\nMaybe.\n\n"
                     "- WHEN you shake it → it resets <!-- {id: l1, by: claude, ai: true} -->\n",
    "specs/old.md": "---\nid: old\ntitle: Old\nby: sam\nremove: merged into timer\n---\n",
    "glossary/beep.md": "---\nid: beep\ntitle: beep\nby: claude\nai: true\n---\nThe sound.\n",
}


@pytest.fixture
def old_app(tmp_path):
    from coderstanding.apps import App, rescan
    from helpers import write_files
    from test_tours import CODE
    write_files(tmp_path / "repo", {"m.py": CODE, **{f".coderstanding/{k}": v for k, v in OLD_DRAFTS.items()}})
    app = App("app", tmp_path / "repo", tmp_path / "repo" / ".coderstanding")
    rescan(app)
    return app


def test_move_ai_drafts_once(old_app, capsys):
    out = run_cli(capsys, "specs", str(old_app.root), "--move-ai-drafts")
    assert "moved 7 AI drafts off main into branch ai-drafts-moved (AI drafts (moved)); backup " in out
    for row in ("- e1 remove-card old", "~ e2 change timer l1", "+ e3 add timer (after l1)", "why: Question: How loud?",
                "- e4 remove timer l3", "+ e5 new-card idea", "+ e6 add idea", "+ e7 new-card glossary/beep"):
        assert row in out, row
    backups = list(old_app.data.glob("specs-backup-*"))
    assert len(backups) == 1 and (backups[0] / "specs" / "idea.md").is_file() and (backups[0] / "glossary" / "beep.md").is_file()
    main_timer = cards(old_app).get("timer")
    assert [(l.id, l.suggest, l.remove, l.ask) for l in main_timer.lines] == [
        ("l1", [], False, ""), ("l3", [], False, ""), ("l4", [], False, "Even after a restart?")]  # questions stay
    assert "idea" not in cards(old_app).cards and "beep" not in cards(old_app, "term").cards
    assert not cards(old_app).get("old").remove
    again = run_cli(capsys, "specs", str(old_app.root), "--move-ai-drafts")
    assert "nothing moved" in again and len(list(old_app.data.glob("specs-backup-*"))) == 1  # idempotent
    branches = store(old_app)
    assert branches.clashes() == {}
    branches.merge("ai-drafts-moved", "sam", confirm=True)
    merged = cards(old_app)
    assert [l.text for l in merged.get("timer").lines] == ["you tap Go → it counts down", "it hits zero → it rings",
                                                           "it is paused → it keeps its time"]
    assert [l.text for l in merged.get("idea").lines] == ["you shake it → it resets"] and merged.get("idea").parent == "timer"
    assert "beep" in cards(old_app, "term").cards and "old" not in merged.cards
