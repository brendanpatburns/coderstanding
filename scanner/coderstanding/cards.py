"""Cards (docs/DESIGN.md 7, 7d): specs and memos, one Markdown file per card in
`<data>/<kind folder>/<id>.md` (items.py does the file format; same folder rule as tours).

A card *kind* only declares its folder, its stage workflow and its default stage:
- `spec` (`specs/`): the plan as nested epics, stages idea → todo → in-progress → review →
  implemented, plus dropped;
- `memo` (`memos/`, shown as "Notes" in the viewer): comments and information, stages todo →
  in-progress → done, plus na (N/A, the default: just information).
"Memo" is the code and storage name so it never mixes with notes.py (the per-class note fields
in notes.jsonl). A card's target key, for links and later comments, is `<kind>:<id>`
(`spec:effects`, `memo:why-udp`).

Every card has a title, an optional parent (same kind), an optional set level (default:
parent + 1, never shallower), a stage, a work `priority` (how soon) and an `importance` (how
much the functionality matters), both high / medium / low, `links` to classes, connections
and functions (CLI targets: `A`, `A>B`, `A#f`), free text (the body, [[wiki links]]) and a
sibling `order`. Ids come from the title once and never change.

Authors follow the notes model, per field: `by` is the card's author and `ai` lists the fields
still AI drafts (`ai: true` = all; an old file with `by: claude` and no `ai` counts as all AI).
A human edit of a field, or Accept, makes it the human's; an AI write never changes a field a
human has filled in and reports the fields it kept.

The store also computes what the sidebar shows (folding finer cards into their visible parent,
zoom with breadcrumbs, search and filters with paths) and the reverse index from classes and
lines to the cards that link them (`link_index`), so links are stored only on the card.
"""

from dataclasses import dataclass, field

from .apps import AppError, find_id
from .items import (Item, ItemError, ItemStore, check_id, focus_ids, free_id, stored_target,
                    slug, unknown_targets)
from .tours import open_tours
from .notes import AI_AUTHOR, ARROW, FUNCTION_SEP, HUMAN_AUTHOR, edge_key, function_key, node_key
from .planned import is_built
from .spec_lines import LINE_PATTERN, Line, check_text, dump_body, next_id, parse_body, split_kw
from .testcode import covering_tests, function_test_index, index_tests

PRIORITIES = ("high", "medium", "low")  # work priority and importance share one scale
FIELDS = ("title", "stage", "priority", "importance", "level", "parent", "links", "text")
OLD_FIELDS = {"status": "stage", "classes": "links"}  # field names of older spec files
SORTS = ("tree", "priority", "importance")
PATH_SEP = " › "
STAGE_LABELS = {"in-progress": "in progress", "na": "N/A"}  # UI words where they differ


@dataclass(frozen=True)
class Kind:
    name: str  # `spec` | `memo`: the target key prefix
    folder: str  # in the app's data folder; also the API path and CLI list command
    stages: tuple  # the workflow, in order
    default_stage: str  # a card with no stage set is in this one
    old_stages: dict = field(default_factory=dict)  # values of older files -> stages
    has_lines: bool = False  # the body holds behaviour lines (spec_lines.py, DESIGN 7h)


SPEC = Kind("spec", "specs", ("idea", "todo", "in-progress", "review", "implemented", "dropped"),
            "idea", {"planned": "todo", "doing": "in-progress", "done": "implemented"}, has_lines=True)
MEMO = Kind("memo", "memos", ("todo", "in-progress", "done", "na"), "na")
# The specs page (DESIGN 7h): rules hold lines true everywhere (written once, named in lines as
# [[Rule title]]); glossary terms give a shared word one meaning (title = the word, text = it).
RULE = Kind("rule", "rules", ("active", "dropped"), "active", has_lines=True)
TERM = Kind("term", "glossary", ("active", "dropped"), "active")
KINDS = {k.name: k for k in (SPEC, MEMO, RULE, TERM)}
BY_FOLDER = {k.folder: k for k in KINDS.values()}


def stage_value(kind, value):
    """A stage as stored: old names mapped (`done` -> `implemented`), None kept, else checked."""
    if value is None or value == "":
        return None
    value = kind.old_stages.get(value, value)
    if value not in kind.stages:
        raise ValueError(f"stage must be one of {', '.join(kind.stages)}, got {value!r}")
    return value


@dataclass
class Card:
    id: str
    title: str
    parent: str = None
    level: int = None  # the set level; None = parent's level + 1 (1 at the top)
    stage: str = None  # None = the kind's default stage
    priority: str = None
    importance: str = None
    links: list = field(default_factory=list)
    text: str = ""
    order: int = None  # place among its siblings (None: after the ordered ones, by title)
    by: str = HUMAN_AUTHOR
    ai: set = field(default_factory=set)  # fields still AI drafts
    lines: list = field(default_factory=list)  # spec_lines.Line, for kinds with lines
    remove: str = ""  # the AI's reason to delete the whole card: a removal request for a person


def check_fields(kind, values):
    """Raise ValueError for an unknown field or a value of the wrong type; returns the values
    with stages normalized (the API's and the CLI's input)."""
    values = dict(values)
    for name, value in values.items():
        if name not in FIELDS:
            raise ValueError(f"unknown field: {name} (known: {', '.join(FIELDS)})")
        if name == "title" and (not isinstance(value, str) or not value.strip()):
            raise ValueError("a card needs a title")
        if name == "stage":
            values[name] = stage_value(kind, value)
        if name in ("priority", "importance") and value is not None and value not in PRIORITIES:
            raise ValueError(f"{name} must be one of {', '.join(PRIORITIES)}, got {value!r}")
        if name == "level" and value is not None and (type(value) is not int or value < 1):
            raise ValueError(f"level must be a number from 1, got {value!r}")
        if name == "parent" and value is not None and not isinstance(value, str):
            raise ValueError("parent must be an id")
        if name == "links" and (not isinstance(value, list)
                                or not all(isinstance(c, str) and c.strip() for c in value)):
            raise ValueError("links must be a list of targets (Name, A>B, Name#function)")
        if name == "text" and not isinstance(value, str):
            raise ValueError("text must be text")
    return values


def is_empty(value):
    return value in (None, "", [])


def card_from_item(kind, item):
    meta = {OLD_FIELDS.get(k, k): v for k, v in item.meta.items()}
    by = str(meta.get("by") or HUMAN_AUTHOR)
    raw_ai = meta.get("ai", by == AI_AUTHOR)
    ai = set(FIELDS) if raw_ai is True else {OLD_FIELDS.get(f, f) for f in raw_ai} & set(FIELDS) \
        if isinstance(raw_ai, list) else set()
    values = {"title": str(meta.get("title") or item.id), "stage": meta.get("stage"),
              "priority": meta.get("priority"), "importance": meta.get("importance"),
              "level": meta.get("level"), "parent": meta.get("parent"),
              "links": [str(c) for c in meta.get("links") or []], "text": item.body.strip()}
    lines = []
    if kind.has_lines:
        values["text"], lines = parse_body(item.body, HUMAN_AUTHOR)
    try:
        values = check_fields(kind, values)
    except ValueError as error:
        raise ItemError(f"{kind.name} {item.id}: {error}") from error
    order = meta.get("order")
    return Card(item.id, **values, order=order if type(order) is int else None, by=by, ai=ai,
                lines=lines, remove=" ".join(str(meta.get("remove") or "").split()))


def card_to_item(card):
    meta = {"title": card.title}
    for name in ("parent", "level", "stage", "priority", "importance", "order"):
        if getattr(card, name) is not None:
            meta[name] = getattr(card, name)
    meta["links"] = card.links
    meta["by"] = card.by
    if card.ai:
        meta["ai"] = [f for f in FIELDS if f in card.ai]
    if card.remove:
        meta["remove"] = card.remove
    return Item(card.id, meta, dump_body(card.text, card.lines))


def priority_rank(value):
    return PRIORITIES.index(value) if value in PRIORITIES else len(PRIORITIES)


class Cards:
    """The cards of one kind of one app against its graph: read, check, fold, search, write."""

    def __init__(self, kind, data_dir, graph, notes):
        self.kind = kind
        self.store = ItemStore(data_dir, kind.folder)
        self.graph, self.notes = graph, notes
        self.reload()

    def reload(self):
        self.cards, self.broken = {}, {}
        for card_id in self.store.ids():
            try:
                self.cards[card_id] = card_from_item(self.kind, self.store.read(card_id))
            except ItemError as error:
                self.broken[card_id] = str(error)  # listed, never dropped or overwritten

    def key(self, card):
        """The card's target key (links, comments): `spec:<id>`, `memo:<id>`."""
        return f"{self.kind.name}:{card.id}"

    def stage(self, card):
        return card.stage or self.kind.default_stage

    # --- comments (comments.py, DESIGN 7d): `spec:<id>[#<line id>]`, the hooks it asks a kind for

    def comment_card_line(self, rest):
        """(card, line or None) of `<id>[#<line id>]`; card None when gone, line None when the
        target is the card or its line is gone."""
        card_id, _, line_id = rest.partition("#")
        card = self.cards.get(card_id)
        line = next((l for l in card.lines if l.id == line_id), None) if card and line_id else None
        return card, line

    def comment_exists(self, rest):
        card, line = self.comment_card_line(rest)
        return card is not None and ("#" not in rest or line is not None)

    def comment_anchor(self, rest):
        return None  # spec lines name code, they are not code: no line comments in them

    def comment_place(self, rest):
        card, line = self.comment_card_line(rest)
        if card is None:
            return None
        return {"title": card.title, "part": rest.partition("#")[2],
                "words": f"{line.kw} {line.text}" if line else ""}

    # --- the tree ---

    def get(self, card_id):
        if card_id not in self.cards:
            raise KeyError(f"no {self.kind.name} {card_id}")
        return self.cards[card_id]

    def parent_of(self, card):
        """The parent card, or None at the top (a missing parent or a cycle counts as the top)."""
        seen, at = {card.id}, card.parent
        while at in self.cards and at not in seen:
            seen.add(at)
            at = self.cards[at].parent
        return self.cards[card.parent] if card.parent in self.cards and at not in seen else None

    def sort_key(self, card):
        return (card.order is None, card.order or 0, card.title.lower(), card.id)

    def children(self, card_id):
        return sorted((c for c in self.cards.values()
                       if (p := self.parent_of(c)) is not None and p.id == card_id),
                      key=self.sort_key)

    def roots(self):
        return sorted((c for c in self.cards.values() if self.parent_of(c) is None),
                      key=self.sort_key)

    def ancestors(self, card):
        """[top, ..., parent] of a card."""
        chain, at = [], self.parent_of(card)
        while at is not None:
            chain.insert(0, at)
            at = self.parent_of(at)
        return chain

    def level(self, card):
        """The card's level: its set level, but never shallower than its parent's + 1."""
        parent = self.parent_of(card)
        least = self.level(parent) + 1 if parent else 1
        return max(card.level or least, least)

    def descendants(self, card_id):
        found = []
        for child in self.children(card_id):
            found += [child, *self.descendants(child.id)]
        return found

    def path(self, card):
        return [*self.ancestors(card), card]

    def tree_key(self, card):
        return [self.sort_key(p) for p in self.path(card)]

    def max_level(self):
        return max((self.level(c) for c in self.cards.values()), default=1)

    # --- checks (unknown links listed like lost notes) ---

    def unknown_links(self, card):
        return unknown_targets(self.graph, self.notes, card.links)

    def problems(self, card):
        found = [f"unknown link: {c}" for c in self.unknown_links(card)]
        if card.parent and card.parent not in self.cards:
            found.append(f"parent {card.parent} not found (shown at the top)")
        elif card.parent and self.parent_of(card) is None:
            found.append(f"parent {card.parent} makes a cycle (shown at the top)")
        if card.level is not None and card.level < self.level(card):
            found.append(f"level {card.level} is not finer than its parent "
                         f"(shown at level {self.level(card)})")
        return found

    def all_problems(self):
        """[(card id, problem)] of every card, unreadable files first."""
        return [*((i, f"unreadable: {e}") for i, e in sorted(self.broken.items())),
                *((c.id, p) for c in sorted(self.cards.values(), key=lambda c: c.id)
                  for p in self.problems(c))]

    # --- search, filters and sorting (levels ignored) ---

    def pick(self, query="", stage=None, priority=None, importance=None, sort=None):
        """Cards matching every word (titles, text, links) and the filters, in tree order or by
        priority / importance (high first, unset last, then tree order)."""
        stage = stage_value(self.kind, stage)
        for name, value in (("priority", priority), ("importance", importance)):
            if value is not None and value not in PRIORITIES:
                raise ValueError(f"{name} must be one of {', '.join(PRIORITIES)}, got {value!r}")
        if sort not in (None, *SORTS):
            raise ValueError(f"sort must be one of {', '.join(SORTS)}, got {sort!r}")
        words = [w.lower() for w in query.split() if w]
        hits = [c for c in self.cards.values()
                if all(w in " ".join([c.id, c.title, c.text, *c.links, *(l.text for l in c.lines)]).lower()
                       for w in words)
                and (stage is None or self.stage(c) == stage)
                and (priority is None or c.priority == priority)
                and (importance is None or c.importance == importance)]
        if sort in ("priority", "importance"):
            return sorted(hits, key=lambda c: (priority_rank(getattr(c, sort)), self.tree_key(c)))
        return sorted(hits, key=self.tree_key)

    def tree_focus(self, card_id):
        """View ids (`A`, `A→B`, `A#f`) the card and its finer cards link: what a spec's
        progress counts (progress.Progress.links_summary)."""
        card = self.get(card_id)
        return focus_ids(self.graph, self.notes, [link for c in (card, *self.descendants(card.id)) for link in c.links])

    def link_keys(self, card):
        """The classes and lines a card links, as view ids: `A`, `A→B` (a function: its class)."""
        keys = []
        for target in focus_ids(self.graph, self.notes, card.links):
            if ARROW not in target and target not in self.graph.nodes:
                target = target.rpartition(FUNCTION_SEP)[0]
            if target not in keys:
                keys.append(target)
        return keys

    # --- what the sidebar shows (DESIGN 7: folding, zoom, breadcrumbs) ---

    def fold(self, card, shown):
        """A sidebar box: the card, its shown children, and the finer cards folded into it
        (`finer`, their links as `folded_links`; `focus` = own and folded links)."""
        kids, folded = [], []
        for child in self.children(card.id):
            if shown(child):
                kids.append(self.fold(child, shown))
            else:
                folded += [child, *self.descendants(child.id)]
        own = set(card.links)
        folded_links = list(dict.fromkeys(c for s in folded for c in s.links if c not in own))
        return {"id": card.id, "finer": len(folded), "folded": [s.id for s in folded],
                "folded_links": folded_links,
                "focus": focus_ids(self.graph, self.notes, [*card.links, *folded_links]),
                "children": kids}

    def tree(self, level=None, zoom=None):
        """(boxes, breadcrumbs). Without zoom: top cards and every card up to `level` (None:
        all). Zoomed into a card: that card and its children, finer ones folded."""
        if zoom:
            top = self.get(zoom)
            crumbs = [{"id": s.id, "title": s.title} for s in self.path(top)]
            return [self.fold(top, lambda s: s.parent == top.id)], crumbs
        shown = (lambda s: True) if level is None else (lambda s: self.level(s) <= level)
        return [self.fold(s, shown) for s in self.roots()], []

    # --- JSON (the viewer's contract, DESIGN 7) ---

    def card_json(self, card):
        return {"kind": self.kind.name, "key": self.key(card), "id": card.id, "title": card.title,
                "parent": card.parent, "level": self.level(card), "level_set": card.level,
                "stage": self.stage(card), "stage_set": card.stage,
                "priority": card.priority, "importance": card.importance,
                "links": card.links, "text": card.text, "order": card.order,
                "by": card.by, "ai": bool(card.ai), "ai_fields": [f for f in FIELDS if f in card.ai],
                "remove": card.remove,
                "path": [{"id": s.id, "title": s.title} for s in self.path(card)],
                "children": [c.id for c in self.children(card.id)],
                "unknown_links": self.unknown_links(card),
                "focus": focus_ids(self.graph, self.notes, card.links),
                "problems": self.problems(card),
                "lines": [{"id": l.id, "kw": l.kw, "text": l.text, "by": l.by, "ai": l.ai,
                           "draft": l.draft, "links": l.links, "suggest": l.suggest,
                           "remove": l.remove, "why": l.why, "ask": l.ask, "answer": l.answer, "conflict": l.conflict}
                          for l in card.lines]}

    def hit_json(self, card):
        return {"kind": self.kind.name, "id": card.id, "title": card.title,
                "path": PATH_SEP.join(p.title for p in self.path(card)), "stage": self.stage(card),
                "stage_label": STAGE_LABELS.get(self.stage(card), self.stage(card)),
                "priority": card.priority, "importance": card.importance}

    def list_json(self, level=None, zoom=None, query="", stage=None, priority=None,
                  importance=None, sort=None):
        """The sidebar's data; a query, a filter or a sort adds the matching cards with their
        paths as `hits` (None without any)."""
        boxes, crumbs = self.tree(level, zoom)
        asked = query.strip() or stage or priority or importance or sort
        hits = [self.hit_json(c) for c in self.pick(query, stage, priority, importance, sort)] \
            if asked else None
        return {"kind": self.kind.name, "folder": self.kind.folder,
                "items": {i: self.card_json(c) for i, c in self.cards.items()},
                "tree": boxes, "roots": [c.id for c in self.roots()], "crumbs": crumbs,
                "hits": hits, "max_level": self.max_level(),
                "stages": list(self.kind.stages), "default_stage": self.kind.default_stage,
                "stage_labels": {s: STAGE_LABELS.get(s, s) for s in self.kind.stages},
                "priorities": list(PRIORITIES),
                "problems": [{"id": i, "problem": p} for i, p in self.all_problems()]}

    # --- writing ---

    def short_link(self, text):
        """A class link as the file keeps it: its short name when that is unique, else as given."""
        found = stored_target(self.graph, self.notes, text)
        if not found or found[0] != "node":
            return text
        name = self.graph.nodes[found[1]].name
        try:
            return name if find_id(self.graph, self.notes, name) == found[1] else found[1]
        except AppError:
            return found[1]

    def new_id(self, title):
        return free_id(slug(title, self.kind.name), set(self.cards) | set(self.broken))

    def check_place(self, card):
        """Refuse a missing parent, a parent cycle, or a set level shallower than allowed."""
        if card.parent is None:
            least = 1
        else:
            if card.parent not in self.cards:
                raise ValueError(f"no {self.kind.name} {card.parent} to be the parent")
            at = card.parent
            while at is not None:
                if at == card.id:
                    raise ValueError(f"{card.parent} is inside {card.id}: that would make a cycle")
                at = self.cards[at].parent if at in self.cards else None
            least = self.level(self.cards[card.parent]) + 1
        if card.level is not None and card.level < least:
            raise ValueError(f"level {card.level} is shallower than its parent allows "
                             f"(at least {least})")

    def write(self, card_id, values, by=HUMAN_AUTHOR, ai=False, position=None):
        """Create or update a card with `values` (some of FIELDS) as `by`. A human write makes
        each changed field the human's; an AI write (ai=True) keeps fields a human filled in.
        `position`: its place among its (new) siblings. Returns (card, fields kept)."""
        check_id(card_id)
        if card_id in self.broken:
            raise ValueError(f"{card_id}.md cannot be read; fix the file first: {self.broken[card_id]}")
        values = check_fields(self.kind, values)
        if self.kind.has_lines and any(LINE_PATTERN.match(row.strip()) for row in values.get("text", "").splitlines()):
            raise ValueError("the text cannot hold behaviour lines (- WHEN ...): add them as lines, "
                             "so they wait for a person's approval")
        if "links" in values:
            values["links"] = list(dict.fromkeys(self.short_link(c.strip()) for c in values["links"]))
        for name in ("text", "title"):
            if name in values:
                values[name] = values[name].strip()
        if values.get("parent") == "":
            values["parent"] = None
        old = self.cards.get(card_id)
        if old is None:
            if not values.get("title"):
                raise ValueError(f"a new {self.kind.name} needs a title")
            card = Card(card_id, values["title"], by=by)
        else:
            card = Card(**{**vars(old), "links": list(old.links), "ai": set(old.ai), "lines": list(old.lines)})
        kept = []
        for name, value in values.items():
            if old is not None and getattr(old, name) == value:
                continue  # sent back unchanged: keeps its author
            if ai and old is not None and name not in old.ai and not is_empty(getattr(old, name)):
                kept.append(name)
                continue
            setattr(card, name, value)
            (card.ai.add if ai else card.ai.discard)(name)
            if not ai:
                card.by = by
        if old is None and ai:
            card.ai |= set(values)
        if old is not None and card.parent != old.parent and "level" not in values \
                and card.level is not None:
            parent = self.cards.get(card.parent)
            if card.level <= (self.level(parent) if parent else 0):
                card.level = None  # moved under a deeper parent: follow it
        self.check_place(card)
        moved = old is None or card.parent != old.parent or position is not None
        self.cards[card_id] = card
        if moved:
            self.place(card, position)
        self.store.write(card_to_item(card))
        return card, kept

    def place(self, card, position=None):
        """Put the card at `position` among its siblings (None: last) and renumber them."""
        siblings = [s for s in (self.children(card.parent) if card.parent else self.roots())
                    if s.id != card.id]
        at = len(siblings) if position is None else max(0, min(int(position), len(siblings)))
        self.renumber([*siblings[:at], card, *siblings[at:]], skip=card.id)

    def renumber(self, siblings, skip=None):
        for number, sibling in enumerate(siblings):
            if sibling.order != number:
                sibling.order = number
                if sibling.id != skip:
                    self.store.write(card_to_item(sibling))

    def ai_draft_only(self, card):
        """True when no person ever touched the card: every filled field and every line is still
        an AI draft (an old AI draft card that `specs --move-ai-drafts` moves into a branch)."""
        return all(f in card.ai for f in FIELDS if not is_empty(getattr(card, f))) \
            and all(line.ai for line in card.lines)

    def delete(self, card_id):
        """Delete a card (a person, or a merge); its children move up to its parent, in its
        place. Returns their ids. An AI never deletes on main: it drops its own branch edit."""
        card = self.get(card_id)
        parent = self.parent_of(card)
        siblings = self.children(parent.id) if parent else self.roots()
        kids = self.children(card_id)
        at = siblings.index(card)
        for kid in kids:
            kid.parent = parent.id if parent else None
            self.store.write(card_to_item(kid))
        del self.cards[card_id]
        self.store.delete(card_id)
        self.renumber([*siblings[:at], *kids, *siblings[at + 1:]])
        return [k.id for k in kids]

    def suggest_removal(self, card_id, why):
        """The AI asks a person to delete a card (`why` is required); a person approves it with
        `approve_removal` or keeps the card with `keep`."""
        card = self.get(card_id)
        card.remove = " ".join(str(why or "").split())
        if not card.remove:
            raise ValueError("a removal request needs a reason: --why \"...\"")
        self.store.write(card_to_item(card))
        return card

    def approve_removal(self, card_id):
        """A person approves a card's removal request: the card is deleted (children move up)."""
        if not self.get(card_id).remove:
            raise ValueError(f"{self.kind.name} {card_id} has no removal request")
        return self.delete(card_id)

    def keep(self, card_id):
        """A person drops a card's removal request: the card stays."""
        card = self.get(card_id)
        if not card.remove:
            raise ValueError(f"{self.kind.name} {card_id} has no removal request")
        card.remove = ""
        self.store.write(card_to_item(card))
        return card

    def accept(self, card_id, fields=None, by=HUMAN_AUTHOR):
        """Make the AI draft fields (default: all) `by`'s."""
        card = self.get(card_id)
        if card.remove:
            raise ValueError(f"{self.kind.name} {card_id} has a removal request: approve it (it "
                             "deletes the card) or keep the card first")
        if fields is not None and (not isinstance(fields, list)
                                   or not set(fields) <= set(FIELDS)):
            raise ValueError(f"fields must be some of {', '.join(FIELDS)}")
        card.ai -= set(FIELDS if fields is None else fields)
        card.by = by
        self.store.write(card_to_item(card))
        return card

    # --- behaviour lines (spec_lines.py, DESIGN 7h) ---
    # Only a person approves. An AI's word changes are branch edits (spec_branches.py, DESIGN 7h);
    # on main it only asks or notes a conflict. A merge applies its edits through these operations.

    def lines_card(self, card_id):
        if not self.kind.has_lines:
            raise ValueError(f"a {self.kind.name} has no behaviour lines")
        return self.get(card_id)

    def line(self, card, line_id):
        for line in card.lines:
            if line.id == line_id:
                return line
        raise KeyError(f"no line {line_id} in {self.kind.name} {card.id}")

    def save(self, card):
        self.store.write(card_to_item(card))

    def clean_links(self, links):
        if not isinstance(links, (list, tuple)) or not all(isinstance(t, str) for t in links):
            raise ValueError("links must be a list of targets (Name, A>B, Name#function)")
        return list(dict.fromkeys(self.short_link(t.strip()) for t in links if t.strip()))

    def target_key(self, target):
        """The fingerprint key of a link (`node:A`, `edge:A→B`, `node:A#f`), or None if unknown."""
        found = stored_target(self.graph, self.notes, target)
        if not found:
            return None
        kind, *ids = found
        return edge_key(*ids) if kind == "edge" else function_key(*ids) if kind == "function" \
            else node_key(ids[0])

    def stamp(self, line):
        """Remember the links' code as it is now (approve, Still true): later changes are stale."""
        line.fp = {t: fp for t in line.links
                   if (key := self.target_key(t)) and (fp := self.graph.fingerprints.get(key))}
        line.recheck = False

    def stale_links(self, line):
        """The links whose code changed since a person approved the line."""
        return [t for t, fp in sorted(line.fp.items())
                if (key := self.target_key(t)) and (now := self.graph.fingerprints.get(key))
                and now != fp]

    def reality(self, line, tests_index=None):
        """(state, test files) of a line's code: `none` (no known code linked), `planned` (linked
        code not built yet: a stub), `built`, or `tested` (built, and a test uses it)."""
        found = [f for t in line.links if (f := stored_target(self.graph, self.notes, t))]
        if not found:
            return "none", []
        functions, classes = tests_index or (function_test_index(self.graph), index_tests(self.graph))
        built, tests = True, set()
        for kind, *ids in found:
            node = self.graph.nodes[ids[0]]
            if kind == "function":
                members = [m for m in node.members if m.name == ids[1]]
                built = built and is_built(node) and any(is_built(m) for m in members)
                tests |= functions.get((ids[0], ids[1])) or set(covering_tests(self.graph, ids[0], classes))
            else:
                built = built and (kind == "edge" or is_built(node))
                tests |= set(covering_tests(self.graph, ids[0], classes))
        if not built:
            return "planned", []
        return ("tested" if tests else "built"), sorted(tests)

    def add_line(self, card_id, kw, text, by=HUMAN_AUTHOR, ai=False, links=(), why="", position=None):
        """A new line as `by`: a person's is approved at once, an AI's is a draft."""
        card = self.lines_card(card_id)
        kw, text = check_text(kw, text)
        line = Line(next_id(card.lines), kw, text, by, ai=ai, links=self.clean_links(list(links)),
                    why=" ".join(str(why or "").split()))
        if not ai:
            self.stamp(line)
        at = len(card.lines) if position is None else max(0, min(int(position), len(card.lines)))
        card.lines.insert(at, line)
        self.save(card)
        return line

    def edit_line(self, card_id, line_id, by=HUMAN_AUTHOR, kw=None, text=None, links=None):
        """Reword and/or relink a line. A person's edit approves it (and asks for a recheck when
        it was built: the code may not match the new words). An AI only relinks (`links`)."""
        card = self.lines_card(card_id)
        line = self.line(card, line_id)
        if kw is not None or text is not None:
            new = check_text(kw or line.kw, line.text if text is None else text)
            if new != (line.kw, line.text):
                was_built = line.approved and bool(line.fp)
                line.kw, line.text = new
                line.suggest, line.remove = [], False
                line.by, line.ai, line.draft, line.why = by, False, False, ""
                line.recheck = line.recheck or was_built
        if links is not None:
            line.links = self.clean_links(links)
            if line.approved:
                recheck = line.recheck
                self.stamp(line)
                line.recheck = recheck
        self.save(card)
        return line

    def approve_line(self, card_id, line_id, by=HUMAN_AUTHOR):
        """A person approves a line: its suggestion is applied (one line = a rewrite, several = a
        split into lines after it), it stops being a draft, and its code is remembered. A removal
        request deletes the line instead. Returns the lines approved ([] after a removal)."""
        card = self.lines_card(card_id)
        line = self.line(card, line_id)
        if line.open_question:
            raise ValueError(f"line {line_id} has an open question: answer it first")
        done = [line]
        if line.remove:
            card.lines.remove(line)
            self.save(card)
            return []
        if line.suggest:
            parts = [check_text(*split_kw(s)) for s in line.suggest]
            was_built = bool(line.fp)
            line.kw, line.text = parts[0]
            line.by = AI_AUTHOR
            at = card.lines.index(line)
            for kw, text in parts[1:]:
                extra = Line(next_id(card.lines), kw, text, AI_AUTHOR, links=list(line.links))
                at += 1
                card.lines.insert(at, extra)
                done.append(extra)
            for each in done:
                each.ai = each.draft = False
                each.suggest, each.why = [], ""
                self.stamp(each)
                each.recheck = was_built
        else:
            line.ai = line.draft = False
            self.stamp(line)
        self.save(card)
        return done

    def reject_line(self, card_id, line_id):
        """Drop a line's suggestion or removal request (the person keeps their words), or an AI
        draft line. Returns the line, or None when it was deleted."""
        card = self.lines_card(card_id)
        line = self.line(card, line_id)
        if line.suggest or line.remove:
            line.suggest, line.remove, line.why = [], False, ""
        elif line.ai:
            card.lines.remove(line)
            line = None
        else:
            raise ValueError(f"line {line_id} is not an AI draft and has no suggestion: delete it instead")
        self.save(card)
        return line

    def answer_line(self, card_id, line_id, answer):
        card = self.lines_card(card_id)
        line = self.line(card, line_id)
        if not line.ask:
            raise ValueError(f"line {line_id} has no question")
        answer = " ".join(str(answer or "").split())
        if not answer:
            raise ValueError("an answer needs text")
        line.answer = answer
        self.save(card)
        return line

    def line_still_true(self, card_id, line_id):
        """The line still matches its code: remember the code as it is now, clear the recheck."""
        card = self.lines_card(card_id)
        line = self.line(card, line_id)
        self.stamp(line)
        self.save(card)
        return line

    def delete_line(self, card_id, line_id):
        """Delete a line (a person, or a merge; an AI drops its own branch edit instead)."""
        card = self.lines_card(card_id)
        line = self.line(card, line_id)
        card.lines.remove(line)
        self.save(card)

    def note_line(self, card_id, line_id, suggest=None, why=None, ask=None, conflict=None, remove=None):
        """The AI's notes on a line (None = unchanged): `ask` (a new question clears the answer)
        and `conflict` ("" clears) are the AI's only writes on main; `suggest` lines ("WHEN x →
        y", several = a split; [] clears), `remove` (True asks a person to delete the line, needs
        a `why`; False clears) and `why` are how a merge applies an AI's change (and how old AI
        drafts were kept on main, before `specs --move-ai-drafts`)."""
        card = self.lines_card(card_id)
        line = self.line(card, line_id)
        if remove and not (why or line.why).strip():
            raise ValueError("a removal request needs a reason: --why \"...\"")
        if suggest:
            line.remove = False
        if suggest is not None:
            line.suggest = [" ".join(check_text(*split_kw(s))) for s in suggest]
        if remove is not None:
            line.remove = bool(remove)
            if remove:
                line.suggest = []
        if why is not None:
            line.why = " ".join(str(why).split())
        if ask is not None:
            line.ask, line.answer = " ".join(str(ask).split()), ""
        if conflict is not None:
            line.conflict = " ".join(str(conflict).split())
        self.save(card)
        return line


def open_cards(app, graph, notes, kind):
    """One kind's cards of an app (in its data folder, like tours); kind = `spec` | `memo`."""
    return Cards(KINDS[kind], app.data, graph, notes)


def link_index(app, graph, notes):
    """The reverse links: view id (`A` class, `A→B` line) -> [hit json] of every card of every
    kind linking it (a function link counts for its class). The one place the view's badges,
    the details panel and `node` read it, so links are stored only on the card."""
    index = {}
    for kind in KINDS:
        cards = open_cards(app, graph, notes, kind)
        for card in sorted(cards.cards.values(), key=cards.tree_key):
            for key in cards.link_keys(card):
                index.setdefault(key, []).append(cards.hit_json(card))
    return index


def linked_texts(app, graph, notes):
    """class id -> [(title, text)] of every spec, memo and tour step linking it (a function
    link counts for its class): what `find` searches beside the notes."""
    texts = {}
    for kind in KINDS:
        cards = open_cards(app, graph, notes, kind)
        for card in cards.cards.values():
            for key in cards.link_keys(card):
                texts.setdefault(key, []).append((card.title, card.text))
    tours = open_tours(app, graph, notes)
    for tour in tours.all():
        for step in tour.steps:
            for key in {t.partition(FUNCTION_SEP)[0] for t in tours.focus_of(step)}:
                texts.setdefault(key, []).append((step.title or tour.title, step.text))
    return texts
