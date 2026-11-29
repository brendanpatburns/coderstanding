"""Local server for the viewer: `coderstanding serve <repo>` (docs/DESIGN.md section 3).

Stdlib only. Serves `viewer/` and a small JSON API; all view logic is in views.py.
Binds 127.0.0.1 only (a network address is refused) and sends a strict Content-Security-Policy
(DESIGN 18). The local server is also the helper behind the hosted page (a static shell on
the lab, docs/DESIGN.md 12b): it lets that page's origin (userconfig.hosted_origin) call it cross-origin for
every read and write, and refuses writes from any other site. Maps never leave this PC.
"""

import json
import os
import re
import socket
import threading
import time
from collections import Counter
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import assets, field_rules, refs, userconfig
from .helper import MONITOR_HEADER, start_tray
from .checks import WARNING_HELP
from .graph_json import external_to_json, member_to_json, write_graph
from .layout import read_layout, update_layout
from .apps import AppError, load_graph
from .branch_diff import compare_branch
from .hub import Hub
from .offline import is_loopback
from .notes import (FINGERPRINTED, NODE_PREFIX, STATUSES, TEXT_FIELDS, WRITABLE_FIELDS, clean_value,
                    human_author)
from .stack import internal_deps
from .textout import format_comments, format_spec_page, format_tour, tour_markdown, view_text
from .spec_lines import split_kw
from .spec_page import SpecPage, branch_items, save_limits
from .spec_branches import NeedsConfirm, SpecBranches
from .textout import format_batch_brief
from .cards import BY_FOLDER, FIELDS as CARD_FIELDS, PRIORITIES, SPEC, Card, link_index, open_cards
from .tours import AUDIO_TYPES, MAX_AUDIO_BYTES, open_tours
from .comments import SPEC_KINDS, where_prefix
from .voices import Voices
from . import planned, progress
from .userconfig import hosted_origin
from .worktrees import file_link_base
from .views import ALL_LINES, EXPLAINED, LINES, SCENE_TYPE, compute_view, effective_level, find, level_scale, note_json, with_code_doc

HOST = "127.0.0.1"
DEFAULT_PORT = 8517
VOICES_PATH = "/api/voices"  # the built-in (Piper) voices: GET lists them
SPEAK_PATH = "/api/voices/speak"  # POST {voice, text} -> one WAV clip
HUB_ROUTES = ("/api/apps", "/api/rescan", SPEAK_PATH)  # writes that need no per-app Api
NO_SYNC_ROUTES = ("/api/layout",)  # writes the data repo does not keep (regenerated locally)
ALIVE_PATH = "/api/alive"  # the open page's heartbeat (idle exit)
SD_LISTEN_FDS_START = 3  # systemd socket activation: the first passed socket's fd
LOCAL_HOSTS = (HOST, "localhost")
JSON_TYPE = "application/json"
APP_PATH = re.compile(r"^/api/apps/([^/]+)$")  # the app manager: DELETE (remove), PATCH (rename)
CARD_PATH = re.compile(rf"^/api/({'|'.join(BY_FOLDER)})(?:/([^/]+?)(?:/(accept|keep))?)?$")  # specs, memos
# behaviour lines of a spec or rule (DESIGN 7h): POST adds, PUT edits, DELETE removes, verbs act
LINE_PATH = re.compile(r"^/api/(specs|rules)/([^/]+)/lines(?:/([^/]+?)(?:/(approve|reject|answer|still-true))?)?$")
# spec branches (DESIGN 7h): GET/POST /api/branches, GET/PUT /api/branches/<id>, verbs act on a
# branch, edits are added (POST), reworded (PUT), dropped (DELETE) or approved; batches group them
BRANCH_PATH = re.compile(r"^/api/branches(?:/([^/]+?)(?:/(ready|draft|close|merge|rebase|code-merged|approve))?)?$")
EDIT_PATH = re.compile(r"^/api/branches/([^/]+)/edits(?:/([^/]+?)(?:/(approve))?)?$")
BATCH_PATH = re.compile(r"^/api/batches(?:/([^/]+?)\.txt)?$")
COMMENT_PATH = re.compile(r"^/api/comments/([0-9a-f]+)$")  # PATCH (edit, resolve), DELETE
TOUR_PATH = re.compile(r"^/api/tours/([^/]+?)(?:/(still-true|accept)|/audio/([^/]+))?$")
# Browser lockdown on every response (DESIGN 18): the page may load and call only this server,
# so even a bug or a hostile string in a scanned repo can not make the browser reach out.
# The one inline style allowed is Cytoscape's own `<style>` (".__________cytoscape_container
# { position: relative; }"), by its hash; no 'unsafe-inline'.
CYTOSCAPE_STYLE_HASH = "'sha256-pgvDUBa4IjFA2yuSJ2cqcyxmNYJMborsd0ORcRv9vw8='"
SECURITY_HEADERS = {
    "Content-Security-Policy": "; ".join((
        "default-src 'self'", "connect-src 'self'", "img-src 'self' data: blob:",
        "media-src 'self' blob:", f"style-src 'self' {CYTOSCAPE_STYLE_HASH}", "script-src 'self'",
        "object-src 'none'", "frame-ancestors 'none'", "form-action 'self'",
        "base-uri 'none'")),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def _flag(params, name, default=True):
    value = params.get(name, [""])[0].lower()
    return default if value == "" else value not in ("0", "false", "no", "off")


def _zoom(params):
    """The zoom dict for compute_view, or None. `via` repeats once per hidden class id."""
    zoom_from = params.get("zoom_from", [""])[0]
    if not zoom_from:
        return None
    via = [v for v in params.get("via", []) if v]
    zoom = {"from": zoom_from, "to": params.get("zoom_to", [""])[0] or None,
            "level": int(params.get("zoom_level", ["1"])[0])}
    return {**zoom, "via": via} if via else zoom  # no via: the engine finds it


def hidden_types(params):
    """`hide=.gd` (repeats); the old `scene=0` means `hide=.tscn`."""
    hidden = [t for t in params.get("hide", []) if t]
    return hidden + [SCENE_TYPE] if not _flag(params, "scene") and SCENE_TYPE not in hidden else hidden


def lines_arg(params):
    """`lines=explained|all` (optional: a page without it gets every line equal)."""
    value = params.get("lines", [""])[0]
    return {LINES: value} if value in (EXPLAINED, ALL_LINES) else {}


def list_param(params, name):
    """A list option: repeated (`?tag=a&tag=b`) or comma separated (`?tag=a,b`)."""
    return [item.strip() for value in params.get(name, []) for item in value.split(",") if item.strip()]


def view_args(params):
    """compute_view keyword arguments from /api/view query parameters (`expand` repeats)."""
    return {"level": int(params.get("level", ["1"])[0]),
            "view": params.get("view", ["all"])[0],
            "show": {"external": _flag(params, "external"), "comm": _flag(params, "comm"),
                     "test": _flag(params, "test", default=False),
                     "planned": _flag(params, "planned"),
                     "hide_types": hidden_types(params),
                     "hide_file_kinds": [k for k in params.get("hide_file_kind", []) if k],
                     "hide_kinds": [k for k in params.get("hide_kind", []) if k],
                     "tags": list_param(params, "tag"), "hide_tags": list_param(params, "hide_tag"),
                     **lines_arg(params)},
            "zoom": _zoom(params),
            "domain": params.get("domain", [""])[0] or None,
            "expand": [i for i in params.get("expand", []) if i],
            "focus": [i for i in params.get("focus", []) if i],
            "open_near": _flag(params, "near", default=False),
            "track": params.get("track", [""])[0] or None}


def _edge_ref(graph, edge, other_id):
    other = graph.nodes.get(other_id)
    return {"id": other_id, "name": other.name if other else other_id, "kind": edge.kind,
            "calls": [{"member": c.member, "count": c.count} for c in edge.calls]}


class Api:
    """One method per API route, for one app (see apps.App): its graph, notes and layout."""

    def __init__(self, app, graph=None):
        self.app = app
        self.state_dir = app.data
        self.live = graph is None  # a given graph (tests) is never rescanned
        self.graph = graph if graph is not None else self.load()
        self.graph_stamp = self.stamp()
        self.notes_lock = threading.Lock()  # one notes read-modify-write at a time
        self.tours_lock = threading.Lock()  # one tour read-modify-write at a time
        self.fields_lock = threading.Lock()  # one field-rules read-modify-write at a time
        self.cards_lock = threading.Lock()  # one spec/memo read-modify-write at a time

    def load(self):
        return load_graph(self.app)

    def stamp(self):
        try:
            return self.app.graph_path.stat().st_mtime_ns
        except OSError:
            return None

    @property
    def human(self):
        """The name viewer writes are stored under (git user.name, DESIGN 7d)."""
        return human_author(self.app.root)

    @property
    def notes(self):
        notes = self.app.load_notes()  # read per request, so `coderstanding set` shows up live
        self.app.checked(self.graph, notes)
        return notes

    def meta(self):
        notes = self.notes
        levels = Counter(effective_level(self.graph, notes, i)
                         for i, n in self.graph.nodes.items() if n.kind != "external")
        scale = level_scale(self.graph, notes)
        return {"repo": self.graph.repo, "scannedAt": self.graph.scanned_at,
                "levels": {str(k): v for k, v in sorted(levels.items())},
                "max_level": scale["count"], "scale": scale, "domains": bool(notes.domains()),
                "source": {"root": str(self.app.root), "web": file_link_base(self.app.root)},
                "statuses": list(STATUSES), "tags": notes.tags(), "warning_help": WARNING_HELP,
                "plan": {"stages": list(SPEC.stages), "priorities": list(PRIORITIES)},
                "tracks": [{"name": t["name"], "builtin": t["builtin"], "of": progress.of_text(t),
                            "done_rule": progress.done_text(t)} for t in progress.app_tracks(notes.tracks)[0]]}

    def refresh(self):
        """Pick up a graph.json a Refresh or `coderstanding rescan` wrote since (one stat; never
        scans and never walks the repo, DESIGN 4)."""
        if self.live and self.stamp() != self.graph_stamp:
            self.graph, self.graph_stamp = self.load(), self.stamp()

    def view(self, params):
        """The view; `badges=1` adds each shown class's and line's spec/memo count."""
        self.refresh()
        notes = self.notes
        badges = {k: len(v) for k, v in link_index(self.app, self.graph, notes).items()} \
            if _flag(params, "badges", False) else None
        view = compute_view(self.graph, notes, badges=badges, **view_args(params))
        if view["progress"]:  # the history is the app's, not the view engine's
            view["progress"].update(progress.history_numbers(
                progress.read_history(self.app.map_dir or self.app.data), self.graph_stamp, view["progress"]))
        return view

    def text(self, params):
        """The view as slim text, first line the CLI command (the viewer's Copy for AI)."""
        self.refresh()
        args = view_args(params)
        args.pop("track")  # progress rings: the viewer's drawing
        args.pop("open_near")  # a tour step's opened boxes: the viewer's drawing, not the text
        return view_text(self.app.name, self.graph, self.notes,
                         select=params.get("select", [""])[0] or None, **args)

    def node(self, node_id):
        graph = self.graph
        if node_id not in graph.nodes:  # a planned or added-manually box has its info too
            graph = planned.hand_graph(graph, self.notes)
        node = graph.nodes.get(node_id)
        if node is None:
            return None
        edges = graph.edges.values()
        return {"id": node.id, "name": node.name, "kind": node.kind, "lang": node.lang,
                "file": node.file, "line": node.line, "flags": node.flags,
                "base": node.base, "namespace": node.namespace, "level": node.level, "doc": node.doc,
                "members": [member_to_json(m) for m in node.members], "comm": node.comm,
                "external_refs": [external_to_json(e)
                                  for _, e in sorted(node.external_refs.items())],
                "out": [_edge_ref(graph, e, e.to) for e in edges if e.from_id == node_id],
                "in": [_edge_ref(graph, e, e.from_id) for e in edges if e.to == node_id]}

    def note_key(self, notes, body):
        """The body's note key, if it names something in the graph (ValueError otherwise)."""
        key = body.get("key")
        if not isinstance(key, str) or not notes.key_exists(key, self.graph):
            raise ValueError(f"unknown note key: {key!r}")
        return key

    def merged_note(self, notes, key):
        node = self.graph.nodes.get(key[len(NODE_PREFIX):]) if key.startswith(NODE_PREFIX) else None
        return {"key": key, **with_code_doc(note_json(notes, key, graph=self.graph), node.doc if node else "")}

    def put_notes(self, body):
        """Write WRITABLE_FIELDS as you. Empty clears; tags may be `a, b` text."""
        fields = body.get("fields")
        if not isinstance(fields, dict) or not set(fields) <= set(WRITABLE_FIELDS):
            raise ValueError(f"fields must be an object with some of {', '.join(WRITABLE_FIELDS)}")
        with self.notes_lock:
            notes = self.notes
            key = self.note_key(notes, body)
            notes.set(key, self.human,
                      {name: clean_value(name, value) for name, value in fields.items()}, ai=False,
                      graph=self.graph)
            self.app.save_notes(notes)
            return self.merged_note(notes, key)

    # --- planned and added-manually items (DESIGN 7f) ---

    def plan(self):
        """GET /api/plan: what is not built (planned.plan_rows)."""
        self.refresh()
        return planned.plan_rows(self.graph, self.notes)

    def progress(self, params):
        """GET /api/progress[?track=NAME][&cards=specs|memos]: every track's numbers (progress.py);
        a track adds its domains and trend; `cards` adds {card id: numbers} of that track."""
        self.refresh()
        notes = self.notes
        tracks = progress.Progress(self.graph, notes)
        name = params.get("track", [""])[0] or None
        answer = tracks.json(name, progress.read_history(self.app.map_dir or self.app.data), self.graph_stamp)
        folder = params.get("cards", [""])[0]
        if name and folder in BY_FOLDER:
            answer["cards"] = tracks.cards_json(name, open_cards(self.app, self.graph, notes, BY_FOLDER[folder].name))
        return answer

    def diff(self, params):
        """GET /api/diff?app=&repo=<worktree path>|branch=<name>[&base=main]: the branch's structure
        against the base's (branch_diff.compare_branch; both maps are refreshed first, as a reading
        command does); a plain 400 when nothing can be compared."""
        try:
            return compare_branch(self.app, params.get("repo", [""])[0] or None,
                                  params.get("branch", [""])[0] or None, params.get("base", ["main"])[0] or "main",
                                  params.get("against_now", [""])[0] in ("1", "true"))
        except AppError as error:
            raise ValueError(str(error)) from error

    def plan_write(self, change):
        """One planned-item write as the human: `change(hand graph, notes)` -> result; notes are
        saved unless the result asks first (a name that matches real code)."""
        with self.notes_lock:
            notes = self.notes
            result = change(planned.hand_graph(self.graph, notes), notes)
            if not (isinstance(result, dict) and "ask" in result):
                self.app.save_notes(notes)
            return result

    def post_plan(self, body):
        """POST /api/plan {name, on?, made?, fields?, links?: [[from, to]], anyway?} -> {key} or
        {key, ask: {exact, close}} (nothing written: ask the user, then send anyway)."""
        fields = {name: clean_value(name, value) for name, value in (body.get("fields") or {}).items()}
        return self.plan_write(lambda graph, notes: planned.add_item(
            graph, notes, body.get("name"), self.human, False, on=body.get("on") or None,
            made=body.get("made") or planned.PLANNED, fields=fields, anyway=bool(body.get("anyway")),
            links=[tuple(pair) for pair in body.get("links") or []]))

    def plan_drop(self, body):
        return self.plan_write(lambda graph, notes: {"dropped": planned.drop_item(notes, body["key"])})

    def plan_link(self, body):
        """POST /api/plan/link {from, to}: a planned class or Class#function is built as `to`."""
        return self.plan_write(lambda graph, notes: {"moved": planned.link_item(graph, notes, body["from"], body["to"])})

    def plan_keep(self, body):
        return self.plan_write(lambda graph, notes: {"moved": planned.keep_both(notes, body["id"])})

    def plan_accept(self, body):
        return self.plan_write(lambda graph, notes: {"accepted": planned.accept_item(notes, body["key"], self.human)})

    def accept_notes(self, body):
        """Turn the AI draft values of the listed fields into yours (as self.human)."""
        names = body.get("fields")
        if not isinstance(names, list) or not set(names) <= set(TEXT_FIELDS):
            raise ValueError(f"fields must be a list of some of {', '.join(TEXT_FIELDS)}")
        with self.notes_lock:
            notes = self.notes
            key, human = self.note_key(notes, body), self.human
            for name in names:
                value, by = notes.get(key, name)
                if notes.is_ai(key, by):
                    notes.set(key, human, {name: value}, ai=False, graph=self.graph)
            self.app.save_notes(notes)
            return self.merged_note(notes, key)

    def still_true(self, body):
        """Mark the listed fields (default: all text fields) "still true" for the code as it is."""
        names = body.get("fields", list(FINGERPRINTED))
        if not isinstance(names, list) or not set(names) <= set(FINGERPRINTED):
            raise ValueError(f"fields must be a list of some of {', '.join(FINGERPRINTED)}")
        with self.notes_lock:
            notes = self.notes
            key = self.note_key(notes, body)
            notes.confirm(key, self.graph, names)
            self.app.save_notes(notes)
            return self.merged_note(notes, key)

    # tours (DESIGN 7c)
    def tours(self):
        self.refresh()
        return open_tours(self.app, self.graph, self.notes)

    def tour_list(self, params):
        return self.tours().list_json(params.get("q", [""])[0])

    def tour(self, tour_id):
        tours = self.tours()
        return tours.tour_json(tours.get(tour_id), self.app.name)

    def tour_md(self, tour_id):
        return tour_markdown(self.app.name, self.tour(tour_id))

    def tour_text(self, tour_id, params):
        """`coderstanding tour <app> <id> [--step N]` as text (the same textout function)."""
        step = params.get("step", [""])[0]
        return format_tour(self.app.name, self.tour(tour_id), number=int(step) if step else None)

    def ref(self, params):
        """GET /api/ref?app=&ref=: what a pasted location ref points at (refs.py)."""
        self.refresh()
        parsed = refs.parse_ref(params.get("ref", [""])[0], self.app.name)
        if parsed is None:
            return {"ok": False, "error": "not a ref: use `@<app> <target>`", "did_you_mean": []}
        return refs.resolve_json(self.app, self.graph, self.notes, parsed)

    def fields(self):
        """The effective field rules (built-in plus this project's overrides), DESIGN 7e."""
        return field_rules.effective(self.app.data)

    def put_fields(self, body):
        """Change field rules as the viewer's user: `set` {"hint.what": text}, `reset` [names], `house` text."""
        if not isinstance(body, dict) or set(body) - {"set", "reset", "house"}:
            raise ValueError("send a JSON object with set, reset and/or house")
        if not isinstance(body.get("set", {}), dict) or not isinstance(body.get("reset", []), list):
            raise ValueError("set is an object, reset a list")
        with self.fields_lock:
            return field_rules.change(self.app.data, body.get("set"), body.get("reset"),
                                      house=body.get("house"), by=self.human)

    def put_levels(self, body):
        """Save the depth ruler's level count and names, or `reset` them (never rescans); answers the new scale."""
        if not isinstance(body, dict) or set(body) - {"count", "names", "reset"}:
            raise ValueError("send a JSON object with count and names, or reset")
        if body.get("reset"):
            self.app.reset_levels()
        else:
            self.app.set_levels(body.get("count"), body.get("names"))
        return level_scale(self.graph, self.notes)

    def tour_audio(self, tour_id, key):
        return self.tours().audio_file(tour_id, key)

    def tour_write(self, change):
        """Run change(tours) under the lock; answers the changed tour as GET does."""
        with self.tours_lock:
            tours = self.tours()
            tour = change(tours)
            return tours.tour_json(tour, self.app.name)

    def put_tour(self, tour_id, body):
        return self.tour_write(lambda tours: tours.put(tour_id, body, by=self.human))

    def tour_still_true(self, tour_id, body):
        return self.tour_write(lambda tours: tours.still_true(tour_id, body.get("keys"))[0])

    def tour_accept(self, tour_id, body):
        return self.tour_write(lambda tours: tours.accept(tour_id, body.get("keys"), by=self.human))

    def put_audio(self, tour_id, key, data, content_type, dur=None):
        return self.tour_write(lambda tours: tours.set_audio(tour_id, key, data, content_type, dur,
                                                                  by=self.human))

    def delete_audio(self, tour_id, key):
        return self.tour_write(lambda tours: tours.delete_audio(tour_id, key))

    # cards: specs and memos (the viewer's Notes), DESIGN 7 / 7d; one set of routes per kind
    def cards(self, folder):
        self.refresh()
        return open_cards(self.app, self.graph, self.notes, BY_FOLDER[folder].name)

    def card_list(self, folder, params):
        one = lambda name: params.get(name, [""])[0] or None
        level = one("level")
        return self.cards(folder).list_json(int(level) if level else None, one("zoom"),
                                            one("q") or "", one("stage"), one("priority"),
                                            one("importance"), one("sort"))

    def card(self, folder, card_id):
        cards = self.cards(folder)
        return cards.card_json(cards.get(card_id))

    def card_write(self, folder, change):
        """Run change(cards) under the lock; answers the card as GET does (DELETE: what moved)."""
        with self.cards_lock:
            cards = self.cards(folder)
            card = change(cards)
            return cards.card_json(card) if isinstance(card, Card) else card

    def put_card(self, folder, card_id, body):
        """Create or update one card as the viewer's user: some of FIELDS, plus `position`
        (its place among its siblings). New cards from POST /api/<folder> get an id from the title."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        values = {k: v for k, v in body.items() if k in CARD_FIELDS}
        unknown = set(body) - set(CARD_FIELDS) - {"position"}
        if unknown:
            raise ValueError(f"unknown fields: {', '.join(sorted(unknown))}")
        position = body.get("position")
        if position is not None and type(position) is not int:
            raise ValueError("position must be a number")
        def change(cards):
            return cards.write(card_id or cards.new_id(values.get("title") or ""), values,
                               self.human, position=position)[0]
        return self.card_write(folder, change)

    def delete_card(self, folder, card_id):
        return self.card_write(folder, lambda cards: {"deleted": card_id, "moved": cards.delete(card_id)})

    def accept_card(self, folder, card_id, body):
        """POST .../accept: the AI draft fields become the person's, or a removal request is
        approved (the card is deleted: answers like DELETE)."""
        def change(cards):
            if cards.get(card_id).remove:
                return {"deleted": card_id, "moved": cards.approve_removal(card_id)}
            return cards.accept(card_id, body.get("fields"), by=self.human)
        return self.card_write(folder, change)

    def keep_card(self, folder, card_id):
        """POST .../keep: drop a removal request, the card stays."""
        return self.card_write(folder, lambda cards: cards.keep(card_id))

    # the specs page (DESIGN 7h): lines, review queue, rules, glossary, limits
    def spec_page(self):
        self.refresh()
        return SpecPage(self.app, self.graph, self.notes)

    def spec_page_json(self, branch=None):
        """The Specs tab's data: main with each line's open-branch edits, or (`branch`) one
        branch's view (main + its edits as diff rows)."""
        page = self.spec_page()
        branches = SpecBranches(self.app.data, page)
        if branch:
            return branches.branch_view(page.json(), branch)
        return branches.pending_on_main(page.json())

    # spec branches (DESIGN 7h): the page is a person, so it may mark Ready, merge and close
    def branches(self):
        return SpecBranches(self.app.data, self.spec_page())

    def branch_list(self):
        return self.branches().list_json()

    def branch(self, branch_id):
        return self.branches().branch_json(branch_id)

    def branch_write(self, change):
        """Run change(branches) under the cards lock; answers the branch (or the list)."""
        with self.cards_lock:
            branches = self.branches()
            answer = change(branches)
            if answer is None:
                return branches.list_json()
            return branches.branch_json(answer)

    def post_branch(self, body):
        """POST /api/branches {title, why?, from_comment?}: a new Draft branch as the viewer's user;
        `from_comment` = for that comment (or join the open branch that already edits its line or
        card), with the reply and branch link posted in its thread (SpecBranches.from_comment)."""
        if body.get("from_comment"):
            with self.tours_lock:
                return self.branch_write(lambda b: b.from_comment(
                    self.tours().comments, str(body["from_comment"]), body.get("title"), self.human, False,
                    body.get("why") or "")[0].id)
        return self.branch_write(lambda b: b.create(body.get("title"), body.get("why") or "", self.human).id)

    def put_branch(self, branch_id, body):
        """PUT /api/branches/<id> {title?, why?, code?: {worktree?, branch?}}."""
        return self.branch_write(lambda b: b.update(branch_id, body.get("title"), body.get("why"), body.get("code")).id)

    def branch_verb(self, branch_id, verb, body):
        """POST /api/branches/<id>/ready|draft|close|merge|rebase|code-merged|approve {edit?, confirm?}
        (approve = every AI edit of the branch, the branch's Approve all). A merge with open items
        answers 409 {error, needs_confirm, warnings} unless confirm is true. An AI's merge sends
        {ai: true, asked: <comment id>}: the same check as the CLI's `--merge --asked`
        (`Comments.merge_asker`; the person who asked approves, no confirm)."""
        def change(branches):
            if verb == "approve":
                branches.approve_edits(branch_id, self.human)
            elif verb == "merge" and (body.get("ai") or body.get("asked")):
                if not body.get("asked") or body.get("confirm"):
                    raise ValueError("an AI merges only when a person asked it to: send {ai: true, asked: <their "
                                     "merge comment id>} (no confirm: only a branch with nothing open)")
                asker = self.tours().comments.merge_asker(str(body["asked"]), branch_id)
                branches.merge(branch_id, asker, asked_in=str(body["asked"]))
            elif verb == "merge":
                branches.merge(branch_id, self.human, bool(body.get("confirm")))
            elif verb == "code-merged":
                branches.set_code_merged(branch_id, self.human)
            elif verb == "rebase":
                branches.rebase(branch_id, body.get("edit") or None)
            else:
                branches.set_state(branch_id, {"close": "closed"}.get(verb, verb))
            return branch_id
        return self.branch_write(change)

    def post_edit(self, branch_id, body):
        """POST /api/branches/<id>/edits {kind, folder?, card, line?, after?, links?, after_line?,
        title?, text?, parent?} (kind build + whole: every unbuilt line of the card and under it);
        {items: [{folder, card, line?}]} builds many picked lines at once."""
        def change(branches):
            if body.get("items") is not None:
                if not isinstance(body["items"], list):
                    raise ValueError("items must be a list of {folder, card, line?}")
                for item in body["items"]:
                    if item.get("line"):
                        branches.add_edit(branch_id, "build", self.human, folder=item.get("folder") or "specs",
                                          card=item.get("card"), line=item["line"])
                    else:
                        branches.build_edits(branch_id, item.get("folder") or "specs", item.get("card"), self.human)
                return branch_id
            kind = body.get("kind")
            if kind == "build" and body.get("whole"):
                branches.build_edits(branch_id, body.get("folder") or "specs", body.get("card"), self.human)
                return branch_id
            fields = {k: body[k] for k in ("folder", "card", "line", "after", "links", "after_line", "title",
                                            "text", "parent") if body.get(k) is not None}
            branches.add_edit(branch_id, kind, self.human, **fields)
            return branch_id
        return self.branch_write(change)

    def edit_write(self, branch_id, edit_id, verb, method, body):
        def change(branches):
            if method == "DELETE":
                branches.drop_edit(branch_id, edit_id)
            elif verb == "approve":
                branches.approve_edit(branch_id, edit_id, self.human)
            else:
                branches.change_edit(branch_id, edit_id, self.human, after=body.get("after"), links=body.get("links"),
                                     title=body.get("title"), text=body.get("text"))
            return branch_id
        return self.branch_write(change)

    def post_batch(self, body):
        """POST /api/batches {title, branches: [ids in order], code: one|each|none}."""
        return self.branch_write(lambda b: b.make_batch(body.get("title"), body.get("branches"),
                                                        body.get("code") or "none", self.human) and None)

    def batch_brief(self, batch_id):
        """GET /api/batches/<id>.txt: the batch as a brief for an AI (= `branch --brief`)."""
        branches = self.branches()
        return format_batch_brief(self.app.name, branches, branches.get_batch(batch_id))

    def spec_page_text(self):
        return format_spec_page(self.app.name, self.spec_page().json(),
                                self.tours().comments.select(kinds=SPEC_KINDS))

    def line_write(self, folder, card_id, line_id, verb, method, body):
        """One line route as the viewer's user; answers the whole page (the roll-ups change)."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        def text_parts():
            if "line" in body:  # "WHEN x → y" in one string
                return split_kw(body["line"])
            return body.get("kw"), body.get("text")
        with self.cards_lock:
            cards = self.cards(folder)
            if not line_id and method == "POST":
                kw, text = text_parts()
                position = body.get("position")
                if position is not None and type(position) is not int:
                    raise ValueError("position must be a number")
                cards.add_line(card_id, kw or "WHEN", text, self.human, links=body.get("links") or [],
                               position=position)
            elif line_id and not verb and method == "PUT":
                kw, text = text_parts()
                cards.edit_line(card_id, line_id, self.human, kw=kw, text=text, links=body.get("links"))
            elif line_id and not verb and method == "DELETE":
                cards.delete_line(card_id, line_id)  # the page is a person (self.human)
            elif verb == "approve":
                cards.approve_line(card_id, line_id, self.human)
            elif verb == "reject":
                cards.reject_line(card_id, line_id)
            elif verb == "answer":
                cards.answer_line(card_id, line_id, body.get("answer"))
            elif verb == "still-true":
                cards.line_still_true(card_id, line_id)
            else:
                raise ValueError("no such line route")
        return self.spec_page_json()

    def spec_approve(self, body):
        """POST /api/specpage/approve {items: [{folder, card, line?}]} or {branch: card id, folder?: specs|rules}."""
        with self.cards_lock:
            page = self.spec_page()
            if body.get("branch"):
                top = "rules" if body.get("folder") == "rules" else "tree"
                nodes = {n["id"]: n for n in self.walk_nodes(page.json()[top])}
                if body["branch"] not in nodes:
                    raise KeyError(f"no {'rule' if top == 'rules' else 'spec'} {body['branch']}")
                items = branch_items(nodes[body["branch"]])
            else:
                items = body.get("items")
            answer = page.approve(items, self.human)
        return {**answer, "page": self.spec_page_json()}

    @staticmethod
    def walk_nodes(nodes):
        for node in nodes:
            yield node
            yield from Api.walk_nodes(node["children"])

    def spec_limits(self, body):
        """PUT /api/specpage/limits {limits?: {name: n}, how_words?: [word]}."""
        save_limits(self.app, body.get("limits"), body.get("how_words"))
        return self.spec_page_json()

    def linked(self, params):
        """GET /api/linked?at=<class id or A→B>: the specs and memos linking it (cards.link_index)."""
        self.refresh()
        at = params.get("at", [""])[0]
        return {"at": at, "items": link_index(self.app, self.graph, self.notes).get(at, [])}

    def find_classes(self, params):
        """Classes for the spec editor's picker: name, id and file, best first (views.find)."""
        words = params.get("q", [""])[0].split()
        hits = [h for h in find(self.graph, self.notes, words) if h["unit"][1] is None][:20]
        return {"classes": [{"id": h["unit"][0], "name": self.graph.nodes[h["unit"][0]].name,
                             "file": h["file"], "kind": h["kind"]} for h in hits]}
    # comments (DESIGN 7d): threads on every kind (comments.app_comments)
    @staticmethod
    def comment_filters(params):
        """(where, by, state, ai) of GET /api/comments[.txt]: `target=<prefix>` (the item form)
        = everything under it, resolved and AI threads too; else `where=<area|target prefix>`,
        `by=` (repeat), `state=open|resolved|all` (default open), `ai=1` as `comments <app>`."""
        if "target" in params:
            return params["target"][0], (), "all", True
        one = lambda name, default="": params.get(name, [default])[0]
        return (where_prefix(one("where").split()), tuple(params.get("by", [])),
                one("state", "open"), one("ai") == "1")

    def comments(self, params):
        """{me, comments, counts}: Comments.select with the query's filters."""
        return {"me": self.human, **self.tours().comments.select(*self.comment_filters(params))}

    def comments_text(self, params):
        """GET /api/comments.txt (Copy for AI) = `comments <app> [WHERE] ...` as text."""
        where, by, state, ai = self.comment_filters(params)
        shown = params.get("target", params.get("where", [""]))[0]
        label = " · ".join(filter(None, [shown, "by " + ", ".join(by) if by else ""]))
        return format_comments(self.app.name, self.tours().comments.select(where, by, state, ai),
                               label, areas=not where)

    def comment_write(self, change):
        """Run change(store, me) under the lock; answers the comment and its item's comments."""
        with self.tours_lock:
            store, me = self.tours().comments, self.human
            comment = change(store, me)
            kind, item, _ = store.split(comment["target"])
            found = store.list_json(f"{kind}:{item}")
            return {"me": me, "comment": next((c for c in found if c["id"] == comment["id"]), None),
                    "comments": found}

    def post_comment(self, body):
        """New comment `{target, text, line?, quote?, want?, to?}` or reply `{parent, text,
        want?}`."""
        return self.comment_write(lambda store, me: store.add(
            body.get("target"), body.get("text"), me, parent=body.get("parent"),
            line=body.get("line"), quote=body.get("quote"), want=body.get("want"),
            to=body.get("to")))

    def patch_comment(self, comment_id, body):
        """`{text}` edits your own comment; `{resolved: true|false}` resolves or reopens its thread."""
        def change(store, me):
            if "text" in body:
                return store.edit(comment_id, body["text"], me)
            if isinstance(body.get("resolved"), bool):
                return store.resolve(comment_id, me, body["resolved"])
            raise ValueError("send {text} or {resolved: true|false}")
        return self.comment_write(change)

    def delete_comment(self, comment_id):
        return self.comment_write(lambda store, me: store.delete(comment_id, me))

    def stack(self):
        return {**self.graph.stack, "internal": internal_deps(self.graph, self.notes)}

    def layout(self):
        return {"items": [item for _, item in sorted(read_layout(self.state_dir).items())]}

    def put_layout(self, body):
        update_layout(self.state_dir, body.get("items", []), body.get("remove", []))
        return self.layout()


class RawBody:
    """A route's answer that is not JSON: bytes and their type (a voice clip)."""

    def __init__(self, data, content_type):
        self.data = data
        self.content_type = content_type


class Handler(SimpleHTTPRequestHandler):
    """Static viewer files plus /api/* routes."""

    # Fixed types: Windows takes them from the registry, where .js is often text/plain.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".css": "text/css", ".json": "application/json", ".html": "text/html",
                      ".svg": "image/svg+xml"}
    hub = None  # set by make_server
    voices = None  # the built-in voices (voices.Voices), set by make_server
    allow_origin = None  # set by make_server
    api = None  # the Api for this request's ?app=, set per request
    idle_watch = None  # IdleWatch with `serve --idle-exit`, set by make_server
    watched = None  # this request's IdleWatch entry (page or not), set by parse_request

    def log_message(self, format, *args):  # keep the terminal quiet
        pass

    def parse_request(self):
        """Count every request in the idle watch; only a page's (no MONITOR_HEADER) keeps the helper up."""
        ok = super().parse_request()
        if ok and self.idle_watch:
            self.watched = not self.headers.get(MONITOR_HEADER)
            self.idle_watch.begin(page=self.watched)
        return ok

    def handle_one_request(self):
        self.watched = None
        try:
            super().handle_one_request()
        finally:
            if self.watched is not None:
                self.idle_watch.end(page=self.watched)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        if self.allowed_cross_origin():
            self.send_header("Access-Control-Allow-Origin", self.allow_origin)
            self.send_header("Vary", "Origin")
        super().end_headers()

    def local_host(self):
        """Asked for by a loopback name (blocks DNS rebinding of other names onto 127.0.0.1)."""
        return urlsplit("//" + self.headers.get("Host", "")).hostname in LOCAL_HOSTS

    def allowed_cross_origin(self):
        """The hosted page calling this local server."""
        origin = self.headers.get("Origin")
        return bool(origin) and origin == self.allow_origin

    def origin_ok(self):
        """Writes only from no Origin (CLI, curl), this server's own pages, or the hub's page."""
        origin = self.headers.get("Origin")
        own = f"http://{self.headers.get('Host', '')}"
        return self.local_host() and (origin is None or origin == own or self.allowed_cross_origin())

    def do_OPTIONS(self):
        """CORS preflight for the hosted page, with Chrome's Private Network Access header."""
        if not (self.local_host() and self.allowed_cross_origin()):
            return self.send_error_json(HTTPStatus.FORBIDDEN, "cross-site request refused")
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_json(self, data, status=HTTPStatus.OK):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, text, content_type="text/plain; charset=utf-8", filename=None):
        body = text.encode() if isinstance(text, str) else text
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status, message):
        self.send_json({"error": message}, status)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def pick_app(self, params):
        """Set self.api from ?app= (default: the app serve was given, else the first)."""
        try:
            self.api = self.hub.api(params.get("app", [""])[0] or None)
        except KeyError as error:
            self.send_error_json(HTTPStatus.NOT_FOUND, error.args[0])
            return False
        except AppError as error:  # e.g. the app has no supported files now
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(error))
            return False
        except Exception as error:  # a bad map must still answer, not drop the connection
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(error).__name__}: {error}")
            return False
        return True

    def do_GET(self):
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        if not self.local_host():
            return self.send_error_json(HTTPStatus.FORBIDDEN, "unknown host name")
        params = parse_qs(url.query)
        if url.path == ALIVE_PATH:
            return self.send_json({"alive": True, "sync": self.hub.sync.statuses()})
        if url.path == "/api/apps":
            return self.send_json(self.hub.listing(details=params.get("details") == ["1"]))
        if url.path == VOICES_PATH:
            return self.send_json(self.voices.listing())
        if url.path == "/api/ref" and not params.get("app"):  # the ref names its app
            ref = refs.parse_ref(params.get("ref", [""])[0])
            params["app"] = [ref["app"]] if ref else []
        if not self.pick_app(params):
            return
        try:
            self.route_get(url.path, params)
        except (ValueError, KeyError, TypeError) as error:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(error))
        except Exception as error:  # AppError (a map went missing) or any bug: JSON, never a dropped connection
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(error) or type(error).__name__)

    def route_get(self, path, params):
        if path == "/api/meta":
            return self.send_json(self.api.meta())
        if path == "/api/view":
            return self.send_json(self.api.view(params))
        if path == "/api/text":
            return self.send_text(self.api.text(params))
        if path == "/api/stack":
            return self.send_json(self.api.stack())
        if path == "/api/layout":
            return self.send_json(self.api.layout())
        if path == "/api/fields":
            return self.send_json(self.api.fields())
        if path == "/api/specpage":
            try:
                return self.send_json(self.api.spec_page_json(params.get("branch", [""])[0] or None))
            except KeyError as error:
                return self.send_error_json(HTTPStatus.NOT_FOUND, error.args[0])
        branch = BRANCH_PATH.match(path)
        batch = BATCH_PATH.match(path)
        if (branch and not branch[2]) or (batch and batch[1]):
            try:
                if batch:
                    return self.send_text(self.api.batch_brief(unquote(batch[1])))
                return self.send_json(self.api.branch(unquote(branch[1])) if branch[1] else self.api.branch_list())
            except KeyError as error:
                return self.send_error_json(HTTPStatus.NOT_FOUND, error.args[0])
        if path == "/api/specpage.txt":
            return self.send_text(self.api.spec_page_text())
        card = CARD_PATH.match(path)
        if card and not card[3]:
            if not card[2]:
                return self.send_json(self.api.card_list(card[1], params))
            try:
                return self.send_json(self.api.card(card[1], unquote(card[2])))
            except KeyError as error:
                return self.send_error_json(HTTPStatus.NOT_FOUND, error.args[0])
        if path == "/api/linked":
            return self.send_json(self.api.linked(params))
        if path == "/api/plan":
            return self.send_json(self.api.plan())
        if path == "/api/progress":
            return self.send_json(self.api.progress(params))
        if path == "/api/find":
            return self.send_json(self.api.find_classes(params))
        if path == "/api/diff":
            return self.send_json(self.api.diff(params))
        if path == "/api/tours":
            return self.send_json(self.api.tour_list(params))
        if path == "/api/comments":
            return self.send_json(self.api.comments(params))
        if path == "/api/comments.txt":
            return self.send_text(self.api.comments_text(params))
        if path == "/api/ref":
            answer = self.api.ref(params)
            return self.send_json(answer, HTTPStatus.OK if answer["ok"] else HTTPStatus.NOT_FOUND)
        if path.startswith("/api/tours/"):
            return self.route_tour_get(path, params)
        if path.startswith("/api/node/"):
            node = self.api.node(unquote(path[len("/api/node/"):]))
            if node is None:
                return self.send_error_json(HTTPStatus.NOT_FOUND, "no such node")
            return self.send_json(node)
        self.send_error_json(HTTPStatus.NOT_FOUND, "no such route")

    def route_tour_get(self, path, params):
        """GET /api/tours/<id>, /api/tours/<id>.md, /api/tours/<id>.txt?step=N, /api/tours/<id>/audio/<key>."""
        match = TOUR_PATH.match(path)
        if not match or match[2]:
            return self.send_error_json(HTTPStatus.NOT_FOUND, "no such route")
        tour_id, key = unquote(match[1]), match[3] and unquote(match[3])
        try:
            if key:
                file, content_type = self.api.tour_audio(tour_id, key)
                return self.send_text(file.read_bytes(), content_type)
            if tour_id.endswith(".md"):
                tour_id = tour_id[:-len(".md")]
                return self.send_text(self.api.tour_md(tour_id), "text/markdown; charset=utf-8",
                                      f"{tour_id}.md")
            if tour_id.endswith(".txt"):
                return self.send_text(self.api.tour_text(tour_id[:-len(".txt")], params))
            return self.send_json(self.api.tour(tour_id))
        except KeyError as error:
            return self.send_error_json(HTTPStatus.NOT_FOUND, error.args[0])

    def tour_action(self, method, path, params):
        """(action, accepted body types) of a tour write route, or None (DESIGN 7c).
        Recordings come as raw audio (the JSON-only rule waived for these types); DELETE has
        no body (types None)."""
        match = TOUR_PATH.match(path)
        if not match:
            return None
        tour_id, verb, key = unquote(match[1]), match[2], match[3] and unquote(match[3])
        if key and method == "PUT":
            dur = params.get("dur", [""])[0]
            return (lambda data: self.api.put_audio(
                tour_id, key, data, self.headers.get_content_type(), float(dur) if dur else None)), \
                tuple(AUDIO_TYPES)
        if key and method == "DELETE":
            return (lambda _: self.api.delete_audio(tour_id, key)), None
        if verb and method == "POST":
            name = "tour_still_true" if verb == "still-true" else "tour_accept"
            return (lambda body: getattr(self.api, name)(tour_id, body)), (JSON_TYPE,)
        if not verb and not key and method == "PUT":
            return (lambda body: self.api.put_tour(tour_id, body)), (JSON_TYPE,)
        return None

    def line_action(self, method, path):
        """(action, accepted body types) of a behaviour-line or specs-page write route, or None."""
        if path == "/api/specpage/approve" and method == "POST":
            return (lambda body: self.api.spec_approve(body)), (JSON_TYPE,)
        if path == "/api/specpage/limits" and method == "PUT":
            return (lambda body: self.api.spec_limits(body)), (JSON_TYPE,)
        match = LINE_PATH.match(path)
        if not match:
            return None
        folder, card_id = match[1], unquote(match[2])
        line_id, verb = match[3] and unquote(match[3]), match[4]
        if (method, bool(line_id), bool(verb)) not in (("POST", False, False), ("PUT", True, False),
                                                      ("DELETE", True, False), ("POST", True, True)):
            return None
        types = None if method == "DELETE" else (JSON_TYPE,)
        return (lambda body: self.api.line_write(folder, card_id, line_id, verb, method, body or {})), types

    def branch_action(self, method, path):
        """(action, accepted body types) of a spec-branch write route, or None (DESIGN 7h)."""
        if BATCH_PATH.match(path) and path == "/api/batches" and method == "POST":
            return (lambda body: self.api.post_batch(body)), (JSON_TYPE,)
        edit = EDIT_PATH.match(path)
        if edit:
            branch_id, edit_id, verb = unquote(edit[1]), edit[2] and unquote(edit[2]), edit[3]
            if not edit_id and method == "POST":
                return (lambda body: self.api.post_edit(branch_id, body)), (JSON_TYPE,)
            if edit_id and (method, bool(verb)) in (("PUT", False), ("DELETE", False), ("POST", True)):
                return (lambda body: self.api.edit_write(branch_id, edit_id, verb, method, body or {})), \
                    None if method == "DELETE" else (JSON_TYPE,)
            return None
        branch = BRANCH_PATH.match(path)
        if not branch:
            return None
        branch_id, verb = branch[1] and unquote(branch[1]), branch[2]
        if not branch_id and method == "POST":
            return (lambda body: self.api.post_branch(body)), (JSON_TYPE,)
        if branch_id and verb and method == "POST":
            return (lambda body: self.api.branch_verb(branch_id, verb, body or {})), (JSON_TYPE,)
        if branch_id and not verb and method == "PUT":
            return (lambda body: self.api.put_branch(branch_id, body)), (JSON_TYPE,)
        return None

    def card_action(self, method, path):
        """(action, accepted body types) of a spec/memo write route, or None (DESIGN 7, 7d)."""
        match = CARD_PATH.match(path)
        if not match:
            return None
        folder, card_id, verb = match[1], match[2] and unquote(match[2]), match[3]
        if not card_id and method == "POST":
            return (lambda body: self.api.put_card(folder, None, body)), (JSON_TYPE,)
        if card_id and verb == "accept" and method == "POST":
            return (lambda body: self.api.accept_card(folder, card_id, body)), (JSON_TYPE,)
        if card_id and verb == "keep" and method == "POST":
            return (lambda _: self.api.keep_card(folder, card_id)), None
        if card_id and not verb and method == "PUT":
            return (lambda body: self.api.put_card(folder, card_id, body)), (JSON_TYPE,)
        if card_id and not verb and method == "DELETE":
            return (lambda _: self.api.delete_card(folder, card_id)), None
        return None

    def do_PUT(self):
        self.route_write("PUT", "/api/layout", lambda body: self.api.put_layout(body),
                         "/api/notes", lambda body: self.api.put_notes(body),
                         "/api/fields", lambda body: self.api.put_fields(body),
                         "/api/levels", lambda body: self.api.put_levels(body))

    def do_POST(self):
        self.route_write("POST", "/api/comments", lambda body: self.api.post_comment(body),
                         "/api/notes/accept", lambda body: self.api.accept_notes(body),
                         "/api/notes/still-true", lambda body: self.api.still_true(body),
                         "/api/plan", lambda body: self.api.post_plan(body),
                         "/api/plan/drop", lambda body: self.api.plan_drop(body),
                         "/api/plan/link", lambda body: self.api.plan_link(body),
                         "/api/plan/keep", lambda body: self.api.plan_keep(body),
                         "/api/plan/accept", lambda body: self.api.plan_accept(body),
                         "/api/apps", lambda body: self.hub.add_app(body),
                         "/api/rescan", lambda body: self.hub.start_scan(self.app_name, body),
                         SPEAK_PATH, lambda body: self.speak(body))

    def speak(self, body):
        """POST /api/voices/speak {voice, text}: one clip in a built-in voice (voices.Voices)."""
        return RawBody(self.voices.speak(body.get("voice"), body.get("text")), "audio/wav")

    def do_DELETE(self):
        self.route_write("DELETE")

    def do_PATCH(self):
        self.route_write("PATCH")

    def comment_action(self, method, path, params):
        """(action, accepted body types) of PATCH / DELETE /api/comments/<id>, or None."""
        match = COMMENT_PATH.match(path)
        if not match:
            return None
        if method == "PATCH":
            return (lambda body: self.api.patch_comment(match[1], body)), (JSON_TYPE,)
        if method == "DELETE":
            return (lambda _: self.api.delete_comment(match[1])), None
        return None

    def app_action(self, method, path, params):
        """(action, accepted body types) of an app manager route, or None."""
        match = APP_PATH.match(path)
        if not match:
            return None
        name = unquote(match[1])
        if method == "DELETE":
            return (lambda _: self.hub.remove(name, params)), None
        if method == "PATCH":
            return (lambda body: self.hub.rename(name, body)), (JSON_TYPE,)
        return None

    def discard_body(self, length, limit=4 * MAX_AUDIO_BYTES):
        """Read and drop a refused body so the client sees the answer, not a broken pipe;
        a huge one is left unread and the connection closed."""
        if length > limit:
            self.close_connection = True
            return
        while length > 0:
            chunk = self.rfile.read(min(length, 1 << 16))
            if not chunk:
                break
            length -= len(chunk)

    def read_body(self, types):
        """The request body: raw bytes for audio, else JSON (an empty body is {})."""
        if types and JSON_TYPE not in types:
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))
        return self.read_json()

    def route_write(self, method, *pairs):
        url = urlsplit(self.path)
        params = parse_qs(url.query)
        found = dict(zip(pairs[::2], pairs[1::2])).get(url.path)
        found = (found, (JSON_TYPE,)) if found else (
            self.tour_action(method, url.path, params) or self.line_action(method, url.path)
            or self.branch_action(method, url.path)
            or self.card_action(method, url.path)
            or self.comment_action(method, url.path, params)
            or self.app_action(method, url.path, params))
        if found is None:
            return self.send_error_json(HTTPStatus.NOT_FOUND, "no such route")
        action, types = found
        if not self.origin_ok():
            return self.send_error_json(HTTPStatus.FORBIDDEN, "cross-site request refused")
        if types and self.headers.get_content_type() not in types:  # no plain-form posts
            return self.send_error_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, f"send {' or '.join(types)}")
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_AUDIO_BYTES:
            self.discard_body(length)
            return self.send_error_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                                        f"at most {MAX_AUDIO_BYTES} bytes")
        self.app_name = params.get("app", [""])[0] or None
        per_app = url.path not in HUB_ROUTES and not APP_PATH.match(url.path)
        if per_app and not self.pick_app(params):
            return
        try:
            result = action(self.read_body(types))
            if isinstance(result, RawBody):
                return self.send_text(result.data, result.content_type)
            self.send_json(result)
            if per_app and url.path not in NO_SYNC_ROUTES:  # the one auto-sync hook for every viewer write
                self.hub.sync.touch(self.api.app, self.api.human)
        except AppError as error:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(error))
        except NeedsConfirm as error:  # a merge with open items: the page asks first
            self.send_json({"error": str(error), "needs_confirm": True, "warnings": error.warnings}, HTTPStatus.CONFLICT)
        except PermissionError as error:  # e.g. editing someone else's comment
            self.send_error_json(HTTPStatus.FORBIDDEN, str(error))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(error))
        except Exception as error:  # never drop the connection
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(error) or type(error).__name__)


class IdleWatch:
    """`serve --idle-exit SECONDS`: idle once no page has called for `seconds` (counted from the
    start too, so a helper no page ever reaches goes away), no request is running and the hub is
    not scanning. Requests with MONITOR_HEADER (tray, CLI checks) never count as a page."""

    def __init__(self, seconds, busy=lambda: False, clock=time.monotonic):
        self.seconds, self.busy, self.clock = seconds, busy, clock
        self.last_page = clock()
        self.active = 0
        self.lock = threading.Lock()

    def begin(self, page):
        with self.lock:
            self.active += 1
            if page:
                self.last_page = self.clock()

    def end(self, page):
        with self.lock:
            self.active -= 1
            if page:  # a long upload or scan request: its end counts too
                self.last_page = self.clock()

    def idle(self):
        with self.lock:
            quiet = self.active == 0 and self.clock() - self.last_page >= self.seconds
        return quiet and not self.busy()


def exit_when_idle(server, watch, tick=1.0, before_exit=lambda: None):
    """Stop `server.serve_forever` once the watch says idle (run in a thread)."""
    while not watch.idle():
        time.sleep(tick)
    print(f"no page for {watch.seconds:g} s: exiting (the next page starts it again)", flush=True)
    before_exit()
    server.shutdown()


def systemd_socket(environ=None, pid=None, fd=SD_LISTEN_FDS_START):
    """The listening socket systemd passed us (socket activation: LISTEN_PID is us, LISTEN_FDS
    >= 1, the socket at fd 3), or None. Clears the variables so no child inherits them. A passed
    socket on a network address is refused like a bind would be (DESIGN 18)."""
    environ = os.environ if environ is None else environ
    if environ.get("LISTEN_PID") != str(pid or os.getpid()) or int(environ.get("LISTEN_FDS") or 0) < 1:
        return None
    for name in ("LISTEN_PID", "LISTEN_FDS", "LISTEN_FDNAMES"):
        environ.pop(name, None)
    sock = socket.socket(fileno=fd)
    if not is_loopback(sock.getsockname()[0]):
        sock.close()
        raise ValueError("refusing a passed socket on a network address: Coderstanding serves this PC only")
    return sock


class LoopbackServer(ThreadingHTTPServer):
    """Owns its port exclusively. ThreadingHTTPServer sets SO_REUSEADDR, which on Windows lets a
    second process bind the same port (two helpers); there we use SO_EXCLUSIVEADDRUSE instead.
    On Linux SO_REUSEADDR only allows rebinding past TIME_WAIT, so it stays.
    `sock`: an already listening socket (systemd socket activation) used instead of binding;
    systemd then owns the port, which keeps it to one helper."""

    def __init__(self, address, handler, sock=None):
        super().__init__(address, handler, bind_and_activate=sock is None)
        if sock is not None:
            self.socket.close()
            self.socket = sock
            self.server_address = sock.getsockname()
            self.server_name, self.server_port = self.server_address[:2]

    def server_bind(self):
        self.allow_reuse_address = not userconfig.windows()
        if userconfig.windows():
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(api_or_hub, port=DEFAULT_PORT, viewer_dir=None, host=HOST,
                allow_origin=None, idle_exit=None, sock=None, voices=None):
    """An Api (one fixed app, as tests use it) or a Hub (every registered app).
    Loopback only: there is no way to listen on a network address (DESIGN 18).
    `idle_exit` seconds: attach an IdleWatch (server.idle_watch); `sock`: see LoopbackServer;
    `voices`: the built-in voices (default: Piper and the user's voices folder)."""
    if not is_loopback(host):
        raise ValueError(f"refusing to listen on {host!r}: Coderstanding serves this PC only "
                         "(127.0.0.1 / ::1 / localhost)")
    hub = api_or_hub if isinstance(api_or_hub, Hub) else Hub(None, fixed={api_or_hub.app.name: api_or_hub})
    watch = IdleWatch(idle_exit, hub.busy) if idle_exit else None
    handler = type("BoundHandler", (Handler,), {"hub": hub, "allow_origin": allow_origin,
                                                "idle_watch": watch, "voices": voices or Voices()})
    server = LoopbackServer((host, port), partial(handler, directory=str(viewer_dir or assets.viewer_dir())),
                            sock=sock)
    server.idle_watch = watch
    return server


def serve(app=None, port=DEFAULT_PORT, allow_origin=None, idle_exit=None, sock=None, tray=False):
    """app: open on this one (registered or not); None: the first registered app.
    allow_origin (or env CODERSTANDING_ALLOW_ORIGIN): the hosted page origin let in cross-origin;
    default: userconfig.hosted_origin() (env CODERSTANDING_ALLOW_ORIGIN, then hosted.json).
    idle_exit: quit after that many seconds without a page (IdleWatch); sock: a socket systemd
    passed; tray: show the tray icon while this helper runs (helper.start_tray)."""
    hub = Hub(Api, initial=app)
    if hub.known_apps():
        print(f"{len(hub.known_apps())} apps (a project is scanned only by Refresh or "
              "`coderstanding rescan <app>`)")
    else:  # the page shows its empty state: Projects... -> Add project...
        print("no projects yet: add one with `coderstanding add <name> <folder>` or in the viewer")
    allow_origin = allow_origin or hosted_origin()
    server = make_server(hub, port, allow_origin=allow_origin, idle_exit=idle_exit, sock=sock)
    print(f"Coderstanding: http://{HOST}:{server.server_port}/  (Ctrl+C to stop)", flush=True)
    tray_process = start_tray() if tray else None
    # The tray stops polling once its stdin closes, so close it before the server stops answering.
    close_tray = (lambda: tray_process.stdin.close()) if tray_process else (lambda: None)
    if server.idle_watch:
        threading.Thread(target=exit_when_idle, args=(server, server.idle_watch),
                         kwargs={"before_exit": close_tray}, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        close_tray()
        server.server_close()
