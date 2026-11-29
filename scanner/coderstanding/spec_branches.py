"""Spec branches (docs/DESIGN.md 7h, "Spec branches"): named sets of pending spec edits.

The approved specs ("main") stay the truth about the program now. A branch holds edits that
are not true yet: add a line, change a line (before -> after), remove a line, build a line (an
approved line that is not built yet, words unchanged), a new spec / rule / glossary word, or the
removal of one. Merging applies them through the cards' own line operations (cards.py), so
authorship, approval and fingerprints follow the usual rules.

Storage: Coderstanding's own records, not git branches: one Markdown file per branch in
`<data>/branches/<id>.md` (front matter only, one `edits:` block list), batches in
`<data>/branches/batches/<id>.md`. Plain, diff-friendly text, synced with the rest of the data.

    ---
    id: remember-the-preview-mode
    title: Remember the preview mode
    why: Start VR should use the mode you used last
    by: sam
    state: draft
    created: 2026-11-26 10:12
    edits:
      - id: e1
        kind: change
        folder: specs
        card: my-vr-app
        line: l2
        before: "WHEN you press Start VR → the headset shows the scene in Material Preview"
        after: "WHEN you press Start VR → the headset shows the scene in the last selected preview mode"
        fp: [[DIGITSVR_OT_toggle_vr, 3f2a…]]
        by: sam
    ---

`before` is the edit's base: main's words when the edit was made. A **clash** is two open
branches touching the same line (or card), or main's words no longer matching `before`; a clash
blocks the merge until it is resolved (close one branch, drop the edit, or rebase it).

Who may do what (as for lines): an AI creates Draft branches and adds edits to Draft branches
(its edits are drafts a person approves); only a person marks a branch Ready, merges, closes or
rebases it. Life cycle: draft -> ready -> building (code linked, often in a batch) -> built
(shown when the merge checks pass) -> merged (the edits became the approved specs; the file
stays as the archive) · closed (dropped) any time before.
"""

import datetime
from dataclasses import dataclass, field
from pathlib import Path

from . import worktrees
from .filewalk import git_in_history, git_start_commit

from .items import Item, ItemError, ItemStore, check_id, free_id, slug
from .notes import AI_AUTHOR, HUMAN_AUTHOR
from .spec_lines import Line, check_text, split_kw

FOLDER = "branches"
BATCH_FOLDER = "branches/batches"
STATES = ("draft", "ready", "building", "merged", "closed")  # stored; "built" is shown, never stored
OPEN_STATES = ("draft", "ready", "building")
KINDS = ("add", "change", "remove", "build", "new-card", "remove-card", "change-card")
LINE_KINDS = ("change", "remove", "build")  # edits on one main line
CARD_WORDS = ""  # the "line" of a change-card edit's touch key: a card's title and why
CARD_FOLDERS = ("specs", "rules", "glossary")
CODE_MODES = ("one", "each", "none")  # a batch's code: one worktree, one per branch, none yet
BRANCH_FIELDS = ("title", "why", "by", "ai", "state", "created", "batch", "code", "merged", "merged_by",
                 "merged_ai", "merged_asked", "merged_asked_in", "closed", "code_merged", "code_merged_by",
                 "from_comments")
EDIT_FIELDS = ("id", "kind", "folder", "card", "line", "after_line", "before", "before_text", "after", "links",
               "title", "text", "parent", "fp", "made", "by", "ai", "why")
STATE_WORDS = {"draft": "Draft", "ready": "Ready", "building": "Building", "built": "Built",
               "merged": "Merged", "closed": "Closed"}


class NeedsConfirm(ValueError):
    """A merge with open items waits for a yes: `warnings` are the items in plain words."""

    def __init__(self, branch_id, warnings):
        self.warnings = warnings
        super().__init__(f"{branch_id} is not complete: " + "; ".join(warnings))


@dataclass
class Edit:
    id: str
    kind: str
    folder: str = "specs"
    card: str = ""
    line: str = ""        # change / remove / build: the main line; add: its id once merged
    after_line: str = ""  # add: after this main line ("" = at the end)
    before: str = ""      # change / remove / build: main's "KW text" when the edit was made; change-card: its title
    before_text: str = ""  # change-card: main's why (a word's meaning) when the edit was made
    after: str = ""       # add / change: the new "KW text"
    links: list = field(default_factory=list)  # add / change: code links ([] on a change = keep)
    title: str = ""       # new-card / change-card: (new) title (a word for the glossary); remove-card: its title
    text: str = ""        # new-card / change-card: (new) why it exists / the word's meaning
    parent: str = ""      # new-card (spec): its parent spec
    fp: dict = field(default_factory=dict)  # the line's code fingerprints when the edit was made
    made: str = ""        # merged: the line id an add became
    by: str = HUMAN_AUTHOR
    ai: bool = False      # an AI's edit: a draft a person approves (merging approves it)
    why: str = ""


@dataclass
class Branch:
    id: str
    title: str
    why: str = ""
    by: str = HUMAN_AUTHOR
    ai: bool = False
    state: str = "draft"
    created: str = ""
    batch: str = ""
    code: dict = field(default_factory=dict)  # {worktree?: path or name, branch?: git branch}
    merged: str = ""
    merged_by: str = ""       # who merged it: a person, or the AI (merged_ai) ...
    merged_ai: bool = False
    merged_asked: str = ""    # ... as this person asked (their `want: merge` comment merged_asked_in)
    merged_asked_in: str = ""
    closed: str = ""
    code_merged: str = ""     # when the code was marked as merged into main (by an AI or a person)
    code_merged_by: str = ""  # ... and who marked it
    edits: list = field(default_factory=list)
    from_comments: list = field(default_factory=list)  # comment ids it was opened (or joined) from

    @property
    def open(self):
        return self.state in OPEN_STATES


@dataclass
class Batch:
    id: str
    title: str
    branches: list = field(default_factory=list)  # branch ids, in build order
    code: str = "none"  # one | each | none
    worktree: str = ""
    by: str = HUMAN_AUTHOR
    created: str = ""


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def line_words(line):
    """A line as one string, the way edits keep it: "WHEN x → y"."""
    return f"{line.kw} {line.text}"


# --- the files ---

def edit_from_meta(meta):
    if not isinstance(meta, dict) or meta.get("kind") not in KINDS:
        raise ItemError(f"bad edit: {meta!r}")
    text = lambda name: "" if meta.get(name) is None else str(meta[name])
    return Edit(id=text("id"), kind=meta["kind"], folder=text("folder") or "specs", card=text("card"),
                line=text("line"), after_line=text("after_line"), before=text("before"), before_text=text("before_text"),
                after=text("after"), links=[str(t) for t in meta.get("links") or []],
                title=text("title"), text=text("text"), parent=text("parent"),
                fp={str(p[0]): str(p[1]) for p in meta.get("fp") or [] if isinstance(p, list) and len(p) == 2},
                made=text("made"), by=text("by") or HUMAN_AUTHOR, ai=meta.get("ai") is True, why=text("why"))


def edit_meta(edit):
    values = {"id": edit.id, "kind": edit.kind, "folder": edit.folder, "card": edit.card,
              "line": edit.line, "after_line": edit.after_line, "before": edit.before,
              "before_text": edit.before_text, "after": edit.after, "links": edit.links or None, "title": edit.title,
              "text": edit.text, "parent": edit.parent,
              "fp": [[t, d] for t, d in sorted(edit.fp.items())] or None, "made": edit.made,
              "by": edit.by, "ai": edit.ai or None, "why": edit.why}
    return {k: values[k] for k in EDIT_FIELDS if values[k] not in (None, "")}


def branch_from_item(item):
    meta = item.meta
    state = meta.get("state") or "draft"
    if state not in STATES:
        raise ItemError(f"branch {item.id}: state must be one of {', '.join(STATES)}, got {state!r}")
    text = lambda name: "" if meta.get(name) is None else str(meta[name])
    code = meta.get("code") if isinstance(meta.get("code"), dict) else {}
    edits = [edit_from_meta(e) for e in meta.get("edits") or []]
    return Branch(item.id, text("title") or item.id, why=text("why"), by=text("by") or HUMAN_AUTHOR,
                  ai=meta.get("ai") is True, state=state, created=text("created"), batch=text("batch"),
                  code={str(k): str(v) for k, v in code.items() if v}, merged=text("merged"),
                  merged_by=text("merged_by"), merged_ai=meta.get("merged_ai") is True,
                  merged_asked=text("merged_asked"), merged_asked_in=text("merged_asked_in"),
                  closed=text("closed"), code_merged=text("code_merged"),
                  code_merged_by=text("code_merged_by"), edits=edits,
                  from_comments=[str(c) for c in meta.get("from_comments") or []])


def branch_to_item(branch):
    values = {"title": branch.title, "why": branch.why, "by": branch.by, "ai": branch.ai or None,
              "state": branch.state, "created": branch.created, "batch": branch.batch,
              "code": branch.code or None, "merged": branch.merged, "merged_by": branch.merged_by,
              "merged_ai": branch.merged_ai or None, "merged_asked": branch.merged_asked,
              "merged_asked_in": branch.merged_asked_in, "closed": branch.closed,
              "code_merged": branch.code_merged, "code_merged_by": branch.code_merged_by,
              "from_comments": branch.from_comments or None}
    meta = {k: values[k] for k in BRANCH_FIELDS if values[k] not in (None, "")}
    if branch.edits:
        meta["edits"] = [edit_meta(e) for e in branch.edits]
    return Item(branch.id, meta, "")


def batch_from_item(item):
    meta = item.meta
    code = str(meta.get("code") or "none")
    return Batch(item.id, str(meta.get("title") or item.id), [str(b) for b in meta.get("branches") or []],
                 code if code in CODE_MODES else "none", str(meta.get("worktree") or ""),
                 str(meta.get("by") or HUMAN_AUTHOR), str(meta.get("created") or ""))


def batch_to_item(batch):
    meta = {"title": batch.title, "branches": batch.branches, "code": batch.code,
            "worktree": batch.worktree, "by": batch.by, "created": batch.created}
    return Item(batch.id, {k: v for k, v in meta.items() if v not in (None, "")}, "")


def next_edit_id(edits):
    used = [int(e.id[1:]) for e in edits if e.id[:1] == "e" and e.id[1:].isdigit()]
    return f"e{max(used, default=0) + 1}"


# --- clashes (pure) ---

def touch_keys(edit):
    """What an edit touches on main: a line (folder, card, line) or a whole card (folder, card)."""
    if edit.kind in LINE_KINDS:
        return {(edit.folder, edit.card, edit.line)}
    if edit.kind in ("remove-card", "new-card"):
        return {(edit.folder, edit.card)}
    if edit.kind == "change-card":
        return {(edit.folder, edit.card, CARD_WORDS)}  # its title and why: meets the card, not its lines
    return set()


def keys_meet(one, other):
    """Two touch keys meet when they are the same, or one is a card and the other is in it."""
    return one == other or (len(one) == 2 and other[:2] == one) or (len(other) == 2 and one[:2] == other)


def branch_clashes(branches, main_words):
    """{branch id: [{edit, with, why}]} for every open branch: `with` is another branch's id
    (both touch the same line or card) or "main" (main's words changed since the edit's base,
    the line or card is gone, or a new card's id is taken). `main_words(folder, card, line)`:
    main's "KW text" of a line, the card's title for line "" (a card), with `why=True` (title, why),
    or None when it is gone."""
    found = {}
    open_ones = [b for b in branches if b.open]
    for branch in open_ones:
        rows = []
        for edit in branch.edits:
            if edit.kind in LINE_KINDS:
                now = main_words(edit.folder, edit.card, edit.line)
                if now is None:
                    rows.append({"edit": edit.id, "with": "main", "why": "the line is gone from main"})
                elif now != edit.before:
                    rows.append({"edit": edit.id, "with": "main", "why": f"main changed it since: {now}"})
            elif edit.kind == "remove-card" and main_words(edit.folder, edit.card, "") is None:
                rows.append({"edit": edit.id, "with": "main", "why": "it is gone from main"})
            elif edit.kind == "new-card" and main_words(edit.folder, edit.card, "") is not None:
                rows.append({"edit": edit.id, "with": "main", "why": f"main has {edit.folder}/{edit.card} now"})
            elif edit.kind == "change-card":
                now = main_words(edit.folder, edit.card, "", why=True)
                if now is None:
                    rows.append({"edit": edit.id, "with": "main", "why": "it is gone from main"})
                elif now != (edit.before, edit.before_text):
                    rows.append({"edit": edit.id, "with": "main", "why": f"main changed it since: {now[0]}"})
            for other in open_ones:
                if other.id == branch.id:
                    continue
                if any(keys_meet(mine, theirs) for theirs_edit in other.edits
                       for mine in touch_keys(edit) for theirs in touch_keys(theirs_edit)):
                    rows.append({"edit": edit.id, "with": other.id, "why": f"“{other.title}” touches it too"})
        if rows:
            found[branch.id] = rows
    return found


class SpecBranches:
    """One app's spec branches and batches against its approved specs (a spec_page.SpecPage:
    its card stores are main, its line rows draw the branch view)."""

    def __init__(self, data_dir, page, clock=now_text):
        self.store = ItemStore(data_dir, FOLDER)
        self.batch_store = ItemStore(data_dir, BATCH_FOLDER)
        self.page, self.clock = page, clock
        self.reload()

    def reload(self):
        self.branches, self.batches, self.broken = {}, {}, {}
        for branch_id in self.store.ids():
            try:
                self.branches[branch_id] = branch_from_item(self.store.read(branch_id))
            except ItemError as error:
                self.broken[branch_id] = str(error)  # listed, never overwritten
        for batch_id in self.batch_store.ids():
            try:
                self.batches[batch_id] = batch_from_item(self.batch_store.read(batch_id))
            except ItemError as error:
                self.broken[f"batches/{batch_id}"] = str(error)

    def get(self, branch_id):
        if branch_id not in self.branches:
            raise KeyError(f"no branch {branch_id}")
        return self.branches[branch_id]

    def save(self, branch):
        self.branches[branch.id] = branch
        self.store.write(branch_to_item(branch))

    def ordered(self):
        """Open branches first, then merged and closed ones; oldest first in each."""
        return sorted(self.branches.values(), key=lambda b: (not b.open, b.created, b.id))

    # --- comments (comments.py, DESIGN 7d): `branch:<id>[#<edit id>]`

    def comment_branch_edit(self, rest):
        branch_id, _, edit_id = rest.partition("#")
        branch = self.branches.get(branch_id)
        edit = next((e for e in branch.edits if e.id == edit_id), None) if branch and edit_id else None
        return branch, edit

    def comment_exists(self, rest):
        branch, edit = self.comment_branch_edit(rest)
        return branch is not None and ("#" not in rest or edit is not None)

    def comment_anchor(self, rest):
        return None

    def comment_place(self, rest):
        branch, edit = self.comment_branch_edit(rest)
        if branch is None:
            return None
        part = rest.partition("#")[2]
        return {"title": branch.title, "part": f"edit {part}" if part else "",
                "words": (edit.after or edit.before or edit.title) if edit else ""}

    def comment_branch(self, branch_id):
        """What a comment that links this branch shows (read from its file: it may have merged
        or closed since this store loaded), or None when it is gone."""
        try:
            branch = branch_from_item(self.store.read(branch_id))
        except (KeyError, ItemError):
            return None
        return {"id": branch.id, "title": branch.title, "state": branch.state, "edits": len(branch.edits),
                "code": branch.code, "merged": branch.merged, "merged_by": branch.merged_by,
                "merged_ai": branch.merged_ai, "merged_asked": branch.merged_asked,
                "merged_asked_in": branch.merged_asked_in, "closed": branch.closed}

    def from_comment(self, comments, comment_id, title, by=AI_AUTHOR, ai=True, why=""):
        """Open a Draft branch for a comment on a spec, rule or word (or one of their lines), or
        join the open branch that already edits it (or that the thread already links): record
        the comment on the branch and post the reply with the branch link in its thread, as `by`.
        Returns (branch, how, reply); how = "joined" | "new" (see `ai_branch`)."""
        from .comments import FOLDER_OF  # comments.py loads this module on first use
        _, thread, root = comments.thread(comment_id)
        kind, card, line = comments.split(root["target"])
        if kind not in FOLDER_OF:
            raise ValueError(f"comment {comment_id} is on {root['target']}: open a branch from a comment on a "
                             "spec, rule or word (on a branch, work in that branch)")
        folder = FOLDER_OF[kind]
        linked = [b for c in thread if (b := self.branches.get(c.get("branch", ""))) is not None and b.open]
        if linked:
            branch, how = linked[-1], "joined"
            self.check_open(branch, ai)
        else:
            branch, how = self.ai_branch("", title, by, folder, card, line or "", whole=not line, ai=ai)
            if how == "new" and why:
                branch.why = " ".join(str(why).split())
        if root["id"] not in branch.from_comments:
            branch.from_comments.append(root["id"])
        self.save(branch)
        text = (f"Added this to branch “{branch.title}” (it already edits this)." if how == "joined"
                else f"Opened branch “{branch.title}” for this.")
        reply = comments.add(None, text, by, ai, parent=root["id"], branch=branch.id)
        return branch, how, reply

    # --- main ---

    def cards(self, folder):
        if folder not in CARD_FOLDERS:
            raise ValueError(f"folder must be one of {', '.join(CARD_FOLDERS)}")
        return self.page.store(folder)

    def main_line(self, folder, card_id, line_id):
        cards = self.cards(folder)
        card = cards.lines_card(card_id)
        return card, cards.line(card, line_id)

    def main_words(self, folder, card_id, line_id, why=False):
        cards = self.cards(folder)
        card = cards.cards.get(card_id)
        if card is None:
            return None
        if not line_id:
            return (card.title, card.text) if why else card.title
        line = next((l for l in card.lines if l.id == line_id), None)
        return line_words(line) if line else None

    def code_fp(self, folder, line):
        """The line's code fingerprints now: what the Built check compares against later."""
        cards = self.cards(folder)
        return {t: fp for t in line.links
                if (key := cards.target_key(t)) and (fp := cards.graph.fingerprints.get(key))}

    def clashes(self):
        return branch_clashes(self.branches.values(), self.main_words)

    # --- writing ---

    def check_open(self, branch, ai):
        if not branch.open:
            raise ValueError(f"branch {branch.id} is {branch.state}: nothing changes on it any more")
        if ai and branch.state != "draft":
            raise ValueError(f"branch {branch.id} is {branch.state}: an AI adds edits only to a Draft "
                             "branch (start a new one)")

    def create(self, title, why="", by=HUMAN_AUTHOR, ai=False):
        """A new Draft branch (an AI may start one; it stays a draft until a person marks it Ready)."""
        title = " ".join(str(title or "").split())
        if not title:
            raise ValueError("a branch needs a title")
        branch_id = free_id(slug(title, "branch"), set(self.branches) | set(self.broken))
        branch = Branch(branch_id, title, " ".join(str(why or "").split()), by, ai, created=self.clock())
        self.save(branch)
        return branch

    def update(self, branch_id, title=None, why=None, code=None, ai=False):
        """Rename, re-explain or link code (`code`: {worktree?, branch?}; linking code to a
        Ready branch makes it Building)."""
        branch = self.get(branch_id)
        self.check_open(branch, ai and (title is not None or why is not None))
        if title is not None:
            title = " ".join(str(title).split())
            if not title:
                raise ValueError("a branch needs a title")
            branch.title = title
        if why is not None:
            branch.why = " ".join(str(why).split())
        if code is not None:
            if not isinstance(code, dict) or set(code) - {"worktree", "branch", "start"}:
                raise ValueError("code must be {worktree?, branch?}")
            old_name = self.code_branch_name(branch)
            branch.code = {k: str(v).strip() for k, v in code.items() if str(v or "").strip()}
            name = self.code_branch_name(branch)
            if name != old_name or "start" not in branch.code:  # a newly linked code branch: note where it started
                branch.code.pop("start", None)
                start = git_start_commit(self.page.app.root, name) if name else ""
                if start:
                    branch.code["start"] = start
            if branch.code and branch.state == "ready":
                branch.state = "building"
        self.save(branch)
        return branch

    def add_edit(self, branch_id, kind, by=HUMAN_AUTHOR, ai=False, folder="specs", card="",
                 line="", after="", links=None, after_line="", title="", text="", parent="", why=""):
        """Add one edit (KINDS) to an open branch. A change or remove of a line the branch already
        touches replaces that edit. Returns the edit."""
        branch = self.get(branch_id)
        self.check_open(branch, ai)
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        cards = self.cards(folder)
        edit = Edit(next_edit_id(branch.edits), kind, folder, card, by=by, ai=ai,
                    why=" ".join(str(why or "").split()))
        links = cards.clean_links(list(links or []))
        if kind in LINE_KINDS:
            main_card, main = self.main_line(folder, card, line)
            if kind == "build" and not main.approved:
                raise ValueError(f"line {line} is not approved yet: approve it on main before building it")
            edit.line, edit.before, edit.fp = main.id, line_words(main), self.code_fp(folder, main)
            if kind == "change":
                edit.after = " ".join(check_text(*split_kw(after)))
                if edit.after == edit.before and not links:
                    raise ValueError("the new words are the same as main's")
                edit.links = links
            old = next((e for e in branch.edits if e.kind in LINE_KINDS and (e.folder, e.card, e.line)
                        == (folder, card, line)), None)
            if old is not None:
                if ai and not old.ai:
                    raise ValueError(f"a person wrote edit {old.id} on this line: an AI cannot replace it")
                edit.id = old.id
                branch.edits[branch.edits.index(old)] = edit
                self.save(branch)
                return edit
        elif kind == "add":
            edit.after, edit.links = " ".join(check_text(*split_kw(after))), links
            edit.card = card
            new_card = self.new_card_edit(branch, folder, card)
            if folder == "glossary":
                raise ValueError("a glossary word has no lines")
            if new_card is None:
                main_card = cards.lines_card(card)
                if after_line:
                    cards.line(main_card, after_line)
            elif after_line:
                raise ValueError("a new card's lines go in order: no --after")
            edit.after_line = after_line
        elif kind == "new-card":
            edit.title = " ".join(str(title or "").split())
            if not edit.title:
                raise ValueError(f"a new {folder[:-1] if folder != 'glossary' else 'word'} needs a title")
            taken = set(cards.cards) | set(cards.broken) | {e.card for b in self.branches.values()
                                                            for e in b.edits if e.kind == "new-card" and e.folder == folder}
            edit.card = free_id(slug(edit.title, cards.kind.name), taken)
            edit.text = " ".join(str(text or "").split())
            edit.links = links if folder != "glossary" else []
            if parent:
                if folder != "specs":
                    raise ValueError("only a spec has a parent")
                if parent not in cards.cards and self.new_card_edit(branch, folder, parent) is None:
                    raise ValueError(f"no spec {parent} to be the parent")
                edit.parent = parent
        elif kind == "remove-card":
            edit.card, edit.title = card, cards.get(card).title
            if any(e.kind == "remove-card" and (e.folder, e.card) == (folder, card) for e in branch.edits):
                raise ValueError(f"this branch already removes {folder}/{card}")
        elif kind == "change-card":
            main = cards.get(card)
            edit.card, edit.before, edit.before_text = card, main.title, main.text
            self.card_words(edit, title or None, text if text not in (None, "") else None)
            old = next((e for e in branch.edits if e.kind == "change-card" and (e.folder, e.card) == (folder, card)), None)
            if old is not None:  # one title-and-why edit per card: the new one replaces it
                if ai and not old.ai:
                    raise ValueError(f"a person wrote edit {old.id} on this card: an AI cannot replace it")
                edit.id = old.id
                branch.edits[branch.edits.index(old)] = edit
                self.save(branch)
                return edit
        branch.edits.append(edit)
        self.save(branch)
        return edit

    def build_edits(self, branch_id, folder, card, by=HUMAN_AUTHOR, ai=False, under=True):
        """"Build" every approved line of a card that is not built yet (and of its sub-specs with
        `under`): one build edit each; lines the branch already touches are skipped."""
        cards = self.cards(folder)
        top = cards.lines_card(card)
        targets = [top, *(cards.descendants(card) if under and folder == "specs" else [])]
        branch = self.get(branch_id)
        touched = {(e.folder, e.card, e.line) for e in branch.edits}
        made = []
        for each in targets:
            for line in each.lines:
                state, _ = cards.reality(line, self.page.tests_index)
                if line.approved and state in ("none", "planned") and (folder, each.id, line.id) not in touched:
                    made.append(self.add_edit(branch_id, "build", by, ai, folder, each.id, line.id))
        if not made:
            raise ValueError(f"nothing to build in {folder}/{card}: every approved line is built "
                             "(or already in this branch)")
        return made

    @staticmethod
    def card_words(edit, title=None, text=None):
        """Set a change-card edit's new title and why (None = keep main's); refused when nothing changes."""
        edit.title = " ".join(str(title).split()) if title is not None else edit.title or edit.before
        edit.text = " ".join(str(text).split()) if text is not None else edit.text or edit.before_text
        if not edit.title:
            raise ValueError("a title cannot be empty")
        if (edit.title, edit.text) == (edit.before, edit.before_text):
            raise ValueError("the new title and why are the same as main's")

    def new_card_edit(self, branch, folder, card):
        return next((e for e in branch.edits if e.kind == "new-card" and (e.folder, e.card) == (folder, card)), None)

    def edit_of(self, branch, edit_id):
        for edit in branch.edits:
            if edit.id == edit_id:
                return edit
        raise KeyError(f"no edit {edit_id} in branch {branch.id}")

    def change_edit(self, branch_id, edit_id, by=HUMAN_AUTHOR, ai=False, after=None, links=None,
                    title=None, text=None):
        """Reword an add / change edit (or a new card's title and text). An AI rewords only its
        own drafts; a person's rewording makes the edit theirs (approved)."""
        branch = self.get(branch_id)
        self.check_open(branch, ai)
        edit = self.edit_of(branch, edit_id)
        if ai and not edit.ai:
            raise ValueError(f"a person wrote or approved edit {edit_id}: an AI cannot change it")
        if after is not None:
            if edit.kind not in ("add", "change"):
                raise ValueError(f"a {edit.kind} edit has no new words")
            edit.after = " ".join(check_text(*split_kw(after)))
        if links is not None:
            edit.links = self.cards(edit.folder).clean_links(links)
        if (title is not None or text is not None) and edit.kind == "change-card":
            self.card_words(edit, title, text)
        elif title is not None or text is not None:
            if edit.kind != "new-card":
                raise ValueError("only a new card or a change-card edit has a title and text here")
            edit.title = " ".join(str(title).split()) if title is not None else edit.title
            edit.text = " ".join(str(text).split()) if text is not None else edit.text
        if not ai:
            edit.by, edit.ai = by, False
        self.save(branch)
        return edit

    def approve_edit(self, branch_id, edit_id, by):
        """A person approves an AI's edit: it stays in the branch, now theirs to merge."""
        branch = self.get(branch_id)
        self.check_open(branch, False)
        edit = self.edit_of(branch, edit_id)
        edit.ai = False
        self.save(branch)
        return edit

    def drop_edit(self, branch_id, edit_id, ai=False):
        """Take an edit out of the branch (an AI: only its own draft edits). Adds on a new card
        go with it."""
        branch = self.get(branch_id)
        self.check_open(branch, ai)
        edit = self.edit_of(branch, edit_id)
        if ai and not edit.ai:
            raise ValueError(f"a person wrote or approved edit {edit_id}: an AI cannot drop it")
        gone = {edit.id}
        if edit.kind == "new-card":
            gone |= {e.id for e in branch.edits if e.kind in ("add", "new-card") and e.folder == edit.folder
                     and (e.card == edit.card and e.kind == "add" or e.parent == edit.card)}
        branch.edits = [e for e in branch.edits if e.id not in gone]
        self.save(branch)
        return sorted(gone)

    def rebase(self, branch_id, edit_id=None):
        """A person re-checked an edit against main as it is now: its base becomes main's words
        (a line that is gone cannot be rebased: drop the edit)."""
        branch = self.get(branch_id)
        self.check_open(branch, False)
        for edit in branch.edits if edit_id is None else [self.edit_of(branch, edit_id)]:
            if edit.kind == "change-card":
                edit.before, edit.before_text = self.main_words(edit.folder, edit.card, "", why=True) \
                    or (edit.before, edit.before_text)
            if edit.kind not in LINE_KINDS:
                continue
            now = self.main_words(edit.folder, edit.card, edit.line)
            if now is None:
                raise ValueError(f"line {edit.line} of {edit.card} is gone from main: drop edit {edit.id}")
            edit.before = now
            edit.fp = self.code_fp(edit.folder, self.main_line(edit.folder, edit.card, edit.line)[1])
        self.save(branch)
        return branch

    def approve_edits(self, branch_id, by):
        """A person approves every AI edit of a branch at once (the branch's Approve all).
        Returns the approved edit ids."""
        branch = self.get(branch_id)
        self.check_open(branch, False)
        done = [e.id for e in branch.edits if e.ai]
        for edit in branch.edits:
            edit.ai = False
        self.save(branch)
        return done

    # --- an AI's spec changes (DESIGN 7h): every one is a draft edit in a Draft branch ---

    def branch_for(self, folder, card, line="", whole=False, words=False):
        """The open branch that already edits this line (or, `whole`, anything in this card;
        `words`, the card's title and why or the whole card; else only a new or removed card), so
        a new edit joins it and never clashes; None if none."""
        key = (folder, card, line) if line else (folder, card, CARD_WORDS) if words else (folder, card)
        for branch in self.ordered():
            if branch.open and any(keys_meet(key, touched) if line or whole or words else touched == key
                                   for edit in branch.edits for touched in touch_keys(edit)):
                return branch
        return None

    def ai_branch(self, name, title, by, folder, card, line="", whole=False, words=False, ai=True):
        """The Draft branch an AI's change goes into (`ai=False`: a person's, any open branch):
        the open branch that already edits it, else `name` (a branch id or title; a new branch
        when none has it), else a new branch called `title`. Returns (branch, how): how =
        "joined" | "named" | "new"."""
        found = self.branch_for(folder, card, line, whole, words) if card else None
        if found is not None:
            if ai and found.state != "draft":
                raise ValueError(f"branch {found.id} ({found.state}) already edits this: an AI adds edits only "
                                 "to a Draft branch; ask a person to move it back to Draft (--draft --by NAME)")
            return found, "joined"
        name = " ".join(str(name or "").split())
        if name:
            same = self.branches.get(name) or next((b for b in self.ordered() if b.open
                                                    and b.title.lower() == name.lower()), None)
            if same is not None:
                return same, "named"
            title = name
        return self.create(title, by=by, ai=ai), "new"

    def card_name(self, folder, card):
        """A card's title (or the id of a card only a branch creates), for a new branch's title."""
        found = self.cards(folder).cards.get(card)
        return found.title if found else card

    def ai_edit(self, kind, by, name="", folder="specs", card="", line="", after="", more=(), links=None,
                title="", text="", parent="", why=""):
        """One spec change of an AI as draft edits in a branch (`ai_branch` picks it): add a
        line, change one (`more` words = a split: the extra lines are adds after it), remove a
        line, a new card (it joins the branch that creates its parent), or remove a card.
        Returns (branch, edits, how)."""
        word = {"specs": "spec", "rules": "rule", "glossary": "word"}[folder]
        what = {"add": f"Add a line to {self.card_name(folder, card)}",
                "change": f"{'Split' if more else 'Reword'} {self.card_name(folder, card)} {line}",
                "remove": f"Remove {self.card_name(folder, card)} {line}",
                "new-card": f"New {word} {title}",
                "remove-card": f"Remove {word} {self.card_name(folder, card)}",
                "change-card": f"Reword {word} {self.card_name(folder, card)}"}[kind]
        target = parent if kind == "new-card" else card
        branch, how = self.ai_branch(name, what, by, folder, target, line if kind in LINE_KINDS else "",
                                     whole=kind == "remove-card", words=kind == "change-card")
        try:
            made = [self.add_edit(branch.id, kind, by, True, folder=folder, card=card, line=line, after=after,
                                  links=links, title=title, text=text, parent=parent, why=why)]
            for extra in more:
                made.append(self.add_edit(branch.id, "add", by, True, folder=folder, card=card, after=extra,
                                          links=list(self.main_line(folder, card, line)[1].links),
                                          after_line=line, why=why))
        except (KeyError, ValueError):
            if how == "new":  # nothing went in: no empty branch left behind
                self.store.delete(branch.id)
                del self.branches[branch.id]
            raise
        return branch, made, how

    def ai_drop(self, name, folder, card, line=""):
        """An AI takes back its own edit: on a main line (`line` = its id), an add (`line` = the
        edit id), or a new card (no line). On main an AI deletes nothing. Returns (branch, ids)."""
        candidates = [self.get(name)] if name else [b for b in self.ordered() if b.open]
        hits = [(branch, edit) for branch in candidates for edit in branch.edits
                if edit.folder == folder and edit.card == card
                and ((line and (edit.id == line or edit.kind in LINE_KINDS and edit.line == line))
                     or (not line and edit.kind == "new-card"))]
        if not hits:
            raise ValueError("on main an AI deletes nothing; ask a person with --suggest-remove --why \"reason\" "
                             "(it becomes a remove edit in a branch)")
        if len(hits) > 1:
            raise ValueError(f"{len(hits)} branches edit it ({', '.join(b.id for b, _ in hits)}): name one with --branch")
        branch, edit = hits[0]
        return branch, self.drop_edit(branch.id, edit.id, ai=True)

    def set_state(self, branch_id, state):
        """A person: `ready` (OK it for building), `draft` (back to work) or `closed` (drop it)."""
        branch = self.get(branch_id)
        self.check_open(branch, False)
        if state not in ("ready", "draft", "closed"):
            raise ValueError("state must be ready, draft or closed (merge with merge)")
        if state == "ready" and not branch.edits:
            raise ValueError(f"branch {branch_id} has no edits yet")
        branch.state = state
        if state == "closed":
            branch.closed = self.clock()
        elif state == "ready" and branch.code:
            branch.state = "building"
        self.save(branch)
        return branch

    # --- batches ---

    def make_batch(self, title, branch_ids, code="none", by=HUMAN_AUTHOR):
        """Group Ready branches into a batch (what an agent builds next, in this order). `code`:
        one worktree for the batch, one per branch, or none yet; with code they become Building."""
        title = " ".join(str(title or "").split())
        if not title:
            raise ValueError("a batch needs a name")
        if code not in CODE_MODES:
            raise ValueError(f"code must be one of {', '.join(CODE_MODES)}")
        if not isinstance(branch_ids, list) or not branch_ids:
            raise ValueError("pick at least one branch")
        picked = [self.get(i) for i in branch_ids]
        for branch in picked:
            if branch.state not in ("ready", "building"):
                raise ValueError(f"branch {branch.id} is {branch.state}: only Ready branches go in a batch")
            if branch.batch and branch.batch in self.batches:
                raise ValueError(f"branch {branch.id} is in batch {branch.batch} already")
        batch_id = free_id(slug(title, "batch"), set(self.batches))
        batch = Batch(batch_id, title, [b.id for b in picked], code,
                      batch_id if code == "one" else "", by, self.clock())
        self.batch_store.write(batch_to_item(batch))
        self.batches[batch_id] = batch
        for branch in picked:
            branch.batch = batch_id
            if code != "none":
                branch.code = {**branch.code, "worktree": batch.worktree or branch.id}
                branch.state = "building"
            self.save(branch)
        return batch

    def get_batch(self, batch_id):
        if batch_id not in self.batches:
            raise KeyError(f"no batch {batch_id}")
        return self.batches[batch_id]

    # --- checks and merge ---

    def line_rows(self, branch):
        """(edit, folder, card id, Line) of the lines a branch would leave on main: adds, changes
        and builds (the Built check reads their code)."""
        rows = []
        for edit in branch.edits:
            if edit.kind in ("add", "change"):
                kw, text = split_kw(edit.after)
                links = edit.links
                if edit.kind == "change" and not links:
                    found = self.main_words(edit.folder, edit.card, edit.line)
                    links = self.main_line(edit.folder, edit.card, edit.line)[1].links if found else []
                rows.append((edit, Line(edit.id, kw, text, edit.by, links=list(links))))
            elif edit.kind == "build" and self.main_words(edit.folder, edit.card, edit.line) is not None:
                rows.append((edit, self.main_line(edit.folder, edit.card, edit.line)[1]))
        return rows

    def code_branch_name(self, branch):
        """The git branch that builds this spec branch: the linked name, else the one checked out
        at the linked worktree path ("" when none is linked)."""
        name = branch.code.get("branch", "")
        folder = Path(branch.code.get("worktree", "")) if branch.code.get("worktree") else None
        if not name and folder and folder.is_dir():
            name = worktrees.branch_of(folder) or ""
        return name

    def code_merged_how(self, branch):
        """"marked" (an AI or person said so), "detected" (the code branch's tip is in main's
        history, read from git without a checkout) or "" (not merged, or no code)."""
        if branch.code_merged:
            return "marked"
        name = self.code_branch_name(branch)
        return "detected" if name and git_in_history(self.page.app.root, name, start=branch.code.get("start", "")) else ""

    def set_code_merged(self, branch_id, by):
        """Mark that the linked code is merged into main (an AI may; it records who and when)."""
        branch = self.get(branch_id)
        self.check_open(branch, False)
        branch.code_merged, branch.code_merged_by = self.clock(), by
        self.save(branch)
        return branch

    def warnings(self, branch, checks=None):
        """What is not done yet, in plain words (the merge asks before going on when any). Code
        merged into main (marked or detected) skips the whole question: none."""
        checks = self.checks(branch) if checks is None else checks
        if any(c["key"] == "main" and c["ok"] for c in checks):
            return []
        return [c["warn"] for c in checks if not c["ok"] and c.get("warn")]

    def checks(self, branch, clashes=None):
        """The "Ready to merge?" list: [{key, ok, text, blocking}]. Only a clash (or nothing to
        merge) blocks; the code checks say whether the branch is Built."""
        clashes = self.clashes() if clashes is None else clashes
        rows = self.line_rows(branch)
        changed = [e for e in branch.edits if e.kind in ("change", "remove") and e.fp]
        moved = sum(1 for e in changed for t, fp in e.fp.items()
                    if self.code_fp(e.folder, Line("", "", "", "", links=[t])).get(t) != fp)
        linked = [r for r in rows if r[1].links]
        states = [self.cards(e.folder).reality(line, self.page.tests_index) for e, line in rows]
        built = sum(s in ("built", "tested") for s, _ in states)
        tested = sum(s == "tested" for s, _ in states)
        builds = [s for (e, _), (s, _) in zip(rows, states) if e.kind == "build"]
        code_parts = sum(len(e.fp) for e in changed)
        found = []
        if changed:
            found.append({"key": "code", "ok": moved > 0 and built == len(rows),
                          "warn": f"{len(rows) - built} {'line isn' if len(rows) - built == 1 else 'lines aren'}'t built yet"
                          if built < len(rows) else "The linked code has not changed yet",
                          "text": f"Code built: {moved} of the {code_parts} linked parts changed since this branch started."})
        elif rows:
            found.append({"key": "code", "ok": built == len(rows),
                          "warn": f"{len(rows) - built} {'line isn' if len(rows) - built == 1 else 'lines aren'}'t built yet",
                          "text": f"Code built: {built} of {len(rows)} lines have built code."})
        if rows:
            found.append({"key": "links", "ok": len(linked) == len(rows),
                          "warn": f"{len(rows) - len(linked)} new or changed {'line has' if len(rows) - len(linked) == 1 else 'lines have'} no code links yet",
                          "text": "Every new line has code links." if len(linked) == len(rows)
                          else f"{len(rows) - len(linked)} new or changed lines have no code links yet."})
            found.append({"key": "tests", "ok": tested == len(rows),
                          "warn": f"{len(rows) - tested} {'line has' if len(rows) - tested == 1 else 'lines have'} no passing test yet",
                          "text": f"Tests: {tested} of {len(rows)} lines are tested."
                          + (f" {sum(s == 'tested' for s in builds)} of {len(builds)} lines to build." if builds else "")})
        merged = self.code_merged_how(branch)
        name = self.code_branch_name(branch)
        found.append({"key": "main", "ok": bool(merged), "how": merged,
                      "warn": f"The code branch {name} isn't merged into main yet" if name
                      else "No code branch is linked, and none is marked as merged into main",
                      "text": ("The code is merged into main"
                               + (f" (marked by {branch.code_merged_by})" if merged == "marked" else " (found in main's history)")
                               if merged else f"The code branch {name} is not merged into main yet." if name
                               else "No code is linked or marked as merged into main yet.")})
        found.append({"key": "ready", "ok": branch.state != "draft", "warn": "Not marked Ready",
                      "text": "Marked Ready." if branch.state != "draft" else "Not marked Ready (only a warning)."})
        mine = clashes.get(branch.id, [])
        found.append({"key": "clash", "ok": not mine, "blocking": True,
                      "text": "No clash with main or another branch." if not mine
                      else f"{len(mine)} clash{'es' if len(mine) > 1 else ''}: {mine[0]['why']}"})
        drafts = sum(e.ai for e in branch.edits)
        found.append({"key": "approve", "ok": False, "person": True,
                      "text": "You approve the edits." + (f" {drafts} {'is an AI draft' if drafts == 1 else 'are AI drafts'}; "
                                                          f"merging approves {'it' if drafts == 1 else 'them'}." if drafts else "")})
        if not branch.edits:
            found.insert(0, {"key": "empty", "ok": False, "blocking": True, "text": "No edits yet."})
        return found

    def shown_state(self, branch, checks=None):
        """The state as the page shows it: Building turns Built when every code check passes."""
        if branch.state != "building":
            return branch.state
        checks = self.checks(branch) if checks is None else checks
        code = [c for c in checks if c["key"] in ("code", "links", "tests", "clash")]
        return "built" if code and all(c["ok"] for c in code) else "building"

    def merge(self, branch_id, by, confirm=False, asked_in=""):
        """A person approves and merges: every edit becomes approved specs on main (through the
        cards' line operations), then the branch is archived as merged. Refused on a clash;
        with open items (`warnings`) it raises NeedsConfirm unless `confirm` is true. An AI merges
        only when a person told it to: `asked_in` = that person's `want: merge` comment (checked
        by `Comments.merge_asker`), `by` = that person, the approver of every edit; the branch
        records merged_by = the AI, merged_asked = the person."""
        branch = self.get(branch_id)
        self.check_open(branch, False)
        checks = self.checks(branch)
        blocked = [c for c in checks if c.get("blocking") and not c["ok"]]
        if blocked:
            raise ValueError(f"cannot merge {branch_id}: {blocked[0]['text']}")
        warnings = self.warnings(branch, checks)
        if warnings and not confirm:
            raise NeedsConfirm(branch_id, warnings)
        built = self.shown_state(branch, checks) == "built"
        self.check_merge(branch)
        made_cards = {}
        for edit in branch.edits:  # new cards first: lines may go into them
            if edit.kind == "new-card":
                cards = self.cards(edit.folder)
                values = {"title": edit.title, "text": edit.text}
                if edit.parent:
                    values["parent"] = edit.parent
                if edit.links:
                    values["links"] = edit.links
                cards.write(edit.card, values, by)
                made_cards[(edit.folder, edit.card)] = True
        last_after = {}
        for edit in branch.edits:
            cards = self.cards(edit.folder) if edit.kind != "new-card" else None
            if edit.kind == "change":
                self.merge_change(cards, edit, by, built)
            elif edit.kind == "build":
                line = self.main_line(edit.folder, edit.card, edit.line)[1]
                if not line.approved:
                    cards.approve_line(edit.card, edit.line, by)
                cards.line_still_true(edit.card, edit.line)  # the code as built now
            elif edit.kind == "add":
                card = cards.lines_card(edit.card)
                anchor = last_after.get((edit.folder, edit.card, edit.after_line)) or edit.after_line
                position = [l.id for l in card.lines].index(anchor) + 1 if anchor else None
                kw, text = split_kw(edit.after)
                line = cards.add_line(edit.card, kw, text, by=edit.by, ai=edit.ai, links=edit.links,
                                      why=edit.why, position=position)
                if edit.ai:
                    cards.approve_line(edit.card, line.id, by)
                edit.made = line.id
                last_after[(edit.folder, edit.card, edit.after_line)] = line.id
            elif edit.kind == "change-card":
                cards.write(edit.card, {"title": edit.title, "text": edit.text}, edit.by)  # its author, approved by merging
        for edit in branch.edits:  # removals last: adds may sit after a removed line
            if edit.kind == "remove":
                self.cards(edit.folder).delete_line(edit.card, edit.line)
            elif edit.kind == "remove-card":
                self.cards(edit.folder).delete(edit.card)
        branch.state, branch.merged = "merged", self.clock()
        branch.merged_by = AI_AUTHOR if asked_in else by
        branch.merged_ai, branch.merged_asked, branch.merged_asked_in = bool(asked_in), by if asked_in else "", asked_in
        self.save(branch)
        return branch

    def merge_change(self, cards, edit, by, built):
        kw, text = split_kw(edit.after)
        if edit.links:
            cards.edit_line(edit.card, edit.line, by, links=edit.links)
        if edit.ai:  # the AI's words, approved by the person (as a suggestion would be)
            cards.note_line(edit.card, edit.line, suggest=[edit.after])
            cards.approve_line(edit.card, edit.line, by)
        else:
            cards.edit_line(edit.card, edit.line, edit.by, kw=kw, text=text)
        if built:
            cards.line_still_true(edit.card, edit.line)

    def check_merge(self, branch):
        """Every target still exists and no line waits on an open question (nothing written yet)."""
        new = {(e.folder, e.card) for e in branch.edits if e.kind == "new-card"}
        for edit in branch.edits:
            if edit.kind in LINE_KINDS:
                line = self.main_line(edit.folder, edit.card, edit.line)[1]
                if line.open_question:
                    raise ValueError(f"line {edit.line} of {edit.card} has an open question on main: answer it first")
            elif edit.kind == "add" and (edit.folder, edit.card) not in new:
                card = self.cards(edit.folder).lines_card(edit.card)
                if edit.after_line and edit.after_line not in [l.id for l in card.lines]:
                    raise ValueError(f"edit {edit.id}: line {edit.after_line} is gone from {edit.card}")
            elif edit.kind in ("remove-card", "change-card"):
                self.cards(edit.folder).get(edit.card)

    # --- JSON for the page ---

    def edit_json(self, edit, clash_rows):
        clash = [c for c in clash_rows if c["edit"] == edit.id]
        return {"id": edit.id, "kind": edit.kind, "folder": edit.folder, "card": edit.card,
                "line": edit.line, "after_line": edit.after_line, "before": edit.before,
                "before_text": edit.before_text, "after": edit.after, "links": edit.links, "title": edit.title, "text": edit.text,
                "parent": edit.parent, "made": edit.made, "by": edit.by, "ai": edit.ai, "why": edit.why,
                "card_title": self.card_title(edit), "clash": clash}

    def card_title(self, edit):
        if edit.kind == "new-card":
            return edit.title
        cards = self.cards(edit.folder)
        return cards.cards[edit.card].title if edit.card in cards.cards else edit.card

    def counts(self, branch):
        """{changed, removed, added, build, new, gone, specs}: what the branch's rows say."""
        names = {"change": "changed", "remove": "removed", "add": "added", "build": "build",
                 "new-card": "new", "remove-card": "gone", "change-card": "changed"}
        found = {v: 0 for v in names.values()}
        for edit in branch.edits:
            found[names[edit.kind]] += 1
        found["cards"] = len({(e.folder, e.card) for e in branch.edits})
        return found

    def summary_json(self, branch, clashes):
        checks = self.checks(branch, clashes) if branch.open else []
        return {"id": branch.id, "title": branch.title, "why": branch.why, "by": branch.by,
                "ai": branch.ai, "state": branch.state,
                "shown": self.shown_state(branch, checks) if branch.open else branch.state,
                "created": branch.created, "merged": branch.merged, "merged_by": branch.merged_by,
                "merged_ai": branch.merged_ai, "merged_asked": branch.merged_asked,
                "merged_asked_in": branch.merged_asked_in, "from_comments": branch.from_comments,
                "closed": branch.closed,
                "code_merged": next((c["how"] for c in checks if c["key"] == "main"), ""),
                "code_merged_by": branch.code_merged_by, "code_merged_at": branch.code_merged,
                "warnings": self.warnings(branch, checks) if branch.open else [],
                "batch": branch.batch, "batch_title": self.batches[branch.batch].title if branch.batch in self.batches else "",
                "code": branch.code, "edits": len(branch.edits), "counts": self.counts(branch),
                "cards": list(dict.fromkeys(("Glossary" if e.folder == "glossary" else self.card_title(e))
                                            for e in branch.edits)),
                "ai_edits": sum(e.ai for e in branch.edits),
                "clashes": [{"with": c["with"], "title": self.branches[c["with"]].title if c["with"] in self.branches else "main",
                             "why": c["why"], "edit": c["edit"]} for c in clashes.get(branch.id, [])],
                "open": branch.open}

    def list_json(self):
        clashes = self.clashes()
        return {"branches": [self.summary_json(b, clashes) for b in self.ordered()],
                "batches": [{"id": b.id, "title": b.title, "branches": b.branches, "code": b.code,
                             "worktree": b.worktree, "by": b.by, "created": b.created}
                            for b in sorted(self.batches.values(), key=lambda b: b.created)],
                "problems": [{"id": i, "problem": p} for i, p in sorted(self.broken.items())],
                "states": STATE_WORDS, "kinds": list(KINDS)}

    def branch_json(self, branch_id):
        branch = self.get(branch_id)
        clashes = self.clashes()
        checks = self.checks(branch, clashes) if branch.open else []
        return {**self.summary_json(branch, clashes), "checks": checks,
                "edit_list": [self.edit_json(e, clashes.get(branch.id, [])) for e in branch.edits]}

    # --- the Specs tab: main with pending flags, or a branch's view ---

    def pending_on_main(self, page_json):
        """Main's page with each line's (and card's) open-branch edits: `pending` [{branch, title,
        kind}] and `clash` (two branches touch it, or one is out of date)."""
        clashes = self.clashes()
        touched = {}
        for branch in self.branches.values():
            if not branch.open:
                continue
            for edit in branch.edits:
                for key in touch_keys(edit):
                    touched.setdefault(key, []).append({"branch": branch.id, "title": branch.title,
                                                        "kind": edit.kind, "edit": edit.id,
                                                        "clash": any(c["edit"] == edit.id for c in clashes.get(branch.id, []))})
        for node in walk(page_json["tree"], page_json["rules"]):
            node["pending"] = touched.get((node["folder"], node["id"]), []) \
                + touched.get((node["folder"], node["id"], CARD_WORDS), [])
            for line in node["lines"]:
                line["pending"] = touched.get((line["folder"], line["card"], line["id"]), [])
                line["clash"] = any(p["clash"] for p in line["pending"]) or len(line["pending"]) > 1
        for term in page_json["glossary"]:
            term["pending"] = touched.get(("glossary", term["id"]), []) + touched.get(("glossary", term["id"], CARD_WORDS), [])
        page_json["ai_edits"] = sum(e.ai for b in self.branches.values() if b.open for e in b.edits)
        page_json["pending_lines"] = sum(bool(l["pending"]) for n in walk(page_json["tree"], page_json["rules"])
                                         for l in n["lines"])
        page_json["open_branches"] = sum(b.open for b in self.branches.values())
        return page_json

    def branch_view(self, page_json, branch_id):
        """Main + one branch's edits = the branch view: each touched line gets diff rows in place
        (`diff`: before / after (a change), removed, added, build), new cards appear (`diff`:
        added), removed cards are marked; `edits` counts per card; `others` = other branches on
        the same line. Line rows come from SpecPage.line_json, so flags and issues stay one rule."""
        branch = self.get(branch_id)
        self.pending_on_main(page_json)
        clash_rows = self.clashes().get(branch.id, [])
        page = self.page
        by_line = {(e.folder, e.card, e.line): e for e in branch.edits if e.kind in LINE_KINDS}
        adds = {}
        for edit in branch.edits:
            if edit.kind == "add":
                adds.setdefault((edit.folder, edit.card), []).append(edit)
        rewords = {(e.folder, e.card): e for e in branch.edits if e.kind == "change-card"}

        def row(edit, kw_text, diff, approved_ai=None):
            kw, text = split_kw(kw_text)
            cards = self.cards(edit.folder)
            links = edit.links
            if edit.kind == "change" and not links:
                links = self.main_line(edit.folder, edit.card, edit.line)[1].links \
                    if self.main_words(edit.folder, edit.card, edit.line) else []
            line = Line(edit.id, kw, text, edit.by, ai=edit.ai if approved_ai is None else approved_ai, links=list(links))
            card = cards.cards.get(edit.card)
            data = page.line_json(cards, card or ghost_card(edit), line)
            data.update(card=edit.card, diff=diff, edit=edit.id, edit_ai=edit.ai,
                        clash=any(c["edit"] == edit.id for c in clash_rows), pending=[])
            return data

        def mark(node):
            rows, count = [], 0
            for line in node["lines"]:
                edit = by_line.get((line["folder"], line["card"], line["id"]))
                line["others"] = [p for p in line.get("pending", []) if p["branch"] != branch.id]
                if edit is None:
                    line["diff"] = ""
                    rows.append(line)
                else:
                    count += 1
                    line.update(diff={"change": "before", "remove": "removed", "build": "build"}[edit.kind],
                                edit=edit.id, edit_ai=edit.ai, clash=any(c["edit"] == edit.id for c in clash_rows))
                    rows.append(line)
                    if edit.kind == "change":
                        rows.append({**row(edit, edit.after, "after"), "others": line["others"]})
                for add in adds.get((node["folder"], node["id"]), []):
                    if add.after_line == line["id"]:
                        rows.append(row(add, add.after, "added"))
                        count += 1
            for add in adds.get((node["folder"], node["id"]), []):
                if not add.after_line or add.after_line not in [l["id"] for l in node["lines"]]:
                    rows.append(row(add, add.after, "added"))
                    count += 1
            node["lines"] = rows
            node["diff"] = "removed" if any(e.kind == "remove-card" and (e.folder, e.card) == (node["folder"], node["id"])
                                            for e in branch.edits) else node.get("diff", "")
            reword = rewords.get((node["folder"], node["id"]))
            if reword is not None:
                node["reword"] = reword_json(reword)
            node["edits"] = count + (node["diff"] == "removed") + (reword is not None)
            for child in node.get("children", []):
                mark(child)

        for edit in branch.edits:  # new cards: placed under their parent (or at the top)
            if edit.kind != "new-card" or edit.folder == "glossary":
                continue
            node = new_node(edit)
            parent = next((n for n in walk(page_json["tree"], []) if n["id"] == edit.parent), None) \
                if edit.parent else None
            if parent is not None:
                parent["children"].append(node)
            elif edit.parent:
                continue  # its parent is another new card: added below with it
            else:
                page_json["tree" if edit.folder == "specs" else "rules"].append(node)
        for edit in branch.edits:  # new cards inside new cards
            if edit.kind == "new-card" and edit.parent and not any(n["id"] == edit.card for n in walk(page_json["tree"], [])):
                parent = next((n for n in walk(page_json["tree"], []) if n["id"] == edit.parent), None)
                (parent["children"] if parent else page_json["tree"]).append(new_node(edit))
        for node in [*page_json["tree"], *page_json["rules"]]:
            mark(node)
        for term in page_json["glossary"]:
            term["diff"] = "removed" if any(e.kind == "remove-card" and e.folder == "glossary" and e.card == term["id"]
                                            for e in branch.edits) else ""
            if ("glossary", term["id"]) in rewords:
                term["reword"] = reword_json(rewords[("glossary", term["id"])])
        for edit in branch.edits:
            if edit.kind == "new-card" and edit.folder == "glossary":
                page_json["glossary"].append({"id": edit.card, "kind": "term", "folder": "glossary",
                                              "title": edit.title, "text": edit.text, "by": edit.by,
                                              "ai": edit.ai, "remove": "", "diff": "added", "edit": edit.id,
                                              "pending": []})
        quick = [{"group": "quick", "folder": e.folder, "card": e.card, "line": e.line or None, "edit": e.id,
                  "title": e.after or e.title or e.before, "kw": None, "reason": f"AI draft: {e.kind}",
                  "path": [self.card_title(e)]} for e in branch.edits if e.ai]
        crit = [i for i in page_json["queue"] if i["group"] == "crit"]
        page_json["queue"] = [*crit, *quick, *(i for i in page_json["queue"] if i["group"] != "crit")]
        page_json["ai_edits"] = len(quick)  # this branch's drafts wait for you
        page_json["branch"] = self.branch_json(branch_id)
        return page_json


def reword_json(edit):
    """A change-card edit as the branch view shows it on its card: before -> after title and why."""
    return {"edit": edit.id, "ai": edit.ai, "by": edit.by, "before": edit.before, "before_text": edit.before_text,
            "title": edit.title, "text": edit.text}


def ghost_card(edit):
    """A stand-in card for a line of a card that only the branch creates."""
    from .cards import Card
    return Card(edit.card, edit.card)


def new_node(edit):
    """A page node for a card the branch creates (its lines are the branch's adds)."""
    return {"id": edit.card, "kind": "spec" if edit.folder == "specs" else "rule", "folder": edit.folder,
            "title": edit.title, "text": edit.text, "by": edit.by, "ai": edit.ai, "remove": "",
            "ai_fields": [], "importance": None, "priority": None, "path": [edit.title], "lines": [],
            "issues": [], "children": [], "severity": "ok", "diff": "added", "edit": edit.id, "pending": [],
            "rollup": {"crit": 0, "need": 0, "warn": 0, "lines": 0, "tested": 0, "built": 0}}


def walk(*lists):
    for nodes in lists:
        for node in nodes:
            yield node
            yield from walk(node.get("children", []))


def open_branches(app, page):
    return SpecBranches(app.data, page)


# --- the one-time move of old AI drafts off main (DESIGN 7h, user 2026-11-28) ---

MOVED_TITLE = "AI drafts (moved)"


def asked_why(line):
    """A moving line's reason, with its open question carried along (its line leaves main)."""
    question = f"Question: {line.ask}" + (f" Answer: {line.answer}" if line.answer else "") if line.ask else ""
    return " ".join(p for p in (line.why, question) if p)


def moving_cards(cards):
    """Ids of cards that leave main whole: every field and line still an AI draft, and every
    card under them too (a person's sub-spec keeps its parent on main)."""
    untouched = {c.id for c in cards.cards.values() if c.ai and cards.ai_draft_only(c)}
    return {i for i in untouched if all(d.id in untouched for d in cards.descendants(i))}


def plan_ai_drafts(branches):
    """(edits, kept) for `move_ai_drafts`, nothing written: the edits in tree order, and the
    cards that keep AI draft fields on main (a person touched them: approve or edit them there)."""
    edits, kept = [], []

    def add(kind, folder, card, by, **fields):
        edits.append(Edit(f"e{len(edits) + 1}", kind, folder, card, by=by, ai=True, **fields))

    for folder in CARD_FOLDERS:
        cards = branches.cards(folder)
        moving = moving_cards(cards)
        for card in sorted(cards.cards.values(), key=cards.tree_key):
            if card.id in moving:
                add("new-card", folder, card.id, card.by, title=card.title, text=card.text,
                    parent=card.parent or "", links=list(card.links))
                for line in card.lines:
                    for words in [] if line.remove else line.suggest or [line_words(line)]:
                        add("add", folder, card.id, line.by, after=words, links=list(line.links), why=asked_why(line))
                continue
            if card.ai:
                kept.append(f"{folder}/{card.id}")
            if card.remove:
                add("remove-card", folder, card.id, AI_AUTHOR, title=card.title, why=card.remove)
            anchor = ""
            for line in card.lines:
                if line.ai:  # an AI draft it asked to remove just goes
                    for words in [] if line.remove else line.suggest or [line_words(line)]:
                        add("add", folder, card.id, line.by, after=words, links=list(line.links),
                            after_line=anchor, why=asked_why(line))
                    continue
                base = {"line": line.id, "before": line_words(line), "fp": branches.code_fp(folder, line), "why": line.why}
                if line.suggest:
                    add("change", folder, card.id, AI_AUTHOR, after=line.suggest[0], **base)
                    for words in line.suggest[1:]:
                        add("add", folder, card.id, AI_AUTHOR, after=words, links=list(line.links),
                            after_line=line.id, why=line.why)
                elif line.remove:
                    add("remove", folder, card.id, AI_AUTHOR, **base)
                anchor = line.id
    return edits, kept


def backup_specs(data_dir, clock=datetime.datetime.now):
    """Copy the data folder's specs/, rules/ and glossary/ into one dated folder next to them."""
    import shutil
    target = Path(data_dir) / f"specs-backup-{clock():%Y-%m-%d-%H%M%S}"
    for folder in CARD_FOLDERS:
        if (Path(data_dir) / folder).is_dir():
            shutil.copytree(Path(data_dir) / folder, target / folder)
    return target


def move_ai_drafts(branches, data_dir):
    """Move every AI draft still on main into one Draft branch "AI drafts (moved)": AI lines
    become adds, suggestions changes (a split adds the extra lines), removal requests removes,
    untouched AI cards new cards (with their lines). Open questions stay on main, or ride in
    the edit's why when their line moves. Backs up specs/, rules/, glossary/ first. A second
    run finds nothing. Returns {branch, edits, backup, kept}."""
    edits, kept = plan_ai_drafts(branches)
    if not edits:
        return {"branch": None, "edits": [], "backup": None, "kept": kept}
    backup = backup_specs(data_dir)
    branch = next((b for b in branches.ordered() if b.state == "draft" and b.title == MOVED_TITLE), None) \
        or branches.create(MOVED_TITLE, "AI drafts that were on main before every AI change went through a branch",
                           AI_AUTHOR, ai=True)
    for edit in edits:
        edit.id = next_edit_id(branch.edits)
        branch.edits.append(edit)
    branches.save(branch)
    for folder in CARD_FOLDERS:  # then main forgets them
        cards = branches.cards(folder)
        moving = moving_cards(cards)
        for card in sorted((c for c in cards.cards.values() if c.id not in moving), key=cards.tree_key):
            if card.remove or any(l.ai or l.suggest or l.remove for l in card.lines):
                card.remove = ""
                card.lines = [l for l in card.lines if not l.ai]
                for line in card.lines:
                    if line.suggest or line.remove:
                        line.suggest, line.remove, line.why = [], False, ""
                cards.save(card)
        for card_id in sorted(moving, key=lambda i: -len(cards.path(cards.get(i)))):  # deepest first
            cards.delete(card_id)
    return {"branch": branch, "edits": edits, "backup": backup, "kept": kept}
