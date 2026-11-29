"""Spec lines (spec_lines.py, DESIGN 7h): parse and write, ids, details, checks, limits."""

import pytest

from coderstanding.items import ItemError

from coderstanding.spec_lines import (DEFAULT_LIMITS, Line, check_limits, check_text, condition_count,
                                      dump_body, how_word, how_words_from, limits_from, parse_body,
                                      split_kw, text_issues, word_count)

BODY = """Control one timer without opening it.

- WHEN you tap Start → it counts down once a second <!-- {id: l1, by: sam, links: [Player#hit], fp: [["res://a.gd", abc]]} -->
- IF the timer is zero → Start can't be tapped <!-- {id: l2, by: claude, ai: true, ask: "Grey it out, or hide it?"} -->
- ALWAYS hand-written lines are a person's
Some closing words.
"""


def test_parse_keeps_text_lines_and_details():
    text, lines = parse_body(BODY, "you")
    assert text == "Control one timer without opening it.\n\nSome closing words."
    assert [(l.id, l.kw) for l in lines] == [("l1", "WHEN"), ("l2", "IF"), ("l3", "ALWAYS")]
    first, second, hand = lines
    assert (first.by, first.links, first.fp, first.approved) == ("sam", ["Player#hit"], {"res://a.gd": "abc"}, True)
    assert second.ai and second.open_question and second.needs_you and not second.approved
    assert (hand.by, hand.approved, hand.needs_you) == ("you", True, False)
    with pytest.raises(ItemError, match="unreadable details"):
        parse_body("- WHILE it rings → the screen flashes <!-- {broken -->", "you")


def test_write_reads_back_the_same():
    text, lines = parse_body(BODY, "you")
    lines[0].suggest, lines[0].why, lines[0].conflict = ["WHEN a → b", "IF c → d"], "two rules: one", "says x"
    again_text, again = parse_body(dump_body(text, lines), "you")
    assert again_text == text
    assert [(l.id, l.kw, l.text, l.by, l.ai, l.links, l.fp, l.suggest, l.why, l.ask, l.conflict) for l in again] == \
        [(l.id, l.kw, l.text, l.by, l.ai, l.links, l.fp, l.suggest, l.why, l.ask, l.conflict) for l in lines]
    assert "<!--" not in dump_body("x", [Line("l1", "ALWAYS", "plain", "you")]).split("ALWAYS plain")[0]


def test_copied_ids_get_free_ones():
    _, lines = parse_body("- WHEN a → b <!-- {id: l2} -->\n- WHEN c → d <!-- {id: l2} -->\n- WHEN e → f", "you")
    assert [l.id for l in lines] == ["l2", "l3", "l4"]


def test_keywords_and_text():
    assert split_kw("when  you tap → it goes") == ("WHEN", "you tap → it goes")
    assert split_kw("the time is big") == ("ALWAYS", "the time is big")
    with pytest.raises(ValueError, match="keyword"):
        check_text("SOMETIMES", "x")
    with pytest.raises(ValueError, match="needs text"):
        check_text("WHEN", "  ")
    with pytest.raises(ValueError, match="<!--"):
        check_text("WHEN", "a <!-- b")


def test_checks_count_words_conditions_and_how():
    assert word_count("you tap [[Start]] → it goes") == 5
    assert condition_count("it is paused and closed or locked unless done → resumes") == 4
    assert condition_count("you type minutes → shows minutes and seconds") == 1  # only the trigger counts
    assert how_word("save it in localStorage", how_words_from({})) == "localStorage"
    assert how_word("the cached-looking list", ["cache"]) is None
    labels = [i["label"] for i in text_issues(
        "the timer is paused and the app closed or the phone locked → it saves to the database "
        "and then everything resumes exactly where it was before", DEFAULT_LIMITS, ["database"])]
    assert labels == ["Over complex", "Wordy", "That's how"]
    assert text_issues("you tap Start → it counts down", DEFAULT_LIMITS, ["database"]) == []


def test_limits_from_settings():
    assert limits_from({}) == DEFAULT_LIMITS
    assert limits_from({"spec_limits": {"line_words": 12, "depth": 0, "nope": 3}}) == {**DEFAULT_LIMITS, "line_words": 12}
    assert how_words_from({"spec_how_words": ["db"]}) == ["db"]
    assert check_limits({"conditions": 3}) == {"conditions": 3}
    with pytest.raises(ValueError, match="unknown limit"):
        check_limits({"size": 3})
    with pytest.raises(ValueError, match="whole number"):
        check_limits({"depth": 0})
