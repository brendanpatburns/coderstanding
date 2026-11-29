"""Spec lines (docs/DESIGN.md 7h): the behaviour lines of a spec or rule card.

A spec says *what* the program does, never how, so another AI given only the specs builds a
program that behaves the same in any language. Each behaviour is one line in the card's body:

    - WHEN you tap Reset → time left goes back to the set time <!-- {id: l3, by: sam, links: [TimerCard#reset]} -->

The keyword says what kind of rule it is: WHEN (something happens), WHILE (a state holds),
IF (something goes wrong), WHERE (an optional feature is on), ALWAYS (true everywhere). The text
is `trigger → result`. The trailing HTML comment holds the line's details as a flow map, so the
file reads (and renders) as a plain list; a hand-written line without one is a person's line,
approved, and gets an id on the next save. Details:

- `id`: stable, `l1`, `l2`, ... per card; survives rewording (tests and links point at it).
- `by`: who wrote it. `ai: true` = an AI draft waiting for a person; `draft: true` = a person's
  unfinished line. Neither = approved: only a person approves, and an AI never rewrites an
  approved line, it can only `suggest` (one line = a rewrite, several = a split, `why` says why)
  or `remove: true` (a removal request, `why` says why: a person approving it deletes the line).
- `ask` / `answer`: the AI's question about the line and the person's answer.
- `conflict`: an AI note that this line contradicts another (critical until fixed).
- `links`: the code that does it (CLI targets `A`, `A>B`, `A#f`): what makes it built or tested.
- `fp`: `[target, fingerprint]` pairs of the links' code when a person last approved it (stale =
  the code changed since); `recheck: true` = the line changed after it was built.

This module is pure: parsing, writing and the size / complexity / "that's how" checks, with the
limits from the app's settings (`spec_limits`, `spec_how_words`). cards.py does the rest.
"""

import re
from dataclasses import dataclass, field

from .items import ItemError, dump_flow, parse_flow

KEYWORDS = ("WHEN", "WHILE", "IF", "WHERE", "ALWAYS")
LINE_PATTERN = re.compile(rf"^- ({'|'.join(KEYWORDS)})\b[ \t]*(.*?)[ \t]*(?:<!--[ \t]*(.*?)[ \t]*-->)?[ \t]*$")
ID_PATTERN = re.compile(r"^l(\d+)$")
ARROWS = ("→", "->")
CONDITION_WORDS = re.compile(r"\b(and|or|unless|except)\b", re.IGNORECASE)
LINK_WORDS = re.compile(r"\[\[([^\]]+)\]\]")

DEFAULT_LIMITS = {"line_words": 20, "node_words": 150, "conditions": 2, "node_lines": 10, "depth": 3}
LIMIT_TEXT = {"line_words": "words per line (warning)", "node_words": "words per spec (warning)",
              "conditions": "conditions per line (critical)", "node_lines": "lines per spec (critical)",
              "depth": "levels deep (critical)"}
# Words that say how something is built rather than what it does ("that's how" warning).
DEFAULT_HOW_WORDS = ("localStorage", "sessionStorage", "IndexedDB", "database", "SQL", "API",
                     "endpoint", "modal", "div", "component", "JSON", "cache", "cookie", "callback",
                     "thread", "mutex", "regex", "React", "HTTP", "socket", "singleton", "array",
                     "hashmap")
META_ORDER = ("id", "by", "ai", "draft", "links", "fp", "recheck", "suggest", "remove", "why", "ask",
              "answer", "conflict")


@dataclass
class Line:
    id: str
    kw: str
    text: str
    by: str
    ai: bool = False
    draft: bool = False
    links: list = field(default_factory=list)
    fp: dict = field(default_factory=dict)
    recheck: bool = False
    suggest: list = field(default_factory=list)
    remove: bool = False  # the AI asks a person to delete the line (`why` says why)
    why: str = ""
    ask: str = ""
    answer: str = ""
    conflict: str = ""

    @property
    def approved(self):
        return not self.ai and not self.draft

    @property
    def open_question(self):
        return bool(self.ask) and not self.answer

    @property
    def needs_you(self):
        """Waiting for a person: an AI draft, a person's draft, a suggestion, a removal request or an open
        question."""
        return not self.approved or bool(self.suggest) or self.remove or self.open_question


def split_kw(text):
    """("WHEN", "x → y") from "WHEN x → y"; a line with no keyword is an ALWAYS line."""
    text = " ".join(str(text).split())
    head, _, rest = text.partition(" ")
    if head.upper() in KEYWORDS:
        return head.upper(), rest.strip()
    return "ALWAYS", text


def check_text(kw, text):
    """Raise ValueError for a keyword or text a line cannot hold; returns (kw, text) cleaned."""
    if kw not in KEYWORDS:
        raise ValueError(f"keyword must be one of {', '.join(KEYWORDS)}, got {kw!r}")
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("a line needs text: trigger → result")
    if "<!--" in text or "-->" in text:
        raise ValueError("a line's text cannot hold <!-- or -->")
    return kw, text


def next_id(lines):
    used = [int(m[1]) for line in lines if (m := ID_PATTERN.match(line.id))]
    return f"l{max(used, default=0) + 1}"


def line_from_meta(kw, text, meta, default_by):
    def text_of(name):
        value = meta.get(name)
        return "" if value is None else str(value)
    suggest = meta.get("suggest") or []
    return Line(id=text_of("id"), kw=kw, text=text, by=text_of("by") or default_by,
                ai=meta.get("ai") is True, draft=meta.get("draft") is True,
                links=[str(t) for t in meta.get("links") or [] if str(t).strip()],
                fp={str(p[0]): str(p[1]) for p in meta.get("fp") or []
                    if isinstance(p, list) and len(p) == 2},
                recheck=meta.get("recheck") is True,
                suggest=[str(s) for s in (suggest if isinstance(suggest, list) else [suggest])],
                remove=meta.get("remove") is True,
                why=text_of("why"), ask=text_of("ask"), answer=text_of("answer"),
                conflict=text_of("conflict"))


def parse_body(body, default_by):
    """(text, lines) of a card body: the behaviour lines, and every other line as the text."""
    prose, lines = [], []
    for raw in body.splitlines():
        match = LINE_PATTERN.match(raw.rstrip())
        if not match:
            prose.append(raw)
            continue
        kw, text, meta_text = match[1], match[2], match[3]
        meta = {}
        if meta_text:
            try:
                meta, end = parse_flow(meta_text) if meta_text.startswith("{") else (None, 0)
                if not isinstance(meta, dict) or meta_text[end:].strip():
                    raise ItemError("not a {key: value} map")
            except (ItemError, ValueError, IndexError) as error:
                # the card is listed as unreadable and never overwritten (cards.py), like a bad file
                raise ItemError(f"line \"{kw} {text}\": unreadable details ({error}): {meta_text}") from error
        lines.append(line_from_meta(kw, text, meta, default_by))
    taken = set()
    for line in lines:  # hand-written lines (or a copied id) get a free id
        if not ID_PATTERN.match(line.id) or line.id in taken:
            line.id = next_id([*lines, *(Line(t, "", "", "") for t in taken)])
        taken.add(line.id)
    return "\n".join(prose).strip(), lines


def line_meta(line):
    values = {"id": line.id, "by": line.by, "ai": line.ai or None, "draft": line.draft or None,
              "links": line.links or None,
              "fp": [[t, d] for t, d in sorted(line.fp.items())] or None,  # pairs: targets may hold ':'
              "recheck": line.recheck or None,
              "suggest": line.suggest or None, "remove": line.remove or None, "why": line.why or None, "ask": line.ask or None,
              "answer": line.answer or None, "conflict": line.conflict or None}
    return {k: values[k] for k in META_ORDER if values[k] is not None}


def dump_line(line):
    return f"- {line.kw} {line.text} <!-- {dump_flow(line_meta(line))} -->"


def dump_body(text, lines):
    """The card body: the text, a blank line, then one behaviour line each."""
    parts = [text.strip()] if text.strip() else []
    if lines:
        parts.append("\n".join(dump_line(line) for line in lines))
    return "\n\n".join(parts)


# --- checks (size, complexity, "that's how") ---

def plain(text):
    return LINK_WORDS.sub(lambda m: m[1], text)


def word_count(text):
    return len([w for w in plain(text).split() if w not in ARROWS])


def trigger(text):
    for arrow in ARROWS:
        if arrow in text:
            return text.split(arrow, 1)[0]
    return text


def condition_count(text):
    """How many conditions the trigger joins: 1 + its and / or / unless / except."""
    return len(CONDITION_WORDS.findall(plain(trigger(text)))) + 1


def how_word(text, how_words):
    """The first word that says how it is built, or None."""
    for word in how_words:
        if re.search(rf"(?<![\w.]){re.escape(word)}(?![\w])", plain(text), re.IGNORECASE):
            return word
    return None


def limits_from(settings):
    """The app's limits (settings `spec_limits`), every unknown or bad value at its default."""
    saved = settings.get("spec_limits") if isinstance(settings.get("spec_limits"), dict) else {}
    return {k: saved[k] if type(saved.get(k)) is int and saved[k] > 0 else v
            for k, v in DEFAULT_LIMITS.items()}


def how_words_from(settings):
    saved = settings.get("spec_how_words")
    return list(saved) if isinstance(saved, list) and all(isinstance(w, str) for w in saved) \
        else list(DEFAULT_HOW_WORDS)


def check_limits(values):
    """Raise ValueError for an unknown limit or a value that is not a whole number from 1."""
    if not isinstance(values, dict):
        raise ValueError("limits must be a {name: number} object")
    for name, value in values.items():
        if name not in DEFAULT_LIMITS:
            raise ValueError(f"unknown limit: {name} (known: {', '.join(DEFAULT_LIMITS)})")
        if type(value) is not int or value < 1:
            raise ValueError(f"{name} must be a whole number from 1, got {value!r}")
    return values


def issue(sev, label, tip):
    return {"sev": sev, "label": label, "tip": tip}


def text_issues(text, limits, how_words):
    """The size, complexity and "that's how" issues of one line's text."""
    found = []
    conditions = condition_count(text)
    if conditions > limits["conditions"]:
        found.append(issue("crit", "Over complex",
                           f"{conditions} conditions in one line (limit {limits['conditions']}). "
                           "Two builders could read this differently: split it."))
    words = word_count(text)
    if words > limits["line_words"]:
        found.append(issue("warn", "Wordy", f"{words} words (limit {limits['line_words']})."))
    word = how_word(text, how_words)
    if word:
        found.append(issue("warn", "That's how",
                           f"\"{word}\" says how it is built. Say what a person sees or gets, "
                           "so any builder in any language makes the same thing."))
    return found
