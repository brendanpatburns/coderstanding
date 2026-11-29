"""The specs page (docs/DESIGN.md 7h): every spec as a tree of behaviour lines, with each
line's approval, reality and issues, the branch roll-ups, the review queue, rules and glossary.

The one place that builds the page's data; the server's `/api/specpage`, the viewer's Specs tab
and `coderstanding specs <app> --lines` read it. Severity: `crit` (over complex, conflict, too
big a spec) > `need` (waiting for a person) > `warn` (wordy, that's how, stale, recheck,
unknown link) > ok. A branch shows the worst of everything under it.
"""

from .cards import RULE, SPEC, TERM, open_cards
from .items import focus_ids
from .spec_lines import (DEFAULT_LIMITS, KEYWORDS, LIMIT_TEXT, check_limits, how_words_from,
                         issue, limits_from, text_issues, word_count)
from .testcode import function_test_index, index_tests

SEVERITY = {"ok": 0, "warn": 1, "need": 2, "crit": 3}
OLD_DRAFT_HINT = "an old AI draft on main: `specs <app> --move-ai-drafts` moves it into a branch"
FOLDERS = {k.folder: k.name for k in (SPEC, RULE, TERM)}


def settings_of(app):
    try:
        return app.saved_settings()
    except (OSError, ValueError):
        return {}


class SpecPage:
    """One app's specs, rules and glossary, checked against its graph and limits."""

    def __init__(self, app, graph, notes):
        self.app = app
        self.specs = open_cards(app, graph, notes, SPEC.name)
        self.rules = open_cards(app, graph, notes, RULE.name)
        self.terms = open_cards(app, graph, notes, TERM.name)
        settings = settings_of(app)
        self.limits, self.how_words = limits_from(settings), how_words_from(settings)
        self.tests_index = (function_test_index(graph), index_tests(graph))

    def store(self, folder):
        if folder not in FOLDERS:
            raise ValueError(f"folder must be one of {', '.join(FOLDERS)}")
        return {SPEC.folder: self.specs, RULE.folder: self.rules, TERM.folder: self.terms}[folder]

    # --- one line ---

    def line_json(self, cards, card, line):
        state, tests = cards.reality(line, self.tests_index)
        stale = cards.stale_links(line) if line.approved else []
        unknown = [t for t in line.links if cards.target_key(t) is None]
        issues = text_issues(line.text, self.limits, self.how_words)
        if line.conflict:
            issues.insert(0, issue("crit", "Conflict", line.conflict))
        if stale:
            issues.append(issue("warn", "Stale", "The code changed since you approved this line: "
                                f"{', '.join(stale)}. Check it, then edit the line or mark it still true."))
        if line.recheck:
            issues.append(issue("warn", "Recheck", "The line changed after it was built: the code "
                                "may not match it any more. Check it, then mark it still true."))
        if unknown:
            issues.append(issue("warn", "Unknown link", f"Not in the code any more: {', '.join(unknown)}."))
        sev = max([SEVERITY[i["sev"]] for i in issues] + [SEVERITY["need"] if line.needs_you else 0])
        return {"id": line.id, "key": f"{cards.kind.name}:{card.id}/{line.id}", "card": card.id,
                "folder": cards.kind.folder, "kw": line.kw, "text": line.text, "by": line.by,
                "ai": line.ai, "draft": line.draft, "approved": line.approved,
                "needs_you": line.needs_you, "open_question": line.open_question,
                "links": line.links, "unknown_links": unknown, "reality": state, "tests": tests,
                "focus": focus_ids(cards.graph, cards.notes, line.links),
                "suggest": line.suggest, "remove": line.remove, "why": line.why, "ask": line.ask, "answer": line.answer,
                "conflict": line.conflict, "stale": stale, "recheck": line.recheck,
                "issues": issues, "severity": sev}

    # --- one card (a spec or a rule) with its children ---

    def node_json(self, cards, card, depth=1):
        lines = [self.line_json(cards, card, line) for line in card.lines]
        children = [self.node_json(cards, c, depth + 1) for c in cards.children(card.id)] \
            if cards.kind is SPEC else []
        issues = []
        if len(lines) > self.limits["node_lines"]:
            issues.append(issue("crit", "Over complex", f"{len(lines)} lines (limit "
                                f"{self.limits['node_lines']}). Split it into smaller specs."))
        if depth == 1 and cards.kind is SPEC:
            deepest = self.depth(children) + 1
            if deepest > self.limits["depth"]:
                issues.append(issue("crit", "Too deep", f"{deepest} levels (limit {self.limits['depth']})."))
        words = sum(word_count(l["text"]) for l in lines) + word_count(card.text)
        if words > self.limits["node_words"]:
            issues.append(issue("warn", "Big spec", f"{words} words (limit {self.limits['node_words']})."))
        for problem in cards.problems(card):
            issues.append(issue("warn", "Problem", problem))
        roll = {"crit": 0, "need": 0, "warn": 0, "lines": len(lines),
                "tested": sum(l["reality"] == "tested" for l in lines),
                "built": sum(l["reality"] in ("built", "tested") for l in lines)}
        for line in lines:
            if any(i["sev"] == "crit" for i in line["issues"]):
                roll["crit"] += 1
            elif any(i["sev"] == "warn" for i in line["issues"]):
                roll["warn"] += 1
            roll["need"] += line["needs_you"]
        roll["crit"] += sum(i["sev"] == "crit" for i in issues)
        roll["warn"] += sum(i["sev"] == "warn" for i in issues)
        if card.ai or card.remove:
            roll["need"] += 1
        for child in children:
            for name in roll:
                roll[name] += child["rollup"][name]
        severity = "crit" if roll["crit"] else "need" if roll["need"] else "warn" if roll["warn"] else "ok"
        return {"id": card.id, "kind": cards.kind.name, "folder": cards.kind.folder,
                "title": card.title, "text": card.text, "by": card.by, "ai": bool(card.ai),
                "remove": card.remove, "ai_fields": sorted(card.ai), "importance": card.importance,
                "priority": card.priority, "path": [c.title for c in cards.path(card)],
                "lines": lines, "issues": issues, "children": children, "rollup": roll,
                "severity": severity}

    def depth(self, nodes):
        return max((1 + self.depth(n["children"]) for n in nodes), default=0)

    def term_json(self, card):
        return {"id": card.id, "kind": TERM.name, "folder": TERM.folder, "title": card.title,
                "text": card.text, "by": card.by, "ai": bool(card.ai), "remove": card.remove}

    # --- the page ---

    def json(self):
        tree = [self.node_json(self.specs, c) for c in self.specs.roots()]
        rules = [self.node_json(self.rules, c) for c in sorted(self.rules.cards.values(),
                                                               key=self.rules.sort_key)]
        terms = [self.term_json(c) for c in sorted(self.terms.cards.values(),
                                                   key=lambda c: c.title.lower())]
        totals = {"crit": 0, "need": 0, "warn": 0, "lines": 0, "tested": 0, "built": 0}
        for node in [*tree, *rules]:
            for name in totals:
                totals[name] += node["rollup"][name]
        totals["need"] += sum(bool(t["ai"] or t["remove"]) for t in terms)
        problems = [{"kind": cards.kind.name, "id": i, "problem": p}
                    for cards in (self.specs, self.rules, self.terms) for i, p in cards.all_problems()]
        return {"tree": tree, "rules": rules, "glossary": terms, "totals": totals,
                "queue": self.queue(tree, rules, terms), "limits": self.limits,
                "limit_text": LIMIT_TEXT, "default_limits": DEFAULT_LIMITS,
                "how_words": self.how_words, "keywords": list(KEYWORDS), "problems": problems}

    def queue(self, tree, rules, terms):
        """Everything on main waiting for a person: `crit` (critical first) and `think` (a
        question, a person's own draft, a node to accept, an old AI draft). The `quick` group
        (approve all in one go) is a branch's AI edits: SpecBranches.branch_view adds it, since
        every AI word change is a branch edit; an old AI draft on main is `think` with the
        `specs --move-ai-drafts` hint."""
        items = []

        def walk(nodes):
            for node in nodes:
                if node["ai"] or node["remove"]:
                    reason = f"AI asks to remove this {node['kind']}: {node['remove']}" if node["remove"] \
                        else f"AI drafted this {node['kind']}"
                    items.append({"group": "think", "folder": node["folder"], "card": node["id"],
                                  "line": None, "title": node["title"], "kw": None,
                                  "reason": reason, "path": node["path"]})
                for line in node["lines"]:
                    if not line["needs_you"]:
                        continue
                    crit = line["severity"] == SEVERITY["crit"]
                    reason = (f"AI asks to remove this line: {line['why']}" if line["remove"] else
                              "AI suggests a split" if len(line["suggest"]) > 1 else
                              "AI suggests a rewrite" if line["suggest"] else
                              "AI has a question" if line["open_question"] else
                              "AI added this" if line["ai"] else "Your draft")
                    if line["ai"] or line["suggest"] or line["remove"]:
                        reason += f" ({OLD_DRAFT_HINT})"
                    items.append({"group": "crit" if crit else "think",
                                  "folder": line["folder"], "card": line["card"], "line": line["id"],
                                  "title": line["text"], "kw": line["kw"], "reason": reason,
                                  "path": node["path"]})
                walk(node["children"])
        walk(tree)
        walk(rules)
        for term in terms:
            if term["ai"] or term["remove"]:
                items.append({"group": "think", "folder": TERM.folder,
                              "card": term["id"], "line": None,
                              "title": f"{term['title']}: {term['text']}", "kw": None,
                              "reason": (f"AI asks to remove this glossary word: {term['remove']}" if term["remove"]
                                         else "AI added a glossary word") + f" ({OLD_DRAFT_HINT})",
                              "path": ["Glossary"]})
        order = {"crit": 0, "quick": 1, "think": 2}
        return sorted(items, key=lambda i: order[i["group"]])

    # --- approving many at once (Approve branch, Approve all quick ones) ---

    def approve(self, items, by):
        """Approve each {folder, card, line?} as `by`: a line (its suggestion applied), or a whole
        card's AI draft fields. Lines with an open question are skipped and listed."""
        done, skipped = [], []
        if not isinstance(items, list):
            raise ValueError("items must be a list of {folder, card, line?}")
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("each item must be {folder, card, line?}")
            cards = self.store(item.get("folder"))
            card_id, line_id = item.get("card"), item.get("line")
            if line_id:
                line = cards.line(cards.lines_card(card_id), line_id)
                if line.open_question:
                    skipped.append({"card": card_id, "line": line_id, "why": "open question"})
                    continue
                if line.remove:  # a deletion is always its own decision, never in bulk
                    skipped.append({"card": card_id, "line": line_id, "why": "removal request"})
                    continue
                if line.needs_you:
                    cards.approve_line(card_id, line_id, by)
                    done.append({"card": card_id, "line": line_id})
            elif cards.get(card_id).remove:
                skipped.append({"card": card_id, "line": None, "why": "removal request"})
            elif cards.get(card_id).ai:
                cards.accept(card_id, by=by)
                done.append({"card": card_id, "line": None})
        return {"approved": done, "skipped": skipped}


def branch_items(node):
    """{folder, card, line?} of everything waiting under a page node (Approve branch)."""
    found = [{"folder": node["folder"], "card": node["id"]}] if node["ai"] and not node["remove"] else []
    found += [{"folder": l["folder"], "card": l["card"], "line": l["id"]}
              for l in node["lines"] if l["needs_you"] and not l["remove"]]
    for child in node["children"]:
        found += branch_items(child)
    return found


def save_limits(app, limits=None, how_words=None):
    """Save changed limits and "that's how" words to the app's settings (never a rescan)."""
    changes = {}
    if limits is not None:
        merged = {**limits_from(settings_of(app)), **check_limits(limits)}
        changes["spec_limits"] = merged
    if how_words is not None:
        if not isinstance(how_words, list) or not all(isinstance(w, str) and w.strip() for w in how_words):
            raise ValueError("how_words must be a list of words")
        changes["spec_how_words"] = [w.strip() for w in how_words]
    if changes:
        app.write_settings(**changes)
