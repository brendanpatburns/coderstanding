"""The app's one comment store (comments.app_comments, DESIGN 7d): spec, rule, word and branch
kinds beside tours, `want` / `to`, app-unique ids, the `select` filter, the `comments` listing
(CLI, API, .txt), comments in `specs --lines` and lost spec comments in `warnings`."""

import pytest

from coderstanding.apps import load_graph
from coderstanding.comments import open_comments, where_prefix
from coderstanding.server import Api
from coderstanding.spec_branches import SpecBranches
from test_spec_page import app, run_cli  # noqa: F401 (the fixture)
from test_tours_api import call, serve


def store_of(app):
    return open_comments(app, load_graph(app), app.load_notes())


def test_kinds_targets_ids_and_want(app):
    store = store_of(app)
    line = store.add("spec:card#l1", "Take it out.", "sam", want="remove")
    card = store.add("rule:danger", "Too strict?", "sam")
    word = store.add("term:timer", "Say which timer.", "sam", want="change", to="  one  named countdown ")
    SpecBranches(app.data, None).create("Shake", by="sam")
    branch = store.add("branch:shake", "Looks good", "alex")
    assert (line["want"], word["to"], "want" in card) == ("remove", "one named countdown", False)  # note is not stored
    assert len({line["id"], card["id"], word["id"], branch["id"]}) == 4
    assert (app.data / "specs/card.comments.jsonl").is_file() and (app.data / "branches/shake.comments.jsonl").is_file()
    shown = {c["id"]: c for c in store.list_json()}
    assert (shown[line["id"]]["title"], shown[line["id"]]["words"]) == ("Timer card", "WHEN you tap Reset → it goes back")
    assert (shown[line["id"]]["kind"], shown[line["id"]]["item"], shown[line["id"]]["part"]) == ("spec", "card", "l1")
    for bad in ("spec:card#l9", "spec:nope", "term:timer#l1", "branch:shake#e9"):
        with pytest.raises(ValueError, match="no .* to comment on"):
            store.add(bad, "x", "sam")
    with pytest.raises(ValueError, match="want must be"):
        store.add("spec:card", "x", "sam", want="delete")
    with pytest.raises(ValueError, match="goes with want: change"):
        store.add("spec:card", "x", "sam", want="remove", to="WHEN a → b")


def test_select_filters_waits_and_counts(app):
    store = store_of(app)
    mine = store.add("spec:card#l1", "Remove it", "Sam", want="remove")
    store.add(None, "Opened a branch.", "claude", ai=True, parent=mine["id"])  # the AI answered: waits for a person
    other = store.add("spec:timer", "Why?", "alex")
    done = store.add("term:timer", "ok", "alex")
    store.resolve(done["id"], "alex")
    ai_own = store.add("spec:timer", "I think l1 is wordy", "claude", ai=True)
    picked = store.select()
    assert {c["thread"] for c in picked["comments"]} == {mine["id"], other["id"]}  # open, no AI rows
    assert picked["counts"] == {"open": 2, "resolved": 1, "for_ai": 1, "for_person": 1, "by_area": {"specs": 2}}
    waits = {c["id"]: c["waits"] for c in picked["comments"]}
    assert (waits[mine["id"]], waits[other["id"]]) == ("person", "ai")
    assert ai_own["id"] in {c["id"] for c in store.select(ai=True)["comments"]}
    assert {c["thread"] for c in store.select(by=["sam"])["comments"]} == {mine["id"]}  # any case
    assert {c["thread"] for c in store.select(by=["claude"])["comments"]} == {mine["id"]}  # replies count
    assert [c["id"] for c in store.select("term:", state="resolved")["comments"]] == [done["id"]]
    assert {c["thread"] for c in store.select(where_prefix(["spec", "card", "l1"]))["comments"]} == {mine["id"]}
    assert where_prefix(["glossary"]) == where_prefix(["words"]) == "term:"
    assert where_prefix(["@app", "spec", "card", "l2"]) == "spec:card#l2"
    assert where_prefix(["tour", "walk", "step", "3"]) == "tour:walk#3"
    with pytest.raises(ValueError, match="not an area"):
        where_prefix(["nothing"])


def test_cli_listing_specs_lines_and_warnings(app, capsys):
    repo = str(app.root)
    out = run_cli(capsys, "comment", repo, "spec:card#l1", "Letting go isn't enough.", "--want", "change",
                  "--to", "WHEN you tap Reset → the arm goes back", "--by", "sam")
    change = out.split("[")[1].split("]")[0]
    note = run_cli(capsys, "comment", repo, "term:timer", "Say which one.", "--by", "alex").split("[")[1].split("]")[0]
    text = run_cli(capsys, "comments", repo, "specs").splitlines()
    assert text[0] == "repo comments · specs: 1 open (1 for the AI)"
    assert text[1] == "For the AI" and text[2].startswith(f"[{change}] change  spec card l1  sam, ")
    assert text[3:6] == ["  line: WHEN you tap Reset → it goes back", "  to:   WHEN you tap Reset → the arm goes back",
                         "  why:  Letting go isn't enough."]
    assert "--change card --line-id l1" in text[7]
    every = run_cli(capsys, "comments", repo)
    assert every.splitlines()[1] == "  glossary 1 · specs 1"
    assert f"[{note}] note  term timer  alex" in run_cli(capsys, "comments", repo, "--by", "ALEX")
    lines = run_cli(capsys, "specs", repo, "--lines")
    assert "comments 2 open (2 for the AI): `comments repo`" in lines.splitlines()[0]
    assert f'comment {change} sam: change to "WHEN you tap Reset → the arm goes back"' in lines
    assert f'comment {note} alex: note: "Say which one."' in lines
    run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--delete-line", "--by", "sam")
    assert f"comment {change} sam (l1 gone)" in run_cli(capsys, "specs", repo, "--lines")
    assert "lost spec comments: spec:card#l1 1" in run_cli(capsys, "warnings", repo)
    run_cli(capsys, "comment", repo, "--resolve", change, "--by", "sam")
    assert "lost spec comments" not in run_cli(capsys, "warnings", repo)  # resolved: nothing to do


@pytest.fixture
def desk(app):
    srv, base = serve(Api(app, graph=load_graph(app)))
    yield base
    srv.shutdown()
    srv.server_close()


def test_api_filters_want_and_text(desk):
    base = desk
    made = call(base, "/api/comments?app=app", {"target": "spec:card#l2", "text": "Gone?", "want": "remove"}, "POST")
    assert made["comment"]["want"] == "remove" and made["comment"]["waits"] == "ai"
    call(base, "/api/comments?app=app", {"target": "rule:danger", "text": "Fine"}, "POST")
    listed = call(base, "/api/comments?app=app&where=specs")
    assert [c["target"] for c in listed["comments"]] == ["spec:card#l2"] and listed["counts"]["for_ai"] == 1
    assert len(call(base, "/api/comments?app=app")["comments"]) == 2
    assert call(base, "/api/comments?app=app&by=nobody")["counts"]["open"] == 0
    assert call(base, "/api/comments?app=app&state=bad")["status"] == 400
    assert call(base, "/api/comments?app=app", {"target": "spec:card", "text": "x", "to": "y"}, "POST")["status"] == 400
    from urllib.request import urlopen
    text = urlopen(base + "/api/comments.txt?app=app&where=rules").read().decode()
    assert text.startswith("app comments · rules: 1 open (1 for the AI)")
    page = urlopen(base + "/api/specpage.txt?app=app").read().decode()
    assert 'comment ' in page and 'remove: "Gone?"' in page
