"""Branch diff (docs/DESIGN.md 7i): how a code branch's structure differs from the base's.

Compares two saved maps, the base's (main) and a branch worktree's (apps.worktree_app), each
refreshed like any reading command does. Reports classes/modules added, removed and changed,
links (class to class lines) added and removed, spec lines whose linked code changed or went
away, and test functions added and removed. One pure comparison (`diff_graphs`), one place that
finds and maps the two checkouts (`compare_branch`); the CLI and `GET /api/diff` both use them.
"""

from collections import Counter
import io
import tarfile
import tempfile
from pathlib import Path

from . import worktrees
from .apps import App, AppError, load_graph, refresh_map, worktree_app
from .cache import SCANNER_VERSION
from .cards import open_cards
from .filewalk import git_output
from .graph_json import write_graph
from .model import FUNCTION_KINDS
from .notes import node_key
from .scan import scan_repo
from .testcode import function_role, is_runnable_test, is_test
from .views import unique_namer


def own_nodes(graph):
    """id -> node of the repo's own non-test code (outside names, test code and empty file-level
    modules, which only mirror the classes their file declares, are left out)."""
    return {i: n for i, n in graph.nodes.items()
            if n.kind != "external" and not is_test(n) and (n.kind != "module" or n.lines or n.members)}


def node_entry(graph, node_id, name_of):
    node = graph.nodes[node_id]
    return {"id": node_id, "name": name_of(node_id), "kind": node.kind, "file": node.file, "lines": node.lines}


def member_names(node):
    return {m.name for m in node.members}


def changed_entry(base_graph, branch_graph, node_id, name_of):
    """The change of a class in both maps (None when it is the same): members added and removed,
    file moved, size change, and `edited` when its code's fingerprint differs."""
    before, after = base_graph.nodes[node_id], branch_graph.nodes[node_id]
    key = node_key(node_id)
    edited = base_graph.fingerprints.get(key) != branch_graph.fingerprints.get(key)
    entry = {**node_entry(branch_graph, node_id, name_of),
             "members_added": sorted(member_names(after) - member_names(before)),
             "members_removed": sorted(member_names(before) - member_names(after)),
             "moved_from": before.file if before.file != after.file else "",
             "lines_before": before.lines, "edited": edited}
    same = not (entry["members_added"] or entry["members_removed"] or entry["moved_from"]
                or before.lines != after.lines or edited)
    return None if same else entry


def link_pairs(graph, nodes):
    """(from id, to id) -> sorted kinds, for the lines between the repo's own classes."""
    pairs = {}
    for edge in graph.edges.values():
        if edge.from_id in nodes and edge.to in nodes and edge.from_id != edge.to:
            pairs.setdefault((edge.from_id, edge.to), set()).add(edge.kind)
    return {pair: sorted(kinds) for pair, kinds in pairs.items()}


def link_entry(pair, kinds, name_of):
    return {"from": pair[0], "to": pair[1], "from_name": name_of(pair[0]), "to_name": name_of(pair[1]), "kinds": kinds}


def test_functions(graph):
    """Test function id (`<class id>#<name>`) -> its file, for the runnable test files."""
    return {f"{node_id}#{m.name}": node.file for node_id, node in graph.nodes.items()
            if is_test(node) and is_runnable_test(node.file)
            for m in node.members if m.kind in FUNCTION_KINDS and function_role(m.name) == "test"}


def touched_spec_lines(base_cards, branch_cards):
    """Spec lines whose linked code changed or disappeared: [{card, line, text, links: [{target,
    state}]}], state `changed` (the code's fingerprint differs) or `removed` (the base had the code,
    the branch has not). Links the base never had are new code, not a change."""
    found = []
    for card in sorted(branch_cards.cards.values(), key=branch_cards.tree_key):
        for line in card.lines:
            links = []
            for target in line.links:
                base_key = base_cards.target_key(target)
                if base_key is None:
                    continue
                branch_key = branch_cards.target_key(target)
                if branch_key is None:
                    links.append({"target": target, "state": "removed"})
                elif base_cards.graph.fingerprints.get(base_key) != branch_cards.graph.fingerprints.get(branch_key):
                    links.append({"target": target, "state": "changed"})
            if links:
                found.append({"card": card.id, "title": card.title, "line": line.id,
                              "text": f"{line.kw} {line.text}", "links": links})
    return found


def diff_graphs(base_graph, branch_graph, base_cards, branch_cards):
    """The branch's structure against the base's, as one JSON-ready dict (summary first)."""
    base_nodes, branch_nodes = own_nodes(base_graph), own_nodes(branch_graph)
    base_name, branch_name = unique_namer(base_graph), unique_namer(branch_graph)
    added = [node_entry(branch_graph, i, branch_name) for i in sorted(branch_nodes.keys() - base_nodes.keys())]
    removed = [node_entry(base_graph, i, base_name) for i in sorted(base_nodes.keys() - branch_nodes.keys())]
    changed = [entry for i in sorted(base_nodes.keys() & branch_nodes.keys())
               if (entry := changed_entry(base_graph, branch_graph, i, branch_name))]
    base_links, branch_links = link_pairs(base_graph, base_nodes), link_pairs(branch_graph, branch_nodes)
    links_added = [link_entry(pair, branch_links[pair], branch_name) for pair in sorted(branch_links.keys() - base_links.keys())]
    links_removed = [link_entry(pair, base_links[pair], base_name) for pair in sorted(base_links.keys() - branch_links.keys())]
    base_tests, branch_tests = test_functions(base_graph), test_functions(branch_graph)
    tests_added = [{"id": i, "file": branch_tests[i]} for i in sorted(branch_tests.keys() - base_tests.keys())]
    tests_removed = [{"id": i, "file": base_tests[i]} for i in sorted(base_tests.keys() - branch_tests.keys())]
    spec_lines = touched_spec_lines(base_cards, branch_cards)
    summary = {"classes_added": len(added), "classes_removed": len(removed), "classes_changed": len(changed),
               "links_added": len(links_added), "links_removed": len(links_removed),
               "spec_lines_touched": len(spec_lines),
               "tests_added": len(tests_added), "tests_removed": len(tests_removed)}
    return {"summary": summary, "summary_text": summary_text(summary),
            "classes": {"added": added, "removed": removed, "changed": changed},
            "links": {"added": links_added, "removed": links_removed},
            "spec_lines": spec_lines, "tests": {"added": tests_added, "removed": tests_removed}}


def summary_text(summary):
    """`+3 classes · −1 link · 4 spec lines touched · +2 tests`: only what is not zero."""
    def count(number, word, plural=None):
        return f"{number} {word if number == 1 else plural or word + 's'}"
    parts = [f"+{count(summary['classes_added'], 'class', 'classes')}" if summary["classes_added"] else "",
             f"−{count(summary['classes_removed'], 'class', 'classes')}" if summary["classes_removed"] else "",
             f"~{summary['classes_changed']} changed" if summary["classes_changed"] else "",
             f"+{count(summary['links_added'], 'link')}" if summary["links_added"] else "",
             f"−{count(summary['links_removed'], 'link')}" if summary["links_removed"] else "",
             f"{count(summary['spec_lines_touched'], 'spec line')} touched" if summary["spec_lines_touched"] else "",
             f"+{count(summary['tests_added'], 'test')}" if summary["tests_added"] else "",
             f"−{count(summary['tests_removed'], 'test')}" if summary["tests_removed"] else ""]
    return " · ".join(p for p in parts if p) or "no structure changes"


def mapped(app):
    """The app's (main or worktree) map, refreshed when its files changed, and its graph."""
    refresh_map(app)
    return load_graph(app)


def checkout_root(app, repo=None, branch=None):
    """The checkout folder named by a worktree path (`repo`) or a branch name: a plain
    AppError says when a branch is not checked out (nothing is checked out or written)."""
    if repo:
        return Path(repo).resolve()
    found = worktrees.checkouts(app.root)
    if branch not in found:
        have = ", ".join(sorted(found)) or "none"
        raise AppError(f"branch {branch} has no checkout (worktree) in {app.name}'s repo; "
                       f"checked out: {have}. Check it out as a worktree first, or pass --repo")
    return found[branch]


def merge_base_commit(base_root, branch_root):
    """The commit where the branch split from the base (`git merge-base`, a read-only git call:
    git's packed objects cannot be walked from its files), else None."""
    base_head, branch_head = worktrees.head_commit(base_root), worktrees.head_commit(branch_root)
    out = git_output(base_root, "merge-base", base_head, branch_head) if base_head and branch_head else None
    return out.decode().strip() if out else None


def commit_map(app, base_root, commit):
    """The graph of a commit's files, kept in `<data>/basemaps/<commit>/` (a commit never changes,
    so it is scanned once). The files are unpacked from `git archive` into a temp folder that is
    removed afterwards: no checkout, no worktree, nothing of the user's is touched."""
    folder = app.data / worktrees.BASE_MAPS_DIR / commit[:12]
    if (folder / "graph.json").exists():
        try:
            graph = load_graph(App(app.name, base_root, app.data, folder))
            if graph.scanner_version == SCANNER_VERSION:
                return graph
        except AppError:
            pass
    archive = git_output(base_root, "archive", commit)
    if archive is None:
        raise AppError(f"cannot read commit {commit[:12]} of {app.name}'s repo")
    top = worktrees.checkout_top(app.root)
    with tempfile.TemporaryDirectory(prefix="coderstanding-base-") as temp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(temp, filter="data")
        graph = scan_repo(Path(temp) / app.root.relative_to(top), cache_dir=folder / "cache", **app.scan_settings())
    write_graph(graph, folder / "graph.json")
    (folder.parent / ".gitignore").write_text("*\n", encoding="utf-8")
    return graph


def compare_branch(app, repo=None, branch=None, base="main", against_now=False):
    """The diff of a branch (a worktree path or a branch name; the registered app is the base's
    map owner) against `base`: by default against the merge base (what the branch changed since it
    split off, like a three-dot compare), with `against_now` against the base's current map.
    Dict with `base`, `branch` (name, root) and the diff_graphs data."""
    if not repo and not branch:
        raise AppError("diff needs a branch: --branch NAME or --repo <worktree path>")
    branch_root, base_root = checkout_root(app, repo, branch), checkout_root(app, branch=base)
    branch_app, base_app = worktree_app(app, branch_root), worktree_app(app, base_root)
    if branch_app.root == base_app.root:
        raise AppError(f"{branch_app.root} is the base checkout ({base}): nothing to compare")
    commit = None if against_now else merge_base_commit(base_root, branch_root)
    base_graph = commit_map(app, base_root, commit) if commit else mapped(base_app)
    branch_graph = mapped(branch_app)
    base_cards = open_cards(branch_app, base_graph, base_app.load_notes(), "spec")
    branch_cards = open_cards(branch_app, branch_graph, branch_app.load_notes(), "spec")
    return {"app": app.name,
            "base": {"name": base, "root": str(base_app.root), "commit": commit or worktrees.head_commit(base_root),
                     "mode": "merge-base" if commit else "now"},
            "branch": {"name": worktrees.branch_of(branch_root) or "(detached)", "root": str(branch_app.root)},
            **diff_graphs(base_graph, branch_graph, base_cards, branch_cards)}
