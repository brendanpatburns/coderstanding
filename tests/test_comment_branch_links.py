"""Comments linked to spec branches (DESIGN 7d / 7h, docs/mockups/spec-comments.notes.md, branch C):
`branch --new --from-comment` (opens or joins the branch, replies with the link), the thread's
resolved state read from its branch, an AI's merge only on a person's merge request, the
change-card edit (a card's title and why) and an AI reworking a branch a person commented on."""

import json

import pytest

from coderstanding.apps import load_graph
from coderstanding.comments import open_comments
from coderstanding.server import Api
from coderstanding.spec_branches import SpecBranches
from coderstanding.spec_page import SpecPage
from test_spec_page import app, cards, run_cli  # noqa: F401 (the fixture)
from test_tours_api import call, serve


def store_of(app):
    return open_comments(app, load_graph(app), app.load_notes())


def branches_of(app):
    return SpecBranches(app.data, SpecPage(app, load_graph(app), app.load_notes()))


def comment_id(out):
    return out.split("[")[1].split("]")[0]


def thread_of(app, root_id):
    return [c for c in store_of(app).list_json() if c["thread"] == root_id]


def test_from_comment_opens_or_joins_and_replies(app, capsys):
    repo = str(app.root)
    asked = comment_id(run_cli(capsys, "comment", repo, "spec:card#l1", "Not needed.", "--want", "remove", "--by", "sam"))
    listed = run_cli(capsys, "comments", repo)
    assert f"branch repo --new \"<title>\" --from-comment {asked}" in listed
    out = run_cli(capsys, "branch", repo, "--new", "Remove reset", "--from-comment", asked)
    assert out.startswith(f"new branch remove-reset (AI draft) for comment {asked}; replied [")
    root, reply = thread_of(app, asked)
    assert (reply["by"], reply["ai"], reply["branch"]["id"], reply["branch"]["state"]) == ("claude", True, "remove-reset", "draft")
    assert "Opened branch “Remove reset”" in reply["text"] and root["waits"] == "person"
    assert branches_of(app).get("remove-reset").from_comments == [asked]
    run_cli(capsys, "branch", repo, "remove-reset", "--remove", "card", "--line-id", "l1")
    other = comment_id(run_cli(capsys, "comment", repo, "spec:card#l1", "Agree, drop it.", "--want", "remove", "--by", "alex"))
    joined = run_cli(capsys, "branch", repo, "--new", "Another", "--from-comment", other, "--by", "alex")
    assert joined.startswith("joined branch remove-reset")  # never a second branch on one line
    assert branches_of(app).get("remove-reset").from_comments == [asked, other]
    assert thread_of(app, other)[1]["by"] == "alex" and not thread_of(app, other)[1]["ai"]
    assert "(AI replied: branch remove-reset, waits for a person)" in run_cli(capsys, "specs", repo, "--lines")
    on_branch = comment_id(run_cli(capsys, "comment", repo, "branch:remove-reset", "Hm.", "--by", "sam"))
    with pytest.raises(SystemExit, match="on a branch, work in that branch"):
        run_cli(capsys, "branch", repo, "--new", "X", "--from-comment", on_branch)


def test_resolved_is_read_from_the_branch(app, capsys):
    repo = str(app.root)
    first = comment_id(run_cli(capsys, "comment", repo, "spec:card#l1", "Drop it.", "--want", "remove", "--by", "sam"))
    second = comment_id(run_cli(capsys, "comment", repo, "spec:timer#l1", "Reword it.", "--want", "change",
                                "--to", "WHEN you tap Start → it starts", "--by", "sam"))
    run_cli(capsys, "branch", repo, "--new", "Drop reset", "--from-comment", first)
    run_cli(capsys, "branch", repo, "drop-reset", "--remove", "card", "--line-id", "l1")
    run_cli(capsys, "branch", repo, "--new", "Start words", "--from-comment", second)
    run_cli(capsys, "branch", repo, "drop-reset", "--merge", "--anyway", "--by", "sam")
    run_cli(capsys, "branch", repo, "start-words", "--close", "--by", "sam")
    merged = thread_of(app, first)[0]
    assert merged["resolved"]["branch"] == "drop-reset" and merged["resolved"]["by"] == "sam"
    closed = thread_of(app, second)[0]
    assert closed["resolved"] is None and "“Start words” was closed without merging" in closed["branch_note"]
    stored = [json.loads(l) for p in (app.data / "specs").glob("*.comments.jsonl") for l in p.read_text().splitlines()]
    assert not any("resolved" in c for c in stored)  # derived, never written
    assert store_of(app).select(kinds=("spec",))["counts"]["resolved"] == 1
    run_cli(capsys, "comment", repo, "--reopen", first, "--by", "sam")
    assert thread_of(app, first)[0]["resolved"] is None  # by hand after the merge wins


def test_an_ai_merges_only_when_a_person_asked(app, capsys):
    repo = str(app.root)
    asked = comment_id(run_cli(capsys, "comment", repo, "spec:card#l1", "Drop it.", "--want", "remove", "--by", "sam"))
    run_cli(capsys, "branch", repo, "--new", "Drop reset", "--from-comment", asked)
    run_cli(capsys, "branch", repo, "drop-reset", "--remove", "card", "--line-id", "l1")
    run_cli(capsys, "branch", repo, "drop-reset", "--add", "card", "--line", "IF it breaks → say so")
    run_cli(capsys, "branch", repo, "drop-reset", "--code-merged")
    with pytest.raises(SystemExit, match="when a person asked it to"):
        run_cli(capsys, "branch", repo, "drop-reset", "--merge")
    note = comment_id(run_cli(capsys, "comment", repo, "--reply", asked, "merge it", "--by", "sam"))
    ai_ask = comment_id(run_cli(capsys, "comment", repo, "--reply", asked, "merging", "--want", "merge"))
    elsewhere = comment_id(run_cli(capsys, "comment", repo, "spec:timer", "Merge", "--want", "merge", "--by", "sam"))
    for wrong in (note, ai_ask, elsewhere):  # free words, an AI's own ask, a thread that doesn't link it
        with pytest.raises(SystemExit, match="not a person's open merge request"):
            run_cli(capsys, "branch", repo, "drop-reset", "--merge", "--asked", wrong)
    ask = comment_id(run_cli(capsys, "comment", repo, "--reply", asked, "Merge it when the checks pass.",
                             "--want", "merge", "--by", "sam"))
    assert f"branch repo drop-reset --merge --asked {ask}" in run_cli(capsys, "comments", repo)
    with pytest.raises(SystemExit, match="person's choice"):
        run_cli(capsys, "branch", repo, "drop-reset", "--merge", "--asked", ask, "--anyway")
    assert f"merged drop-reset · by AI, as sam asked (comment {ask})" in run_cli(
        capsys, "branch", repo, "drop-reset", "--merge", "--asked", ask)
    branch = branches_of(app).get("drop-reset")
    assert (branch.merged, branch.merged_by, branch.merged_ai, branch.merged_asked) == (branch.merged, "claude", True, "sam")
    assert isinstance(branch.merged, str) and branch.merged
    added = cards(app).get("card").lines[-1]
    assert (added.text, added.by, added.approved) == ("it breaks → say so", "claude", True)  # sam approved it
    root = thread_of(app, asked)[0]
    assert (root["resolved"]["ai"], root["resolved"]["asked"]) == (True, "sam")
    assert "by AI, as sam asked" in run_cli(capsys, "branch", repo, "drop-reset")


def test_api_from_comment_and_merge_check(app):
    srv, base = serve(Api(app, graph=load_graph(app)))
    try:
        made = call(base, "/api/comments?app=app", {"target": "spec:card#l1", "text": "Gone?", "want": "remove"}, "POST")
        root = made["comment"]["id"]
        opened = call(base, "/api/branches?app=app", {"title": "Gone", "from_comment": root}, "POST")
        assert opened["id"] == "gone" and opened["from_comments"] == [root]
        listed = call(base, f"/api/comments?app=app&target=spec:card")["comments"]
        assert listed[1]["branch"]["id"] == "gone" and not listed[1]["ai"]  # the viewer is a person
        call(base, "/api/branches/gone/edits?app=app", {"kind": "remove", "card": "card", "line": "l1"}, "POST")
        call(base, "/api/branches/gone/code-merged?app=app", {}, "POST")
        assert call(base, "/api/branches/gone/merge?app=app", {"ai": True}, "POST")["status"] == 400
        assert call(base, "/api/branches/gone/merge?app=app", {"ai": True, "asked": root}, "POST")["status"] == 400
        ask = call(base, "/api/comments?app=app", {"parent": root, "text": "Merge it", "want": "merge"}, "POST")["comment"]["id"]
        done = call(base, "/api/branches/gone/merge?app=app", {"ai": True, "asked": ask}, "POST")
        assert (done["state"], done["merged_by"], done["merged_ai"], done["merged_asked_in"]) == ("merged", "claude", True, ask)
    finally:
        srv.shutdown()
        srv.server_close()


def test_change_card_edit(app, capsys):
    repo = str(app.root)
    out = run_cli(capsys, "spec", repo, "card", "--set", "title=Reset card", "--text", "One timer you can reset.")
    assert "added e1 change-card card to new Draft branch reword-spec-timer-card (AI draft)" in out
    assert cards(app).get("card").title == "Timer card"  # main changes only on a merge
    shown = run_cli(capsys, "branch", repo, "reword-spec-timer-card")
    assert "- Timer card: One timer." in shown and "+ Reset card: One timer you can reset." in shown
    assert "changed e1" in run_cli(capsys, "branch", repo, "reword-spec-timer-card", "--edit-id", "e1", "--to", "Reset timer")
    branches = branches_of(app)
    view = branches.branch_view(branches.page.json(), "reword-spec-timer-card")
    node = next(n for n in view["tree"][0]["children"] if n["id"] == "card")
    assert node["reword"]["title"] == "Reset timer" and node["reword"]["ai"] and node["edits"] == 1
    assert branches.branch_for("specs", "card", words=True).id == "reword-spec-timer-card"
    assert branches.branch_for("specs", "card", "l1") is None  # a title edit does not touch the lines
    cards(app).write("card", {"text": "Changed on main."}, by="sam")
    assert "main changed it since" in branches_of(app).clashes()["reword-spec-timer-card"][0]["why"]
    run_cli(capsys, "branch", repo, "reword-spec-timer-card", "--rebase", "--by", "sam")
    run_cli(capsys, "branch", repo, "reword-spec-timer-card", "--merge", "--anyway", "--by", "sam")
    card = cards(app).get("card")
    assert (card.title, card.text) == ("Reset timer", "One timer you can reset.")
    comment_id(run_cli(capsys, "comment", repo, "spec:timer", "Clearer?", "--want", "change", "--to", "Countdown",
                               "--by", "sam"))
    assert '--change-card timer --to "Countdown"' in run_cli(capsys, "comments", repo)
    run_cli(capsys, "branch", repo, "--new", "Countdown", "--by", "sam")
    assert "e1 change-card timer" in run_cli(capsys, "branch", repo, "countdown", "--change-card", "timer", "--to", "Countdown",
                                              "--by", "sam")


def test_ai_reworks_a_branch_a_person_commented_on(app, capsys):
    repo = str(app.root)
    run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--line-text",
            "WHEN you tap the Reset button at any time while the timer is running or paused → it goes back to the start")
    run_cli(capsys, "spec", repo, "card", "--line", "IF the timer has been reset and you tap Start again later → it counts down from the start",
            "--branch", "reword-timer-card-l1")
    said = comment_id(run_cli(capsys, "comment", repo, "branch:reword-timer-card-l1",
                              "Worded poorly: 50 words per line when 5 would do, even if it takes twice as many lines.",
                              "--by", "sam"))
    listed = run_cli(capsys, "comments", repo)
    assert listed.index("For the AI") < listed.index(f"[{said}] note  branch reword-timer-card-l1")
    assert '--edit-id E --to "…"' in listed and "--drop-edit E" in listed
    run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--suggest", "WHEN you tap Reset → time goes back",
            "WHILE it is paused → Reset still works", "--branch", "reword-timer-card-l1")
    run_cli(capsys, "branch", repo, "reword-timer-card-l1", "--drop-edit", "e2")
    run_cli(capsys, "branch", repo, "reword-timer-card-l1", "--add", "card", "--line", "WHEN you tap Start → it counts down")
    run_cli(capsys, "branch", repo, "reword-timer-card-l1", "--edit-id", "e4", "--to", "WHEN you tap Start → it starts")
    run_cli(capsys, "comment", repo, "--reply", said, "Split l1 into two short lines and shortened the new one.")
    edits = branches_of(app).get("reword-timer-card-l1").edits
    assert [(e.id, e.kind, e.after) for e in edits] == [
        ("e1", "change", "WHEN you tap Reset → time goes back"),
        ("e3", "add", "WHILE it is paused → Reset still works"),
        ("e4", "add", "WHEN you tap Start → it starts")]
    thread = run_cli(capsys, "comments", repo, "branch", "reword-timer-card-l1")
    assert thread.splitlines()[1] == "Waits for a person"
    assert "claude (ai), just now: Split l1 into two short lines" in thread
