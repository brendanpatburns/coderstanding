from pathlib import Path

from coderstanding.languages.python import PythonModule
from coderstanding.scan import scan_repo
from helpers import edge

FIXTURE = Path(__file__).parent / "fixtures" / "python_basic"


def edges(graph, kind):
    return {(f, t) for (f, t, k) in graph.edges if k == kind}


def scan():
    return scan_repo(FIXTURE, modules=[PythonModule()])



def test_module_ids_and_class_children():
    graph = scan()
    assert {"main", "shop", "shop.util", "shop.models", "shop.cart"} <= set(graph.nodes)
    assert graph.nodes["shop.cart"].kind == "module"
    assert graph.nodes["shop.cart.Cart"].kind == "class"
    assert graph.nodes["main"].flags == ["script-main", "entry"]


def test_protocol_becomes_interface_and_realization():
    graph = scan()
    assert graph.nodes["shop.models.Priced"].kind == "interface"
    assert ("shop.cart.Cart", "shop.models.Priced") in edges(graph, "realization")


def test_generalization():
    assert ("shop.models.Gift", "shop.models.Item") in edges(scan(), "generalization")


def test_composition_association_and_field_calls():
    graph = scan()
    assert ("shop.cart.Cart", "shop.models.Item") in edges(graph, "composition")
    assert ("shop.cart.Cart", "shop.models.Receipt") in edges(graph, "association")
    held = edge(graph, "shop.cart.Cart", "shop.cart.Ledger", "composition")
    assert [c.member for c in held.calls] == ["record"]
    assert ("shop.models.Receipt", "shop.models.Item") in edges(graph, "association")


def test_class_level_annotation_folds_into_composition():
    graph = scan()
    assert ("shop.cart.Cart", "shop.cart.Ledger") not in edges(graph, "association")


def test_imports_relative_and_absolute():
    graph = scan()
    deps = edges(graph, "dependency")
    assert ("shop.models", "shop.util") in deps
    assert ("shop.cart", "shop.models.Item") in deps
    assert ("main", "shop.cart") in deps


def test_calls_to_imported_names_and_modules():
    graph = scan()
    assert ("shop.cart.Cart", "shop.util") in edges(graph, "dependency")
    assert ("shop.models.Item", "shop.util") in edges(graph, "dependency")
    call = edge(graph, "shop.models.Item", "shop.util", "dependency")
    assert [c.member for c in call.calls] == ["format_price"]
    assert ("main", "shop.cart.Cart") in edges(graph, "dependency")


def test_type_hints_are_dependencies():
    graph = scan()
    assert "param" in edge(graph, "shop.cart.Cart", "shop.models.Item", "dependency").detail
    assert ("shop.cart.Cart", "shop.cart.Cart") in edges(graph, "dependency")  # internal call


def test_outside_names_become_external_refs():
    node = scan().nodes["shop.cart"]
    assert ("shop.cart", "os", "dependency") in node.external_refs
    cart = scan().nodes["shop.cart.Cart"]
    assert ("shop.cart.Cart", "os", "dependency") in cart.external_refs
    assert cart.external_refs[("shop.cart.Cart", "os", "dependency")].calls[0].member == "getcwd"


def test_from_member(tmp_path):
    (tmp_path / "util.py").write_text("def go(): pass\nclass Foo: pass\n")
    (tmp_path / "m.py").write_text("""from util import go, Foo
go()
class A(Foo):
    held: Foo
    def run(self, p: Foo):
        go()
        f = lambda: go()
    async def later(self):
        go()
""")
    from coderstanding.language import FileContext
    result = PythonModule().parse(FileContext(tmp_path, "m.py"))
    found = [(r.detail, r.call, r.from_member) for r in result.refs
             if r.detail not in ("import",) and r.kind != "generalization"]
    assert ("call", "go", None) not in found
    assert ("call", "go", "<init>") in found
    assert ("field", "", "<field>") in found
    assert ("param", "", "run") in found
    assert found.count(("call", "go", "run")) == 2  # incl. the lambda
    assert ("call", "go", "later") in found
    assert [r.from_member for r in result.refs if r.kind == "generalization"] == [None]


def test_class_size_is_its_span(tmp_path):
    (tmp_path / "m.py").write_text("import os\n\n\nclass A:\n    def f(self):\n        pass\n\n\nX = 1\n")
    graph = scan_repo(tmp_path, modules=[PythonModule()], use_cache=False)
    assert (graph.nodes["m.A"].lines, graph.nodes["m.A"].span) == (3, True)
    assert (graph.nodes["m"].lines, graph.nodes["m"].span) == (6, False)
    assert graph.nodes["m"].file_lines == 9


def scan_files(root, files):
    for name, source in files.items():
        (root / name).write_text(source)
    return scan_repo(root, modules=[PythonModule()], use_cache=False)


def test_classes_handed_to_calls_are_used(tmp_path):
    """`Hub(Api)`, `type("B", (Handler,), {})`, `key=Foo`: a framework makes the instances."""
    graph = scan_files(tmp_path, {
        "server.py": "from hub import Hub\nclass Api: pass\nclass Handler: pass\n"
                     "def serve():\n    Hub(Api, kind=Handler)\n"
                     "    return type('Bound', (Handler,), {})\n",
        "hub.py": "class Hub: pass\n"})
    assert edge(graph, "server", "server.Api", "dependency").detail == ["arg"]
    assert "arg" in edge(graph, "server", "server.Handler", "dependency").detail
    assert {"kind": "unused"} not in graph.nodes["server.Handler"].warnings


def test_own_class_decorator_is_a_ref(tmp_path):
    graph = scan_files(tmp_path, {
        "registry.py": "def register(cls):\n    return cls\n",
        "shell.py": "from registry import register\nfrom dataclasses import dataclass\n"
                    "@register\nclass ShellModule: pass\n@dataclass\nclass Point: pass\n"})
    assert edge(graph, "shell.ShellModule", "registry", "dependency").detail == ["decorator"]
    assert {"kind": "unused"} not in graph.nodes["shell.ShellModule"].warnings


def test_import_guarded_by_import_error_is_optional(tmp_path):
    """`try: import PyQt6 except ImportError: import PySide6`: PyQt6 may be missing."""
    graph = scan_files(tmp_path, {"tray.py": (
        "try:\n    from PyQt6.QtCore import QTimer\nexcept ImportError:\n    from PySide6.QtCore import QTimer\n"
        "try:\n    import yaml\nexcept OSError:\n    pass\n")})
    refs = {edge.to: edge.detail for edge in graph.nodes["tray"].external_refs.values()}
    assert refs["PyQt6.QtCore.QTimer"] == ["optional-import"]
    assert refs["PySide6.QtCore.QTimer"] == refs["yaml"] == ["import"]
    assert [w for w in graph.nodes["tray"].warnings if w["kind"] == "unresolved"] == \
        [{"kind": "unresolved", "count": 2}]  # PySide6 and yaml: no dependency file names them


def test_imports_of_the_root_package_name_resolve(tmp_path):
    """The repo root is a package (`mypkg/__init__.py`): `mypkg.x.y` is module `x.y`."""
    root = tmp_path / "mypkg"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_work.py").write_text(
        "import mypkg\nfrom mypkg.work import process\n\ndef test_it():\n    process()\n")
    graph = scan_files(root, {"__init__.py": "", "work.py": "def process():\n    pass\n"})
    found = edges(graph, "dependency")
    assert ("test_work", "work") in found and ("test_work", "__init__") in found
