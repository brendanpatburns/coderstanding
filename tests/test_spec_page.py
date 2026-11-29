"""Behaviour lines on cards and the specs page (cards.py, spec_page.py, DESIGN 7h): who may do
what, suggestions and splits, questions, reality (built / tested), stale and recheck, roll-ups,
the review queue, approving many, limits, the API routes and the CLI."""

import pytest

from coderstanding.apps import App, rescan
from coderstanding.cards import open_cards
from coderstanding.cli import main
from coderstanding.server import Api
from coderstanding.spec_page import SpecPage, branch_items
from coderstanding.textout import format_spec_page
from helpers import write_files
from test_tours import CODE
from test_tours_api import call, serve

TEST = "from m import Player\n\n\ndef test_hit():\n    Player().hit()\n"
SPECS = {
    "timer.md": "---\nid: timer\ntitle: Timer\nby: sam\n---\nTime things.\n\n"
                "- WHEN you tap Start → it counts down <!-- {id: l1, by: sam, links: [Player#hit]} -->\n",
    "card.md": "---\nid: card\ntitle: Timer card\nparent: timer\nby: sam\n---\nOne timer.\n\n"
               "- WHEN you tap Reset → it goes back <!-- {id: l1, by: sam, links: [Player#heal]} -->\n"
               "- WHILE it is paused → it keeps its time <!-- {id: l2, by: claude, ai: true} -->\n",
}
RULES = {"danger.md": "---\nid: danger\ntitle: Danger asks first\nby: sam\n---\n\n- ALWAYS deleting asks first\n"}
TERMS = {"timer.md": "---\nid: timer\ntitle: timer\nby: claude\nai: true\n---\nOne named countdown.\n"}


@pytest.fixture
def app(tmp_path):
    files = {"m.py": CODE, "test_m.py": TEST}
    for folder, items in (("specs", SPECS), ("rules", RULES), ("glossary", TERMS)):
        files.update({f".coderstanding/{folder}/{k}": v for k, v in items.items()})
    write_files(tmp_path / "repo", files)
    app = App("app", tmp_path / "repo", tmp_path / "repo" / ".coderstanding")
    rescan(app)
    return app


def cards(app, kind="spec"):
    from coderstanding.apps import load_graph
    return open_cards(app, load_graph(app), app.load_notes(), kind)


def test_people_approve_ai_only_drafts_and_suggests(app):
    specs = cards(app)
    line = specs.add_line("card", "IF", "it hits zero → it rings", by="claude", ai=True, why="seen in code")
    assert (line.id, line.ai, line.why) == ("l3", True, "seen in code")
    specs.note_line("card", "l1", suggest=["WHEN you tap Reset → the time goes back"], why="clearer")
    specs.approve_line("card", "l1", by="sam")
    again = cards(app).line(cards(app).get("card"), "l1")
    assert (again.text, again.by, again.suggest, again.approved) == ("you tap Reset → the time goes back", "claude", [], True)
    assert cards(app).reject_line("card", "l3") is None  # an AI draft: gone
    with pytest.raises(ValueError, match="delete it instead"):
        cards(app).reject_line("card", "l1")
    with pytest.raises(ValueError, match="cannot hold behaviour lines"):  # no approved lines through the text
        cards(app).write("card", {"text": "One timer.\n- WHEN x → y"}, by="claude", ai=True)
    cards(app).write("card", {"text": "One timer, shown small."}, by="sam")
    assert [l.id for l in cards(app).get("card").lines] == ["l1", "l2"]  # text edits keep the lines


def test_split_questions_and_answers(app):
    specs = cards(app)
    specs.note_line("card", "l2", suggest=["WHILE it is paused → it keeps its time", "IF the app closes → it still keeps it"])
    specs.note_line("card", "l2", ask="Even after a restart?")
    with pytest.raises(ValueError, match="open question"):
        specs.approve_line("card", "l2")
    specs.answer_line("card", "l2", "yes")
    done = specs.approve_line("card", "l2", by="sam")
    assert [l.id for l in done] == ["l2", "l3"]
    lines = cards(app).get("card").lines
    assert [(l.id, l.kw, l.approved) for l in lines] == [("l1", "WHEN", True), ("l2", "WHILE", True), ("l3", "IF", True)]
    assert lines[1].answer == "yes"


def test_reality_stale_and_recheck(app):
    specs = cards(app)
    timer, card = specs.get("timer"), specs.get("card")
    assert specs.reality(timer.lines[0]) == ("tested", ["test_m.py"])
    assert specs.reality(card.lines[0])[0] == "tested"  # its class is covered
    assert specs.reality(card.lines[1]) == ("none", [])
    specs.line_still_true("timer", "l1")
    assert cards(app).get("timer").lines[0].fp  # remembered
    (app.root / "m.py").write_text(CODE.replace("self.hp -= 1", "self.hp -= 2"))
    rescan(app)
    specs = cards(app)
    assert specs.stale_links(specs.get("timer").lines[0]) == ["Player#hit"]
    specs.line_still_true("timer", "l1")
    assert cards(app).stale_links(cards(app).get("timer").lines[0]) == []
    specs = cards(app)
    specs.edit_line("timer", "l1", by="sam", text="you tap Go → it counts down")
    assert cards(app).get("timer").lines[0].recheck  # built, then reworded


def test_page_rollups_queue_and_branch(app):
    specs = cards(app)
    specs.add_line("card", "IF", "the timer is paused and closed or locked unless done → it resumes",
                   by="claude", ai=True)
    page = SpecPage(app, specs.graph, specs.notes).json()
    timer = page["tree"][0]
    assert timer["id"] == "timer" and [c["id"] for c in timer["children"]] == ["card"]
    card = timer["children"][0]
    assert [l["reality"] for l in card["lines"]] == ["tested", "none", "none"]
    assert card["lines"][2]["issues"][0]["label"] == "Over complex"
    assert timer["rollup"] == {"crit": 1, "need": 2, "warn": 0, "lines": 4, "tested": 2, "built": 2}
    assert timer["severity"] == "crit"
    assert [(q["group"], q["card"], q["line"]) for q in page["queue"]] == \
        [("crit", "card", "l3"), ("think", "card", "l2"), ("think", "timer", None)]  # quick = a branch's AI edits
    assert "--move-ai-drafts" in page["queue"][1]["reason"]  # an old AI draft on main
    assert page["rules"][0]["lines"][0]["by"] == "you" and page["glossary"][0]["ai"]
    assert page["totals"]["need"] == 3
    answer = SpecPage(app, specs.graph, specs.notes).approve(branch_items(card), "sam")
    assert len(answer["approved"]) == 2 and answer["skipped"] == []


def test_api_routes(app):
    srv, base = serve(Api(app))
    try:
        page = call(base, "/api/specpage?app=app")
        assert page["totals"]["lines"] == 4 and page["limits"]["line_words"] == 20
        page = call(base, "/api/specs/card/lines?app=app", {"line": "IF it breaks → say so"}, "POST")
        added = page["tree"][0]["children"][0]["lines"][-1]
        assert (added["id"], added["kw"], added["approved"]) == ("l3", "IF", True)
        page = call(base, "/api/specs/card/lines/l3?app=app", {"text": "it breaks → say what to do"}, "PUT")
        assert page["tree"][0]["children"][0]["lines"][-1]["text"] == "it breaks → say what to do"
        call(base, "/api/specs/card/lines/l2/approve?app=app", {}, "POST")
        assert call(base, "/api/specs/card/lines/l2/reject?app=app", {}, "POST")["status"] == 400
        assert call(base, "/api/specs/card/lines/l9/approve?app=app", {}, "POST")["status"] == 400
        call(base, "/api/specs/card/lines/l3?app=app", method="DELETE", content_type=None)
        answer = call(base, "/api/specpage/approve?app=app", {"items": [{"folder": "glossary", "card": "timer"}]}, "POST")
        assert answer["approved"] == [{"card": "timer", "line": None}] and not answer["page"]["glossary"][0]["ai"]
        rule = answer["page"]["rules"][0]["id"]
        answer = call(base, "/api/specpage/approve?app=app", {"branch": rule, "folder": "rules"}, "POST")
        assert answer["skipped"] == [] and not any(l["needs_you"] for l in answer["page"]["rules"][0]["lines"])
        assert call(base, "/api/specpage/approve?app=app", {"branch": rule}, "POST")["status"] in (400, 404)
        page = call(base, "/api/specpage/limits?app=app", {"limits": {"line_words": 3}}, "PUT")
        assert page["limits"]["line_words"] == 3 and app.saved_settings()["spec_limits"]["line_words"] == 3
        assert call(base, "/api/specpage/limits?app=app", {"limits": {"size": 1}}, "PUT")["status"] == 400
        text = call(base, "/api/specpage.txt?app=app", raw=True).decode()
        assert "spec timer: Timer" in text and "l1 ✓ WHEN you tap Start → it counts down [tested" in text
        assert call(base, "/api/rules?app=app")["kind"] == "rule"
    finally:
        srv.shutdown()
        srv.server_close()


def run_cli(capsys, *args):
    main(list(args))
    return capsys.readouterr().out


def test_cli_lines(app, capsys):
    repo = str(app.root)
    out = run_cli(capsys, "spec", repo, "card", "--line", "IF it breaks → say so")
    assert "added e1 add card to new Draft branch add-a-line-to-timer-card (AI draft)" in out
    assert [l.id for l in cards(app).get("card").lines] == ["l1", "l2"]  # main changes only on a merge
    assert "noted on card l1" in run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--ask", "Say what?")
    with pytest.raises(SystemExit):
        main(["spec", repo, "card", "--line-id", "l1", "--approve-line"])  # an AI may not approve
    assert "answered" in run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--answer", "how to fix it", "--by", "sam")
    assert "added card l3 by sam" in run_cli(capsys, "spec", repo, "card", "--line", "IF it breaks → say so", "--by", "sam")
    shown = run_cli(capsys, "spec", repo, "card")
    assert "l3 ✓ IF it breaks → say so" in shown and "ask: Say what? / answer: how to fix it" in shown
    page = run_cli(capsys, "specs", repo, "--lines")
    assert "rule danger: Danger asks first" in page and "timer: One named countdown. [AI draft]" in page
    assert "added e1 new-card" in run_cli(capsys, "term", repo, "--add", "time left", "--text", "What remains.")
    assert "saved" in run_cli(capsys, "term", repo, "--add", "time right", "--text", "Now.", "--by", "sam")
    assert "rule danger: Danger asks first" in run_cli(capsys, "spec-rule", repo, "danger")


# --- every AI spec change goes through a branch; main changes only on a merge (DESIGN 7h) ---

def branch_files(app):
    return sorted(p.stem for p in (app.data / "branches").glob("*.md"))


def test_cli_ai_changes_go_into_branches(app, capsys):
    repo = str(app.root)
    before = (app.data / "specs" / "card.md").read_text()
    out = run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--suggest", "WHEN you tap Reset → the time goes back",
                  "IF it is running → it stops first", "--why", "clearer", "--branch", "Reset words")
    assert "added e1 change card l1 to new Draft branch reset-words" in out and "added e2 add card" in out
    out = run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--suggest-remove", "--why", "gone", "--branch", "Other")
    assert "added e1 remove card l1 to branch reset-words (it already edits this)" in out  # no clash
    assert "added e1 change card l2 to new Draft branch reword-timer-card-l2" in \
        run_cli(capsys, "spec", repo, "card", "--line-id", "l2", "--line-text", "WHILE paused → it keeps its time")
    assert "linked card l1 to Player#hit" in run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--line-links", "Player#hit")
    assert "dropped e1 from branch reset-words" in run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--delete-line")
    with pytest.raises(SystemExit, match="on main an AI deletes nothing"):
        main(["spec", repo, "card", "--line-id", "l1", "--delete-line"])
    assert "dropped e2" in run_cli(capsys, "spec", repo, "card", "--line-id", "e2", "--delete-line", "--branch", "reset-words")
    with pytest.raises(SystemExit, match="no line l9"):
        main(["spec", repo, "card", "--line-id", "l9", "--line-text", "WHEN x → y"])
    assert branch_files(app) == ["reset-words", "reword-timer-card-l2"]  # a failed change leaves no branch
    # cards: a new one, a removal request, taking back its own new card; main deletes and rewords nothing
    out = run_cli(capsys, "spec", repo, "--add", "Save games", "--parent", "timer", "--links", "Player")
    assert "added e1 new-card save-games to new Draft branch new-spec-save-games" in out
    with pytest.raises(SystemExit, match="title, --text, --parent and --links only"):
        main(["spec", repo, "--add", "Load games", "--stage", "todo"])
    assert "to branch reword-timer-card-l2 (it already edits this)" in \
        run_cli(capsys, "spec", repo, "card", "--suggest-remove", "--why", "dead")
    assert "dropped e1 from branch new-spec-save-games" in run_cli(capsys, "spec", repo, "save-games", "--delete")
    assert "change-card card to branch reword-timer-card-l2 (it already edits this)" in \
        run_cli(capsys, "spec", repo, "card", "--set", "text=Other words")  # a title and why: a branch edit too
    for args, error in ((("card", "--delete"), "on main an AI deletes nothing"),
                        (("card", "--suggest-remove"), "needs a reason")):
        with pytest.raises(SystemExit, match=error):
            main(["spec", repo, *args])
    assert "saved card by claude" in run_cli(capsys, "spec", repo, "card", "--set", "priority=high")  # not words
    main_card = cards(app).get("card")  # main: same words, the new code link, the priority
    assert [l.text for l in main_card.lines] == ["you tap Reset → it goes back", "it is paused → it keeps its time"]
    assert main_card.lines[0].links == ["Player#hit"] and main_card.priority == "high" and not main_card.remove
    assert before.count("\n- ") == (app.data / "specs" / "card.md").read_text().count("\n- ")


def test_cli_ai_cannot_add_to_a_ready_branch_that_edits_it(app, capsys):
    repo = str(app.root)
    run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--line-text", "WHEN you tap Reset → it is zero", "--branch", "Zero")
    run_cli(capsys, "branch", repo, "zero", "--ready", "--by", "sam")
    with pytest.raises(SystemExit, match="move it back to Draft"):
        main(["spec", repo, "card", "--line-id", "l1", "--suggest-remove", "--why", "x"])
    assert branch_files(app) == ["zero"]


def test_line_removal_request_approved_or_rejected(app):
    specs = cards(app)
    with pytest.raises(ValueError, match="needs a reason"):
        specs.note_line("card", "l1", remove=True)
    specs.note_line("card", "l1", remove=True, why="the code does not do this")
    again = cards(app).line(cards(app).get("card"), "l1")  # round trip through the file
    assert (again.remove, again.why, again.needs_you, again.approved) == (True, "the code does not do this", True, True)
    assert "remove: true" in (app.data / "specs" / "card.md").read_text()
    page = SpecPage(app, specs.graph, specs.notes).json()
    line = page["tree"][0]["children"][0]["lines"][0]
    assert line["remove"] and line["why"] == "the code does not do this"
    item = [q for q in page["queue"] if q["line"] == "l1"][0]
    assert item["group"] != "quick" and "remove this line: the code does not do this" in item["reason"]
    assert "l1 ✓ WHEN you tap Reset → it goes back" in format_spec_page("app", page)
    assert "remove? the code does not do this" in format_spec_page("app", page)
    answer = SpecPage(app, specs.graph, specs.notes).approve(branch_items(page["tree"][0]["children"][0]), "sam")
    assert [a["line"] for a in answer["approved"]] == ["l2"]  # bulk approval never deletes
    cards(app).reject_line("card", "l1")  # keeps the line, drops the request
    kept = cards(app).line(cards(app).get("card"), "l1")
    assert (kept.remove, kept.why, kept.approved) == (False, "", True)
    cards(app).note_line("card", "l1", remove=True, why="still wrong")
    assert cards(app).approve_line("card", "l1", "sam") == []
    assert [l.id for l in cards(app).get("card").lines] == ["l2"]


def test_card_removal_request_approved_or_rejected(app):
    specs = cards(app)
    with pytest.raises(ValueError, match="needs a reason"):
        specs.suggest_removal("card", " ")
    specs.suggest_removal("card", "merged into timer")
    assert cards(app).get("card").remove == "merged into timer"  # round trip
    assert "remove: merged into timer" in (app.data / "specs" / "card.md").read_text()
    with pytest.raises(ValueError, match="removal request"):
        specs.accept("card")
    page = SpecPage(app, specs.graph, specs.notes).json()
    assert page["tree"][0]["children"][0]["remove"] == "merged into timer"
    assert page["totals"]["need"] == 3
    assert any(q["card"] == "card" and q["line"] is None and "remove this spec: merged" in q["reason"]
               for q in page["queue"])
    assert "[remove? merged into timer]" in format_spec_page("app", page)
    assert SpecPage(app, specs.graph, specs.notes).approve(
        [{"folder": "specs", "card": "card"}], "sam")["skipped"][0]["why"] == "removal request"
    assert cards(app).keep("card").remove == ""
    assert "remove:" not in (app.data / "specs" / "card.md").read_text()
    cards(app).suggest_removal("card", "gone")
    cards(app).approve_removal("card")
    assert "card" not in cards(app).cards
    cards(app, "term").suggest_removal("timer", "duplicate")
    page = SpecPage(app, specs.graph, specs.notes).json()
    assert page["glossary"][0]["remove"] == "duplicate" and "[remove? duplicate]" in format_spec_page("app", page)


def test_removal_over_the_api(app):
    specs = cards(app)
    specs.note_line("card", "l1", remove=True, why="wrong")
    specs.suggest_removal("timer", "too vague")
    srv, base = serve(Api(app))
    try:
        page = call(base, "/api/specpage?app=app")
        assert page["tree"][0]["remove"] == "too vague" and page["tree"][0]["children"][0]["lines"][0]["remove"]
        assert call(base, "/api/specs/timer?app=app")["remove"] == "too vague"
        assert call(base, "/api/specs/timer/keep?app=app", {}, "POST")["remove"] == ""
        assert call(base, "/api/specs/timer/keep?app=app", {}, "POST")["status"] == 400
        page = call(base, "/api/specs/card/lines/l1/reject?app=app", {}, "POST")
        assert not page["tree"][0]["children"][0]["lines"][0]["remove"]
        cards(app).note_line("card", "l1", remove=True, why="wrong")
        page = call(base, "/api/specs/card/lines/l1/approve?app=app", {}, "POST")
        assert [l["id"] for l in page["tree"][0]["children"][0]["lines"]] == ["l2"]
        cards(app).suggest_removal("card", "gone")
        assert call(base, "/api/specs/card/accept?app=app", {}, "POST") == {"deleted": "card", "moved": []}
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_person_handles_old_requests(app, capsys):
    """Removal requests and drafts an AI left on main before branches (a person decides them)."""
    repo = str(app.root)
    cards(app).note_line("card", "l1", remove=True, why="wrong")
    assert "remove? wrong" in run_cli(capsys, "specs", repo, "--lines")
    with pytest.raises(SystemExit, match="only a person"):
        main(["spec", repo, "card", "--line-id", "l1", "--approve-line"])
    with pytest.raises(SystemExit, match="AI's"):
        main(["spec", repo, "card", "--line-id", "l1", "--suggest-remove", "--why", "x", "--by", "sam"])
    assert "rejected card l1" in run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--reject-line", "--by", "sam")
    cards(app).note_line("card", "l1", remove=True, why="wrong")
    assert "removed card l1" in run_cli(capsys, "spec", repo, "card", "--line-id", "l1", "--approve-line", "--by", "sam")
    assert "deleted card l2" in run_cli(capsys, "spec", repo, "card", "--line-id", "l2", "--delete-line", "--by", "sam")
    cards(app).suggest_removal("card", "dead")
    assert "remove? dead" in run_cli(capsys, "spec", repo, "card")
    with pytest.raises(SystemExit, match="only a person"):
        main(["spec", repo, "card", "--keep"])
    with pytest.raises(SystemExit, match="only a person"):
        main(["spec", repo, "card", "--accept"])
    assert "kept card" in run_cli(capsys, "spec", repo, "card", "--keep", "--by", "sam")
    cards(app, "term").suggest_removal("timer", "dup")  # a glossary word too
    assert "removed timer" in run_cli(capsys, "term", repo, "timer", "--accept", "--by", "sam")
    cards(app).suggest_removal("card", "dead")
    assert "removed card" in run_cli(capsys, "spec", repo, "card", "--accept", "--by", "sam")
    assert "card" not in cards(app).cards
