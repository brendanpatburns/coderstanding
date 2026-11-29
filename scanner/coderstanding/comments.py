"""Comments (docs/DESIGN.md 7d): threads on any item: a tour or a step, a spec, rule or glossary
word (or one of their lines), a spec branch (or one of its edits).

A comment belongs to a target: `<kind>:<id>` (`tour:walk`) or `<kind>:<id>#<part>`
(`tour:walk#s1`, a step key), optionally narrowed to a code line (stored as an offset inside a
class or function, so it follows edits like tour code) or a quoted text snippet. Replies point at
their `parent`; a thread (the first comment and its replies) is resolved or open.

Storage sits next to the item, committed with it: `<data>/<folder>/<id>.comments.jsonl`, one
comment per line, sorted by (thread, time). Every change stamps `changed`, so two people's files
merged by git (the folder's `.gitattributes` asks for `merge=union`) may hold one comment twice:
reading keeps the newest copy. Deleting keeps the line (`deleted`, text gone) for the same reason.
Comments whose target is gone (a deleted step) are listed as lost, never dropped.

Kinds plug in with `add_kind(prefix, folder, owner)` (the owner, or a function that makes it on
first use): the owner answers `comment_exists(rest)`, `comment_anchor(rest)` (the class/function a
line comment is anchored on, or None) and, optionally, `comment_place(rest)` ({title, part, words}:
how listings name the item and its line, step or edit). `app_comments` is the app's one store with
every kind; ids are unique across it, so `--reply ID` finds one comment.

A comment says what it wants: `want` note (the default, not stored) | remove | change (with `to`,
the new words) | merge. An open thread waits for the AI while its last word is a person's, else
for a person (`waits`). `select` is the one filter (area or item, author, open or resolved, AI
rows) behind the CLI's `comments`, the API and the viewer's counts.

A thread can link a spec branch: the reply posted when a branch is opened from a comment carries
`branch: <id>` (set by the tool, never typed). Its resolved state is then read from the branch
(`derive`, never written): resolved once the branch merged, open again (with a note) once it
closed, unless someone resolved or reopened it by hand after that.
"""

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

SUFFIX = ".comments.jsonl"
GITATTRIBUTES = f"*{SUFFIX} merge=union\n"  # appended lines of two people merge without conflicts
PART_SEP = "#"
MAX_TEXT = 20000
WANTS = ("note", "remove", "change", "merge")
AREAS = {"specs": "spec:", "rules": "rule:", "glossary": "term:", "words": "term:",
         "tours": "tour:", "branches": "branch:"}  # `comments <app> specs` = every spec comment
AREA_OF = {"spec": "specs", "rule": "rules", "term": "glossary", "tour": "tours",
           "branch": "branches"}
STATES = ("open", "resolved", "all")
SPEC_KINDS = ("spec", "rule", "term")  # the Specs tab's kinds (`specs --lines` shows their comments)
FOLDER_OF = {"spec": "specs", "rule": "rules", "term": "glossary"}  # their card folders (spec branches)


def now():
    """UTC time to the millisecond: comments made in one second still sort in order."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def stamp(comment):
    """The comment's last change: the newest copy of a comment wins after a merge."""
    return (comment.get("changed") or comment["created"], json.dumps(comment, sort_keys=True))


def utc_stamp(local):
    """A spec branch's local "YYYY-MM-DD HH:MM" time as a comment time (UTC), "" when unreadable."""
    try:
        at = datetime.strptime(str(local), "%Y-%m-%d %H:%M").astimezone(timezone.utc)
    except ValueError:
        return ""
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def matches(target, prefix):
    """`tour:walk` covers itself and its parts (`tour:walk#s1`); `tour:` covers every tour."""
    if not prefix:
        return True
    if prefix.endswith((":", PART_SEP)):
        return target.startswith(prefix)
    return target == prefix or target.startswith(prefix + PART_SEP)


def clean_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("a comment needs text")
    if len(text) > MAX_TEXT:
        raise ValueError(f"a comment has at most {MAX_TEXT} characters")
    return text.strip()


def clean_want(want, to):
    """(want, to) of a new comment: `to` (the new words) only goes with `change`."""
    want = want or "note"
    if want not in WANTS:
        raise ValueError(f"want must be one of {', '.join(WANTS)}")
    if to is not None and (want != "change" or not isinstance(to, str)):
        raise ValueError("to (the new words) goes with want: change")
    return want, " ".join(to.split()) if to else None


def where_prefix(words):
    """The target prefix of a listing's WHERE words: none = every comment; an area (`specs`,
    `rules`, `glossary`/`words`, `tours`, `branches`); an item with an optional line, step or edit
    (`spec pose-snap`, `spec pose-snap l2`, `term grip`, `tour walk step 3`); a target prefix (`spec:pose-snap#l2`);
    or a pasted location ref (`@app spec pose-snap l2`)."""
    words = [w for w in words if w]
    if words and words[0].startswith("@"):
        words = words[1:]
    if not words:
        return ""
    if len(words) == 1 and words[0] in AREAS:
        return AREAS[words[0]]
    if len(words) == 1 and ":" in words[0]:
        return words[0]
    kind = {"word": "term"}.get(words[0], words[0])
    if len(words) == 4 and words[2] in ("step", "edit", "line"):  # `tour walk step 3`
        words = words[:2] + words[3:]
    if kind in AREA_OF and 2 <= len(words) <= 3:
        return f"{kind}:{words[1]}" + (f"{PART_SEP}{words[2]}" if len(words) == 3 else "")
    raise ValueError(f"not an area or item: {' '.join(words)} (use one of "
                     f"{', '.join(AREAS)}, or e.g. `spec <id> [l2]`, `tour <id>`, `spec:<id>#l2`)")


class Comments:
    """Every comment of one app's data folder, by target."""

    def __init__(self, data_dir, locate=None):
        self.data = Path(data_dir)
        self.locate = locate  # at -> (path, first line) of a class or function today, or None
        self.kinds = {}  # prefix -> (folder, owner)

    def add_kind(self, prefix, folder, owner):
        """`owner` answers the hooks; a plain function instead makes it on first use."""
        self.kinds[prefix] = (folder, owner)

    def owner(self, kind):
        folder, owner = self.kinds[kind]
        if not hasattr(owner, "comment_exists"):
            owner = owner()
            self.kinds[kind] = (folder, owner)
        return owner

    # targets and files
    def split(self, target):
        """(kind, item id, part or None) of a target; unknown kinds are refused."""
        kind, sep, rest = str(target).partition(":")
        if not sep or kind not in self.kinds or not rest:
            raise ValueError(f"bad comment target {target!r}: use one of "
                             + ", ".join(f"{k}:<id>[#part]" for k in sorted(self.kinds)))
        item, _, part = rest.partition(PART_SEP)
        if not item or "/" in item or "\\" in item or item.startswith("."):
            raise ValueError(f"bad comment target {target!r}")
        return kind, item, part or None

    def file_of(self, target):
        kind, item, _ = self.split(target)
        return self.data / self.kinds[kind][0] / f"{item}{SUFFIX}"

    def files(self, prefix=""):
        """The files that may hold comments under `prefix`."""
        kind, sep, rest = prefix.partition(":")
        if sep and rest and kind in self.kinds:
            return [self.file_of(prefix)]
        folders = [self.kinds[kind][0]] if kind in self.kinds else [f for f, _ in self.kinds.values()]
        return sorted(p for f in folders for p in (self.data / f).glob(f"*{SUFFIX}"))

    # reading and writing one file
    @staticmethod
    def read_file(path):
        """{id: comment} of one file; a comment seen twice (a merge) keeps its newest copy."""
        found = {}
        if not path.is_file():
            return found
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip() or line.startswith(("<<<<<<<", "=======", ">>>>>>>")):
                continue
            comment = json.loads(line)
            if not isinstance(comment, dict) or not {"id", "target", "by", "created"} <= set(comment):
                raise ValueError(f"{path}:{number}: a comment needs id, target, by and created")
            old = found.get(comment["id"])
            if old is None or stamp(comment) > stamp(old):
                found[comment["id"]] = comment
        return found

    @staticmethod
    def write_file(path, comments):
        path.parent.mkdir(parents=True, exist_ok=True)
        attributes = path.parent / ".gitattributes"
        if not attributes.exists():
            attributes.write_text(GITATTRIBUTES, encoding="utf-8")
        lines = [json.dumps(c, ensure_ascii=False, sort_keys=True) for c in sort_comments(comments)]
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    def all(self, prefix=""):
        """{id: comment} under `prefix`, with each linked thread's resolved state read from its branch."""
        found = {}
        for path in self.files(prefix):
            found.update(self.read_file(path))
        return self.derive({i: c for i, c in found.items() if matches(c["target"], prefix)})

    def branch_info(self, branch_id):
        """The branch owner's view of a linked branch (`comment_branch`), or None."""
        owner = self.owner("branch") if "branch" in self.kinds else None
        return owner.comment_branch(branch_id) if owner is not None and branch_id else None

    def derive(self, comments):
        """Threads that link a branch (a comment with `branch`) read as resolved once it merged and
        open (root `branch_note`) once it closed, unless resolved or reopened by hand after that.
        Roots are copied, never written."""
        linked = {}
        for c in sort_comments(comments.values()):
            if c.get("branch") and not c.get("deleted"):
                linked[thread_root(c, comments)["id"]] = c["branch"]
        for root_id, branch_id in linked.items():
            info = self.branch_info(branch_id)
            if info is None or info["state"] not in ("merged", "closed"):
                continue
            root = dict(comments[root_id])
            at = utc_stamp(info["merged"] or info["closed"])
            by_hand = max((root.get("resolved") or {}).get("at", ""), root.get("reopened", ""))
            if by_hand and by_hand > at:
                continue
            if info["state"] == "merged":
                root["resolved"] = {"by": info["merged_by"], "at": at, "branch": info["id"], "title": info["title"],
                                    "ai": info["merged_ai"], "asked": info["merged_asked"]}
            else:
                root.pop("resolved", None)
                root["branch_note"] = f"Branch “{info['title']}” was closed without merging, so this is open again."
            comments[root_id] = root
        return comments

    def thread(self, comment_id):
        """(file, the thread's comments in order, its first comment) of the thread a comment is in."""
        path, comments, comment = self.find(comment_id)
        root = thread_root(comment, comments)
        return path, [c for c in sort_comments(comments.values()) if thread_root(c, comments) is root], root

    def merge_asker(self, comment_id, branch_id):
        """The person who told the AI to merge `branch_id`: comment `comment_id` must be a person's
        open `want: merge` comment on that branch (or one of its edits), or in a thread that links it."""
        _, thread, root = self.thread(comment_id)
        comment = next(c for c in thread if c["id"] == comment_id)
        on_branch = matches(comment["target"], f"branch:{branch_id}") \
            or any(c.get("branch") == branch_id for c in thread)
        thread_open = not self.derive({c["id"]: c for c in thread})[root["id"]].get("resolved")
        if comment.get("want") != "merge" or comment.get("ai") or comment.get("deleted") or not on_branch \
                or not thread_open:
            raise ValueError(f"comment {comment_id} is not a person's open merge request for branch {branch_id}: "
                             "an AI merges only when a person asked it to (Ask AI to merge, or a comment "
                             "with --want merge on the branch)")
        return comment["by"]

    def ids(self):
        """Every comment id of the app (all kinds): a new id is unique across them."""
        return {i for path in self.files() for i in self.read_file(path)}

    def find(self, comment_id):
        """(file, its comments, the comment) for an id, else KeyError."""
        for path in self.files():
            comments = self.read_file(path)
            if comment_id in comments:
                return path, comments, comments[comment_id]
        raise KeyError(f"no comment {comment_id}")

    # changes
    def add(self, target, text, by, ai=False, parent=None, line=None, quote=None, want=None,
            to=None, branch=None):
        """A new comment (a reply when `parent` is given: it joins the parent's thread and
        target). `line` is today's line number inside the target's code anchor; `want` and `to`
        say what the comment asks for (see the module text); `branch` = the spec branch it links
        (only the tool sets it: `SpecBranches.from_comment`)."""
        text = clean_text(text)
        if parent:
            path, comments, above = self.find(parent)
            target = above["target"]
        else:
            path = self.file_of(target)
            comments = self.read_file(path)
        if not self.exists(target):
            raise ValueError(f"no {target} to comment on")
        want, to = clean_want(want, to)
        time = now()
        comment = {"id": new_id(self.ids() | set(comments)), "target": target, "by": by,
                   "created": time, "changed": time, "text": text}
        if ai:
            comment["ai"] = True
        if want != "note":
            comment["want"] = want
        if to:
            comment["to"] = to
        if branch:
            comment["branch"] = branch
        if parent:
            comment["parent"] = parent
        if line is not None:
            comment["anchor"] = self.anchor_for(target, line)
        if quote:
            if not isinstance(quote, str):
                raise ValueError("quote must be text")
            comment["quote"] = quote.strip()[:500]
        comments[comment["id"]] = comment
        self.write_file(path, comments.values())
        return comment

    def anchor_for(self, target, line):
        """{at, off}: a line number of today as an offset inside the target's anchor."""
        if not isinstance(line, int) or isinstance(line, bool) or line < 1:
            raise ValueError("line must be a line number")
        kind, item, part = self.split(target)
        at = self.owner(kind).comment_anchor(item + (f"{PART_SEP}{part}" if part else ""))
        found = self.locate(at) if at and self.locate else None
        if not found:
            raise ValueError(f"{target} has no code to put a line comment on")
        if line < found[1]:
            raise ValueError(f"line {line} is above {at} (starts at line {found[1]})")
        return {"at": at, "off": line - found[1]}

    def change(self, comment_id, edit):
        """Run edit(comment, comments) on one comment and save; returns the comment."""
        path, comments, comment = self.find(comment_id)
        edit(comment, comments)
        comment["changed"] = now()
        self.write_file(path, comments.values())
        return comment

    def edit(self, comment_id, text, by):
        def edit(comment, _):
            own(comment, by)
            comment["text"], comment["edited"] = clean_text(text), now()
        return self.change(comment_id, edit)

    def resolve(self, comment_id, by, done=True):
        """Resolve (or reopen) the thread the comment is in."""
        path, comments, comment = self.find(comment_id)
        root = thread_root(comment, comments)
        def edit(target, _):
            if done:
                target["resolved"] = {"by": by, "at": now()}
            else:  # `reopened` wins over a linked branch's merge before it (`derive`)
                target.pop("resolved", None)
                target["reopened"] = now()
        return self.change(root["id"], edit)

    def delete(self, comment_id, by):
        def edit(comment, _):
            own(comment, by)
            comment.pop("text", None)
            comment["deleted"] = now()
        return self.change(comment_id, edit)

    # views
    def exists(self, target):
        kind, item, part = self.split(target)
        return bool(self.owner(kind).comment_exists(item + (f"{PART_SEP}{part}" if part else "")))

    def line_of(self, comment):
        """(path, today's line) of a line comment; (None, None) when its anchor is gone."""
        anchor = comment.get("anchor")
        found = self.locate(anchor["at"]) if anchor and self.locate else None
        return (found[0], found[1] + anchor["off"]) if found else (None, None)

    def place(self, target):
        """{title, part, words} of a target from its kind's owner (empty when it has no hook)."""
        kind, item, part = self.split(target)
        owner = self.owner(kind)
        found = owner.comment_place(item + (f"{PART_SEP}{part}" if part else "")) \
            if hasattr(owner, "comment_place") else None
        return {"title": "", "part": part or "", "words": "", **(found or {})}

    def comment_json(self, comment, comments, lost_targets, places=None, waits=None):
        root = thread_root(comment, comments)
        waits = thread_waits(comments) if waits is None else waits
        path, line = self.line_of(comment) if comment.get("anchor") else (None, None)
        places = {} if places is None else places
        if comment["target"] not in places:
            places[comment["target"]] = self.place(comment["target"])
        place = places[comment["target"]]
        kind, item, _ = self.split(comment["target"])
        return {"id": comment["id"], "target": comment["target"], "kind": kind, "item": item,
                "title": place["title"], "part": place["part"], "words": place["words"],
                "want": comment.get("want", "note"), "to": comment.get("to"),
                "waits": waits.get(root["id"]), "by": comment["by"],
                "ai": bool(comment.get("ai")), "created": comment["created"],
                "edited": comment.get("edited"), "text": comment.get("text", ""),
                "parent": comment.get("parent"), "thread": root["id"],
                "anchor": comment.get("anchor"), "path": path, "line": line,
                "line_lost": bool(comment.get("anchor")) and line is None,
                "quote": comment.get("quote"), "resolved": root.get("resolved"),
                "deleted": bool(comment.get("deleted")),
                "lost": comment["target"] in lost_targets,
                "branch": self.branch_info(comment.get("branch")) if comment.get("branch") else None,
                "branch_note": root.get("branch_note", "") if comment is root else ""}

    def list_json(self, prefix="", resolved=True):
        """Every comment under `prefix` in (thread, time) order; deleted comments only while
        they still have replies; resolved threads only with `resolved`."""
        comments = self.all(prefix)
        lost = {c["target"] for c in comments.values() if not self.exists(c["target"])}
        shown = [c for c in sort_comments(comments.values()) if visible(c, comments)
                 and (resolved or not thread_root(c, comments).get("resolved"))]
        places, waits = {}, thread_waits(comments)
        return [self.comment_json(c, comments, lost, places, waits) for c in shown]

    def select(self, where="", by=(), state="open", ai=False, kinds=()):
        """{comments, counts}: whole threads under `where` (a target prefix, see `where_prefix`;
        `kinds`: only these kinds) in (thread, time) order. `by`: threads with a comment by one of these names (any case);
        `state`: open | resolved | all; `ai`: also threads an AI started (its replies always
        show). counts = {open, resolved, for_ai, for_person, by_area: {area: open threads}} of
        what the filters (but `state`) leave."""
        if state not in STATES:
            raise ValueError(f"state must be one of {', '.join(STATES)}")
        names = {n.casefold() for n in by}
        every = self.list_json(where)
        threads = {}
        for c in every:
            threads.setdefault(c["thread"], []).append(c)
        kept = []
        counts = {"open": 0, "resolved": 0, "for_ai": 0, "for_person": 0, "by_area": {}}
        for thread in threads.values():
            root = thread[0]
            if (kinds and root["kind"] not in kinds) or (root["ai"] and not ai) or (names and not any(
                    c["by"].casefold() in names for c in thread if not c["deleted"])):
                continue
            if root["resolved"]:
                counts["resolved"] += 1
            else:
                counts["open"] += 1
                counts["for_ai" if root["waits"] == "ai" else "for_person"] += 1
                area = AREA_OF.get(root["kind"], root["kind"])
                counts["by_area"][area] = counts["by_area"].get(area, 0) + 1
            if state == "all" or (state == "resolved") == bool(root["resolved"]):
                kept += thread
        return {"comments": kept, "counts": counts}

    def open_counts(self, prefix):
        """{target: open threads} under `prefix` (a thread counts on its first comment's target)."""
        counts = {}
        comments = self.all(prefix)
        for c in comments.values():
            if not c.get("parent") and not c.get("resolved") and visible(c, comments):
                counts[c["target"]] = counts.get(c["target"], 0) + 1
        return counts

    def lost(self, prefix=""):
        """{target: comments} of targets that are gone (a deleted step, line or item) in open
        threads (a resolved one has nothing left to do)."""
        counts = {}
        comments = self.all(prefix)
        for c in comments.values():
            if not c.get("deleted") and not thread_root(c, comments).get("resolved") \
                    and not self.exists(c["target"]):
                counts[c["target"]] = counts.get(c["target"], 0) + 1
        return dict(sorted(counts.items()))


def app_comments(data_dir, graph, notes, tours):
    """The app's one comment store: tours (and their steps), specs, rules and glossary words
    (and their lines), spec branches (and their edits). Line comments anchor on the tours' code.
    The card and branch stores load on first use."""
    from .cards import RULE, SPEC, TERM, Cards  # imported here: cards and branches use tours
    from .spec_branches import FOLDER, SpecBranches
    from .tours import COMMENT_KIND, KIND
    store = Comments(data_dir, locate=tours.locate)
    store.add_kind(COMMENT_KIND, KIND, tours)
    for kind in (SPEC, RULE, TERM):
        store.add_kind(kind.name, kind.folder, lambda kind=kind: Cards(kind, data_dir, graph, notes))
    store.add_kind("branch", FOLDER, lambda: SpecBranches(data_dir, None))
    return store


def open_comments(app, graph, notes):
    """The app's one comment store (see `app_comments`), code lines read from its repo."""
    from .tours import open_tours
    return open_tours(app, graph, notes).comments


def thread_waits(comments):
    """{thread id: who the open thread waits for}: `person` when its last live word is an AI's,
    else `ai`; resolved threads are left out. Same millisecond: a reply counts as later."""
    last = {}
    for c in comments.values():
        root = thread_root(c, comments)
        if root.get("resolved") or c.get("deleted"):
            continue
        when = (c["created"], c is not root, c["id"])
        if root["id"] not in last or when > last[root["id"]][0]:
            last[root["id"]] = (when, c)
    return {i: "person" if c.get("ai") else "ai" for i, (_, c) in last.items()}


def new_id(taken):
    while True:
        key = secrets.token_hex(4)
        if key not in taken:
            return key


def own(comment, by):
    if comment["by"] != by:
        raise PermissionError(f"comment {comment['id']} is {comment['by']}'s, not {by}'s")


def thread_root(comment, comments):
    seen = set()
    while comment.get("parent") in comments and comment["id"] not in seen:
        seen.add(comment["id"])
        comment = comments[comment["parent"]]
    return comment


def visible(comment, comments):
    """A deleted comment stays visible (as "deleted") while a live reply hangs under it."""
    if not comment.get("deleted"):
        return True
    return any(c.get("parent") == comment["id"] and visible(c, comments) for c in comments.values())


def sort_comments(comments):
    """(thread, time): each thread's first comment by target and time, its replies after it."""
    comments = list(comments)
    by_id = {c["id"]: c for c in comments}
    def key(c):
        root = thread_root(c, by_id)
        return (root["target"], root["created"], root["id"], c is not root, c["created"], c["id"])
    return sorted(comments, key=key)
