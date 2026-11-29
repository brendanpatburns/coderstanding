from pathlib import Path

from coderstanding.model import Edge, Graph, Location, Node
from coderstanding.scan import scan_repo
from coderstanding.notes import Notes, node_key
from coderstanding.stack import internal_deps, read_stack, split_image, unresolved_names
from fake_lang import FAKE
from helpers import edge, scan_fake
from test_gdscript import FIXTURE, MODULES

MISC = Path(__file__).parent / "fixtures" / "stack_misc"


def deps_by_id(stack):
    return {f"{d['kind']}:{d['name']}": d for d in stack["deps"]}


def test_godot_project_and_languages():
    stack = scan_repo(FIXTURE, modules=MODULES).stack
    assert stack["godot"] == [{
        "file": "project.godot", "name": "Fixture Game", "version": "4.5",
        "renderer": "forward_plus", "csharp": False, "main_scene": "res://scenes/main.tscn",
        "autoloads": {"Game": "res://autoload/game.gd"}}]
    assert stack["languages"] == {"gdscript": 8, "godot": 2}


def test_addon_is_one_outside_node_with_the_refs_into_it():
    graph = scan_repo(FIXTURE, modules=MODULES)
    node = graph.nodes["addon:fancy"]
    assert (node.kind, node.namespace, node.name) == ("external", "addon", "fancy")
    assert not any(n.file.startswith("addons/") for n in graph.nodes.values()
                   if n.kind != "external")
    assert edge(graph, "Player", "addon:fancy", "association").detail == ["field"]  # PhantomCam
    used = edge(graph, "Player", "addon:fancy", "dependency")  # preload("res://addons/...")
    assert {"load", "create"} <= set(used.detail)
    addon = deps_by_id(graph.stack)["addon:fancy"]
    assert (addon["version"], addon["title"], addon["author"]) == ("1.2", "Fancy Cam", "Someone")
    assert addon["used_by"] == ["Player"] and addon["refs"] == 3


def test_godot_api_is_counted_not_listed():
    graph = scan_repo(FIXTURE, modules=MODULES)
    api = deps_by_id(graph.stack)["godot-api:godot-api"]
    assert api["refs"] > 0 and "Player" in api["used_by"]
    assert "godot-api" not in graph.nodes and graph.stack["unresolved"]["refs"] == 0


def test_project_files_of_other_stacks():
    stack = scan_repo(MISC, modules=[FAKE]).stack
    assert stack["dotnet"] == [{
        "file": "game/Game.csproj", "sdk": "Godot.NET.Sdk/4.5.0", "framework": "net8.0",
        "packages": [{"name": "Newtonsoft.Json", "version": "13.0.3"},
                     {"name": "Serilog", "version": ""}],
        "project_refs": ["../lib/Lib.csproj"]}]
    deps = deps_by_id(stack)
    versions = {k: d["version"] for k, d in deps.items()}
    assert versions == {
        "nuget:Newtonsoft.Json": "13.0.3", "nuget:Serilog": "3.1.1",
        "npm:react": "^18.3.1", "npm:@scope/ui": "1.0.0", "npm:vitest": "2.0.0",
        "pip:numpy": "==2.1.0", "pip:requests": ">=2.31", "pip:PyYAML": ">=6",
        "pip:pytest": "",
        "image:node": "22-slim", "image:registry.local:5000/base/runtime": "",
        "image:nginx": "1.29-alpine", "image:postgres": "16",
        "submodule:vendor/lib": "",
    }
    assert deps["npm:vitest"]["dev"] is True
    assert deps["submodule:vendor/lib"]["url"] == "https://example.com/lib.git"


def test_split_image():
    assert split_image("python:3.12-slim") == ("python", "3.12-slim")
    assert split_image("host:5000/img") == ("host:5000/img", "")
    assert split_image("img@sha256:abc") == ("img", "")


def outside_ref(node, label, line=1):
    node.add_external(Edge(node.id, label, "dependency", ["call"],
                           at=[Location(node.file, line)]))


def test_outside_refs_map_to_packages():
    graph = Graph()
    cs = Node("Save", "Save", "class", "csharp", "a.cs", imports=["System", "Serilog.Core"])
    py = Node("tool", "tool", "module", "python", "t.py")
    js = Node("app", "app", "module", "javascript", "a.js")
    for node in (cs, py, js):
        graph.add_node(node)
    outside_ref(cs, "Newtonsoft.Json.JsonConvert")
    outside_ref(py, "numpy.linalg")
    outside_ref(py, "yaml")  # PyYAML's import name differs: stays unresolved
    outside_ref(js, "@scope/ui/button")
    read_stack(MISC, graph)
    assert ("Save", "nuget:Newtonsoft.Json", "dependency") in graph.edges
    assert graph.edges[("Save", "nuget:Serilog", "dependency")].detail == ["import"]
    assert ("tool", "pip:numpy", "dependency") in graph.edges
    assert ("app", "npm:@scope/ui", "dependency") in graph.edges
    assert graph.nodes["npm:@scope/ui"].kind == "external"
    assert "npm:react" not in graph.nodes  # unused packages stay in the stack block only
    assert graph.stack["unresolved"] == {"refs": 1, "top": [("yaml", 1)]}


def test_resolver_keeps_file_imports_on_nodes(tmp_path):
    graph = scan_fake(tmp_path, {"a.fk": "using Lib.Core\nusing Other\ntype A class\n"})
    assert graph.nodes["A"].imports == ["Lib.Core", "Other"]


def test_python_standard_library_is_not_unresolved():
    graph = Graph()
    py = Node("tool", "tool", "module", "python", "t.py")
    graph.add_node(py)
    for label in ("json", "pathlib.Path", "str", "mystery"):
        outside_ref(py, label)
    read_stack(MISC, graph)
    assert graph.stack["unresolved"] == {"refs": 1, "top": [("mystery", 1)]}


def test_outside_names_are_not_unresolved():
    graph = Graph()
    py = Node("tool", "tool", "module", "python", "t.py")
    graph.add_node(py)
    for label in ("bpy", "mathutils.Vector", "models/hero.GLB", "mystery"):
        outside_ref(py, label)
    read_stack(MISC, graph)
    assert graph.stack["unresolved"] == {"refs": 1, "top": [("mystery", 1)]}
    assert graph.stack["outside"]["refs"] == 3


def test_platform_standard_and_asset_names_are_not_unresolved():
    graph = Graph()
    kotlin = Node("Svc", "Svc", "class", "kotlin", "S.kt")
    node_js = Node("srv", "srv", "module", "javascript", "s.js")
    godot = Node("main", "main", "script", "gdscript", "main.gd")
    for node in (kotlin, node_js, godot):
        graph.add_node(node)
    for label in ("android.media.AudioRecord", "ShortArray", "Synchronized", "mystery.Thing"):
        outside_ref(kotlin, label)
    for label in ("node:fs/promises", "node:path", "mystery"):
        outside_ref(node_js, label)
    outside_ref(godot, "assets/shaders/tint.gdshader")
    read_stack(MISC, graph)
    assert graph.stack["unresolved"]["refs"] == 2
    assert graph.stack["outside"]["refs"] == 1


def test_unresolved_names_add_up_a_name_seen_as_several_line_kinds():
    node = Node("Svc", "Svc", "class", "kotlin", "S.kt")
    for kind, count in (("dependency", 4), ("association", 3)):
        node.add_external(Edge("Svc", "okhttp3.Mystery", kind,
                               at=[Location("S.kt", n) for n in range(count)]))
    assert unresolved_names(node) == {"okhttp3.Mystery": 7}



def two_part_graph():
    graph = Graph()
    for node_id, file in (("A1", "alpha/one.x"), ("A2", "alpha/two.x"), ("B1", "beta/one.x"),
                          ("B2", "beta/two.x")):
        graph.add_node(Node(node_id, node_id, "class", "x", file, level=1))
    graph.add_edge(Edge("A1", "A2", "dependency"))  # inside one part: left out
    graph.add_edge(Edge("A1", "B1", "dependency"))
    return graph


def test_internal_deps_group_imports_and_loaded_by_links_by_part():
    graph = two_part_graph()
    notes = Notes()
    notes.set(node_key("B2"), "claude", {"loaded_by": ["A2"], "loaded_how": "by name"})
    assert internal_deps(graph, notes) == [
        {"from": "alpha", "to": "beta", "import": 1, "loaded": 1, "links": 2, "modules": ["B1", "B2"]}]


def test_internal_deps_empty_for_one_part_or_root_files():
    graph = Graph()
    for node_id, file in (("A", "pkg/a.x"), ("B", "pkg/b.x"), ("C", "root.x")):
        graph.add_node(Node(node_id, node_id, "class", "x", file, level=1))
    graph.add_edge(Edge("A", "B", "dependency"))
    graph.add_edge(Edge("C", "A", "dependency"))
    assert internal_deps(graph, Notes()) == []
