# Coderstanding: design

Status: design agreed 2026-10-29; building milestone 1.

## 1. Goal

A local tool that scans a code base and shows its classes and how they connect, as a graph
you can read at different levels of detail.

- A **scanner** script reads a repo and writes a graph file.
- A **viewer** (local web page) draws the graph.
- A **depth ruler** (one column per level) hides detail classes. When a class is hidden, connections that
  pass through it still show, as one connection between the visible classes on each end.
- Every connection is **directional** and can carry **your own text** explaining what it is.
  This matters most for the high-level connections.
- Two **views**: *All types* (classes and interfaces) and *Concrete* (only concrete classes;
  connections through an interface read "as IFoo").

- **Zoom**: pick a connection and see only its two ends plus one level more detail
  between them; connections leaving that set show faded at the edge.
- **Specs**: a collapsible sidebar of specs in nested boxes (epics and sub-epics). Specs can
  have classes attached, and both you and Claude can search them.
- **Stack & deps tab**: the tech stack (languages, engine, runtimes, build tools) and every
  external dependency, with which classes use it.
- **Slim text output** for Claude: `coderstanding graph mygame 1` prints the top level in a few
  lines; `coderstanding zoom mygame GameEngine VFX` drills into one connection. Claude reads the
  structure without opening files, which saves tokens. The viewer and the CLI show exactly the
  same views because they share one view engine.

C# and Godot (GDScript, C# Godot scripts, scenes, `project.godot`) are supported from the
first version, plus Python and JavaScript/TypeScript so Coderstanding can scan itself, and
C/C++ and HTML so it can scan large C/C++ code bases.

**Test grounds**: Coderstanding itself (Python + JS), a Godot game (GDScript, ~200 scripts) and
an addon for it kept in another repo (GDScript). C# has no real repo yet, so it is tested on small
made-up fixtures.

Example: `GameEngine` uses `Viewport`, which uses `Renderer`, which pushes to `IEffectSink`,
which `VFX` implements. At the top level only `GameEngine` and `VFX` show, with one hollow (outlined)
connection `GameEngine ⇢ VFX` "via Viewport, Renderer, IEffectSink", and you can write
"drives rendering, which triggers effects" on it.

## 2. Concepts

**Node**: one type. Kinds: `class`, `interface`, `struct`, `record`, `enum`, `script`
(a GDScript file with no `class_name`), `inner` (inner/nested class), `module` (a Python or
JS/TS file; its top-level functions are its members, and its classes are `composition`
children of it), `scene`, `external`. Flags: `abstract`,
`static`, `singleton`, `autoload`, `partial`.

**Edge**: a directed connection `from → to`. Its `kind` uses the standard UML relationship
names, and `detail` says how the code makes it:

| kind | meaning | sources | detail |
|---|---|---|---|
| `generalization` | inherits from a base class | C# `: Base`, GDScript `extends` | |
| `realization` | implements an interface | C# `: IFoo` | |
| `composition` | owns the part; the part lives and dies with it | field set by `new` in the owner, `.tscn` child node / instanced sub-scene | `field`, `scene-child` |
| `association` | holds a lasting reference it did not create | field/property/`var` of that type, `@export` | `field`, `export` |
| `dependency` | uses it without holding it | parameter, return, local, generic arg, static or autoload call, `new` not stored, `preload`/`load` | `call`, `create`, `param`, `return`, `local`, `load` |
| `signal` | listens to its signals/events (Godot signal, C# event; not a UML kind) | `.tscn [connection]`, `x.sig.connect()`, C# `+=` | signal name |

Calls on a held field add `call` to that `association`/`composition` edge's details rather
than making a second edge. UML **aggregation** (shared whole-part) can't be told apart from
association by reading code, so the scanner never emits it; you can set it on an edge in notes.

Several edges of different kinds between the same pair are merged into one drawn connection
that lists its kinds. **Calls** are kept too: every member one class calls on another
(`push_effect`, `clear_effects`, `JsonConvert.DeserializeObject`, signal → handler), with a
count and code locations. Many calls are still one line; the line shows the first few names
and the details panel lists them all. Each edge keeps its source locations (file:line) so the viewer can show
"where in the code".

**Level**: an integer per node, 1 = top level. The depth ruler shows nodes with
`level <= chosen level`. The scanner guesses levels; you override them. Each app can name its
levels and set how many there are (`levels: {count, names}` in its `settings.json`, edited with
the viewer's "Levels…" panel or `coderstanding settings levels=Domains,App,Systems`; saving never
rescans). Classes deeper than the last level count as the last level (one clamp, in the view
engine's level lookup). Text headers print the name next to the number (`L2 Systems`).

**Note**: your additions: per node and per edge a short **hint** (shown on the line) and an
optional long **description** (shown in the details panel), plus level overrides, interface
bindings, singleton flags, and domains.

**Outside node**: one node per external package or addon (section 8), drawn as a rounded
box. Its lines in and out carry calls like any other line.

**Domain**: a named card grouping classes into a broad area ("Engine", "Networking",
"Audio"). Not a folder tree, just the general idea. See section 6b.

**View**: what you see for a given (level, all/concrete, optional zoom). Computed by the
**view engine** from graph + notes. Every consumer (viewer, text CLI) asks the engine; none
computes views itself.

## 3. Architecture

```
repo ──scan──> graph.json ─┐                 ┌─> server ──JSON──> viewer (browser) ──edits──> notes.jsonl
                           ├─> view engine ──┤
           notes.jsonl ───┘                 └─> text CLI ──slim text──> you / Claude
```

- **Scanner**: Python 3 CLI, parsing with tree-sitter (`tree-sitter`, `tree-sitter-c-sharp`,
  `tree-sitter-gdscript`). Writes `graph.json`. Never writes notes.
- **View engine**: one Python module. Takes graph + notes + (level, view, zoom) and returns
  the visible nodes, direct and derived edges, faded outside edges, and hints. This is the
  only place that logic lives.
- **Server**: `coderstanding serve <app> [--port 8517] [--data DIR]` scans, then serves the
  viewer on 127.0.0.1. Routes: `GET /api/view?level=&view=&hide=&external=&test=&zoom_from=&zoom_to=&zoom_level=&via=&expand=`
  (engine output as JSON; `via` and `expand` repeat; `expand` opens classes into functions, `*` = all, adds
  `expanded` and `fanout`, section 12c; `test=1` shows test code, default 0), `GET /api/text?<same>&select=<id|A→B|id#fn>`
  (plain slim text of that view, first line the `coderstanding view` command, section 11), `GET /api/node/<id>`, `GET /api/stack`,
  `GET /api/meta` (levels, statuses, tags in use, warning help texts),
  `GET/PUT /api/layout`, `PUT /api/notes` (`{key, fields:{hint,description,status,tags,rules,review}}`, written as `you` (human), empty string clears, tags as a list or `a, b` text, returns the merged note), `POST /api/notes/accept` (`{key, fields:[...]}` turns AI drafts into yours); keys are `node:<id>` / `node:<id>#<function>` / `edge:<from>→<to>`, 400 if they name nothing in the graph. Python stdlib
  `http.server`, no deps. A slider move is one local request, fast enough.
- **Viewer**: static HTML/JS, Cytoscape.js with the ELK layered layout (left-to-right flow
  suits directed graphs). Draws what the engine returns; no graph logic of its own.
- **Text CLI**: prints engine output in the slim format (section 9).

Files live in the scanned repo under `.coderstanding/`:
- `graph.json`: generated, safe to delete, should be gitignored in that repo.
- `notes.jsonl`, `layout.json`, `specs/*.md`: yours, meant to be committed with the code so
  hints, levels, layout and specs travel with it. All are one item per line (or file) and
  sorted, so parallel branches merge cleanly.

### Why tree-sitter over Roslyn

Roslyn would resolve C# types exactly, but it is C# only, needs the project to restore and
build, and does nothing for GDScript. Tree-sitter parses every language the same way, works on
broken or half-written code, and needs no build. We resolve type names ourselves (section 4.1),
which is enough because we only care about types defined inside the repo. If C# resolution
turns out too weak on real projects, a Roslyn-based C# reader can replace the C# language
module later without touching anything else.

## 4. Scanner

```
coderstanding add <app> <path>        register a repo under a short name
coderstanding scan <app|path>
coderstanding serve <app> [--port 8517]
coderstanding graph <app> [level] [--concrete]
coderstanding zoom <app> <from> <to> [--concrete]
coderstanding node <app> <name> [level]
coderstanding specs <app> [level | query] [--zoom <id>]
coderstanding spec <app> <id>
coderstanding deps <app> [name]
coderstanding curate <app>            classes needing levels/domains/hints, compact
coderstanding set <app> <id> key=value ... | --file <batch>
```

Registered apps live in `~/.config/coderstanding/apps.json` (name → path). **Manual refresh in the viewer**
(decided 2026-10-30 by the user): the server and viewer never scan by themselves; they read the
saved `graph.json`. **Text commands never answer from a stale map** (2026-11-01, trial: `uses` said 0 from an old
map): `open_app` compares the files' signature (names, sizes, mtimes + scan settings, recorded at
each scan in `worktree.json` in the map folder) and rescans incrementally first when it changed,
with one stderr line; if it cannot (read-only data, missing folder) it prints "map is older than
the files (N changed): rescan". Cost: about 3 ms for 200 files, 30 ms for 1800. A project is scanned by the viewer's Refresh (`POST /api/rescan`), by
`coderstanding rescan <app>`, or when it is added in the viewer. A project with no graph says "never
scanned: press Refresh"; one written by an older scanner still loads with a note ("made by an older scanner: press
Refresh"; only an unknown graph.json format refuses). `coderstanding add` does the first scan. The server only
`stat`s `graph.json` per request to pick up a finished rescan; it never walks the repo, so the
helper (which has no console on Windows) starts `git` only for a scan. Every child process
(git, the rescan child, taskkill) starts through `procs.py` so no console window opens.
The helper is a single instance: it binds its port exclusively, `serve` exits if a helper
already answers, and `helper install|start` start none when one does. Under systemd socket
activation systemd owns the port and starts at most one service; `serve` adopts the passed socket
(LISTEN_FDS/LISTEN_PID, fd 3, loopback only) and skips the "already running" check, which would
otherwise wait on its own socket.

Layout: one module per language, all producing the same model; shared steps are their own
modules (see `docs/COMPONENTS.md` once built).

1. Find files (`*.cs`, `*.gd`, `*.tscn`, `project.godot`, `*.py`, `*.js`/`*.ts`,
   `*.c`/`*.h`/`*.cc`/`*.cpp`/`*.cxx`/`*.hh`/`*.hpp`, `*.html`), skipping `.godot/`, `bin/`, `obj/`,
   `addons/` (configurable), and anything gitignored.
2. Each language module parses its files into **declarations** (types with kind, flags,
   namespace, base list, members with type names) and **raw references** (type name + edge
   kind + location).
3. **Resolver** (shared) turns raw type names into node ids.
4. **Godot project reader** adds autoloads, main scene, scene edges.
5. **Stack reader** collects tech stack and external dependencies (section 8).
6. **Level guesser** makes a rough first guess (section 4.5).
7. Write `graph.json` (nodes, edges, and a `stack` block).

### 4.0 Speed on big repos

- **Per-file cache**: each file's parse result (declarations + raw refs) is cached in
  `.coderstanding/cache/` keyed by path + content hash + scanner version. A rescan only
  re-parses changed files, then re-runs resolve/levels (cheap, whole-graph), so a manual Refresh stays fast.
  Nothing rescans by itself (0.2.2): commands read the saved graph.
- **Parallel first scan**: files are parsed in a process pool (one worker per core).
- **Viewer cap**: past ~1500 visible boxes the viewer asks you to raise the level or zoom
  instead of drawing everything.

### 4.1 Name resolution (shared)

- Only types declared in the repo become nodes. References to outside types (`System.*`,
  Godot API like `Node3D`) are not nodes; they go to the stack reader (section 8), and the base class name is kept on the node as
  info (`extends Node3D`).
- C#: resolve a name by current namespace and parents, then `using` directives, then
  global. Partial classes across files merge into one node. Nested types get ids
  `Outer.Inner`.
- GDScript: `class_name` names are global. Path references (`extends "res://x.gd"`,
  `preload("res://x.gd")`) resolve by path. Autoload names resolve to the autoload's script.
- A class or module referring to itself (own-function calls, a field of its own type) keeps that
  as an edge from the node to itself. Own-function calls (`Ref.own_call`): a module's functions
  calling each other (Python, JS/TS, C, shell) and `self.x()` / `this.x()` / plain method calls
  in a class (Python, JS/TS, C++, GDScript). Views, levels and warnings (hubs, cycles, god
  classes) ignore self edges; the function fan-out shows their calls inside an open class, and
  impact/ripple/`tests --diff` walk them function by function. An inheritance self reference is dropped.
- Ambiguous name → edge kept, marked `"unsure": true`, viewer marks it with a `?`.

### 4.2 C# (plain and Godot)

- Declarations: class, interface, struct, record, enum, nested types; `abstract`, `static`,
  `partial`.
- Edges: base list (`generalization` / `realization`, decided by whether the target is an
  interface), field and property types (`composition` when the owner assigns `new T()` to
  it, else `association`), member calls through a field (detail `call`), parameter/return/
  local/generic types, static calls, and `new T()` not stored (`dependency`),
  `event += handler` (`signal`).
- Singleton hint: `public static T Instance` (or `Singleton`) on type `T`.
- Godot C#: `GetNode<T>()` → `uses T`, `[Signal]` delegates listed on the node,
  `GD.Load<PackedScene>("res://...")` → `dependency` (detail `load`).

### 4.2b Java

- Declarations: class, interface, enum, record, annotation type (kind `interface`), nested types
  (`inner` for classes); ids are `package.Class` and `package.Outer.Inner` (`model.child_id`),
  the scheme the Kotlin reader shares, so mixed Java/Kotlin projects link through the shared
  resolver with no language-specific code. Methods, constructors and fields are members (methods
  with start/end lines). Anonymous classes and lambdas count as their enclosing method.
- Edges follow C#: `extends`/`implements` (`generalization`, `realization` when the target is an
  interface), field types (`composition` for `new T()` or assignment of one, else `association`),
  one ref per type name in parameters, returns, `throws`, generic arguments, locals, casts and
  annotations (arrays, generics, wildcards stripped; `java.lang` names skipped), `new T()`, calls
  through a held field (detail `call`) and static calls `T.m()`. Every ref has `from_member`
  (`<field>`, `<init>` for initializers and static blocks).
- Imports: a single-type import is a file alias, `pkg.*` and `import static pkg.T.*` are
  import prefixes, `import static pkg.T.m` makes an unqualified `m()` a call on `T`. Same-package
  names resolve through the package scope chain, as C# namespaces do. Unresolved imports stay
  outside names (mapped to a Maven dependency by groupId prefix; `java.*`/`javax.*` are the JDK).
- Entry: `public static void main` gives `program-main`. Spring annotations are plain
  `annotation` dependencies (no flag): `@Autowired` fields and constructor parameter types are
  already ordinary refs.

### 4.3 GDScript

- One node per `.gd` file: id = `class_name` if set, else the `res://` path; name = class
  name or the file name with its extension (`main.gd`, so it differs from the scene `main.tscn`;
  `coderstanding node main` still finds both). Inner `class X:` → `inner` node.
- Edges: `extends` (name or path, `generalization`), typed `var x: Foo` / `@export var x: Foo`
  (`composition` if the script does `x = Foo.new()`, else `association`), `Foo.new()` not
  stored, `Foo.static_func()`, autoload calls, param/return hints, `preload`/`load` of
  `.gd`/`.tscn` (`dependency`), `x.some_signal.connect(...)` (`signal`, when `x`'s type is
  known).
- **Preload names** (most important for the test game, which has 1 `class_name` but 384 of these):
  `const Acoustics := preload("res://src/audio/acoustics.gd")` makes `Acoustics` a local name
  for that script, so `Acoustics.new()`, `var a: Acoustics` and `Acoustics.foo()` resolve.
  Same for `load(...)` assigned to a const or var.
- **Inferred types**: `var x := Foo.new()` and `var x := preload(...).new()` give `x` the type
  `Foo`, so later `x.bar()` counts as a call on `Foo` (the test game has ~900 of these).
- Untyped code gives fewer edges. That is accepted; scenes fill a lot of the gap.

### 4.4 Godot project and scenes

- `project.godot`: `[autoload]` entries → node flags `autoload` + `singleton`; the main scene
  gets `godot-main-scene` and its root script `godot-main`.
- **Entry flags** name the mechanism (`model.ENTRY_MECHANISMS`), and all of them also carry
  `entry`: `godot-main`, `godot-main-scene`, `autoload`, `program-main` (C# `static Main` or
  top-level statements, C/C++ `main`) and `script-main` (Python `if __name__ == "__main__"`,
  a Node file with a shebang or named in package.json `bin` / `node x.js` scripts, and a Python
  `__main__.py`, which `python -m package` starts). The first
  four start the app; `script-main` is a tool.
- **Descriptions from the code**: each reader takes the file's or class's header comment
  (GDScript `##`, Python docstring, C# `/// <summary>`, JSDoc / C++ `/** */`; for a file also
  a leading plain `#`/`//` block, skipping shebang and license text), cut to the first
  paragraph, 600 characters (`languages/doc_text.py`). It is stored as node `doc` and shown
  as the description when nobody wrote one: human > AI > code (`description_by: "code"`).
- **Scenes are nodes** (kind `scene`, id = `res://` path, drawn with their own shape):
  - scene → each script attached to its nodes, and → each instanced sub-scene:
    `composition` (detail `scene-child`).
  - a script that `preload`s / `load`s / `instantiate()`s a scene → that scene: `dependency`
    (detail `load` / `create`).
  - `[connection signal=... from=... to=... method=...]` → `signal` edge between the two
    nodes' scripts (auto-text "signal `hit` → `_on_hit`").
  - Scenes take part in levels and folding like classes; the main scene is a level-1 hint.
- Scenes can be switched off by hiding the `.tscn` type in the types strip (section 12d); then
  owners like any hidden node.

### 4.4b Python and JavaScript/TypeScript

Needed to scan Coderstanding itself. Same declarations/references model as the others.

- **Python**: one `module` node per file (id = dotted module path), classes inside it.
  Edges: base classes (`generalization`; `Protocol`/ABC bases → `realization`),
  `self.x = Foo()` in `__init__` (`composition`), `self.x: Foo` / annotated attributes
  (`association`), calls to imported functions/classes and type hints (`dependency`),
  `import`/`from … import` of a repo module (`dependency`, detail `import`), wherever the
  import sits (function bodies, `try`, `if TYPE_CHECKING:`). Third-party
  imports go to the stack reader as outside code.
- **JavaScript/TypeScript**: one `module` node per file (id = repo-relative path), classes
  inside it. Edges: `extends` / `implements` (TS), `this.x = new Foo()` (`composition`),
  typed fields (`association`), calls to imported names and `new Foo()` not stored
  (`dependency`), `import`/`require` of a repo file (`dependency`, detail `import`),
  `addEventListener`/`on(...)` with a known target (`signal`). npm packages → outside code.
  `require()` and `import()` count at any depth. **Browser scripts**: plain `<script src>`
  files of one HTML page share their top-level names (functions, classes, `var`/`let`/`const`,
  `window.X =`). The HTML reader lists a page's classic scripts (`type="module"` excluded); a
  `.js` file with no import/export/require lists its top-level names (`page_globals`) and
  emits `shared` refs for bare names it declares nowhere itself. The resolver keeps a shared
  ref only when another script on a page loading this file declares the name (a real edge,
  with calls), else drops it. Scripts loaded by no page, module scripts: unchanged.
- Plain-JS code with few classes is mostly module-to-module lines with call lists; that is
  fine and still what you need to see.
- **TypeScript projects** (built 2026-10-30, after a report of many unconnected classes):
  - Reader: each named/default import is also a `dependency`/`import` ref from the module to
    that name (an imported class is used); JSX elements (`dependency`, detail `jsx`, call = the
    component); class decorators and the known names in their arguments (detail `decorator`:
    Angular/Nest modules list the classes they use there); constructor parameter properties
    (`private`/`readonly`/`override`) and `x = inject(Foo)` fields are held fields like C#
    fields; any other type position with a known name (type arguments, `as`, locals, type
    aliases, interface bodies) is a `dependency` with detail `type`. Type aliases and type
    parameters are no nodes and make no refs; enums are `enum` nodes. `export default class {}`
    is the node `<file>.default`, named after the file.
  - Exports (`FileResult.exports`, `star_exports`): re-exports and the default export as names
    a file node offers. The shared resolver follows them when a `Target(path, member)` asks for
    a name that is not a child (barrels, chains, loops end); `import X` asks for `default`;
    exported functions/consts/types point at their own module.
  - Paths: `LanguageModule.read_path_map` runs once per scan; the JS module returns
    `tsconfig.read_path_map`: per folder, its tsconfig/jsconfig files (`tsconfig.json` first,
    then siblings like `tsconfig.app.json`), `extends` applied (a child's `paths` replace the
    parent's; `baseUrl` is relative to the config that set it; `paths` without `baseUrl` are
    relative to their config), and package.json names of workspace packages (entry from
    `source`/`types`/`main`, built `dist/` mapped to `src/`, else `src/index`). The nearest
    folder with configs applies to a file. The resolver tries the path map's bases (best
    `paths` pattern = longest prefix, then `baseUrl`, then packages), then the path as written,
    each with the module's `path_suffixes`, then again without the written extension.
  - `coderstanding diagnose`: the resolver keeps every path no file matched; the scan sorts them
    into reasons (alias marker with no `paths` match, alias matched but no file, repo folder
    name without `baseUrl`, folder without index, missing relative file, package in no
    package.json) into `graph.json` `diagnostics`; the command prints counts only (no app name,
    names, paths or code), `--examples` adds anonymised examples (names -> letters).

### 4.4c C/C++ and HTML

- **C/C++** (`languages/cpp.py`): one `module` node per header/source pair (`foo.h` +
  `foo.cc` in one folder -> id `dir/foo`, the path without extension). `.c` uses the C
  grammar, everything else C++; a `.h` falls back to C when only C parses it cleanly.
  Classes/structs/unions/enums: header types get namespace-qualified ids (`engine.geo.Mesh`);
  source-file types are file-local (`dir/foo.Name`) but still found from other files by
  name (opaque `struct Foo;` in a header, body in a `.cc`), except inside `namespace {`.
  Nested types are `inner`; pure virtuals make a class `abstract`; only pure virtuals and no
  fields make it an `interface`. Edges: bases (`generalization`/`realization`), fields by
  value or `unique_ptr<T>` (`composition`), `T*`, `T&`, `shared_ptr<T>` (`association`),
  params/returns/locals/`new T`/`make_unique<T>` not stored (`dependency`), calls through
  fields and typed variables, free-function calls to the module whose header declares the
  function (headers register `ns.func` as global aliases; the resolver's scope chain finds
  them), `#include "x.h"` (beside the file, from the repo root, or by path suffix as an
  include path would) as `dependency` detail `import`; `<...>` includes are outside names.
  `using a::Foo;`, `using V = T<...>;` and `typedef` become aliases. Out-of-line
  `Foo::bar` bodies attach to `Foo` (id guessed from the enclosing namespace). Template
  args are stripped; macros are ignored (ALL_CAPS calls and names `#define`d in the file).
- **HTML** (`languages/html.py`): one `module` node per page; `<script src>` and
  `<link href>` to repo files are `dependency` detail `import`. Inline scripts are ignored.

### 4.4d Kotlin

`languages/kotlin.py` reads `*.kt` and `*.kts` (tree-sitter-kotlin). Ids are full names like
Java's: `com.example.ChatService`, nested `Outer.Inner`, a companion `Outer.Companion`
(or its own name), so a Java reader links to it through the shared resolver with no
language-specific resolution: Java interop works through shared ids once both readers exist.

- **Nodes:** class, interface (also `fun`/`sealed interface`), enum, `data`/`value class`
  (kind `record`), `object` (flag `singleton`), `companion object` (kind `inner`, flag `static`),
  nested and `inner class` (kind `inner`), `sealed`/`abstract` (flag `abstract`). Top-level
  functions and properties live in one `module` node per file, `<package>.<File>Kt`
  (Kotlin's own class name for them). `typealias` becomes a file alias.
- **Members:** functions (`method`, or `function` on the module node) with first and last line,
  properties (`property`), constructor `val`/`var`.
- **Edges:** supertypes after `:` (the resolver picks generalization or realization); property
  and `val`/`var` constructor parameter types are held fields (`composition` when the class
  creates the object itself: `= Foo()`, `by lazy { Foo() }`, `x = Foo()`; else `association`,
  e.g. constructor injection); a plain constructor parameter, function parameters, returns,
  local types, casts, `Foo()` calls and `Util.helper()` / `Color.RED` uses are `dependency`;
  calls through a held field are `association` detail `call`. Untyped properties take the type
  of `= Foo()` or of `by inject<Foo>()` / `get<Foo>()`. `fun Foo.bar()` gives a dependency
  (detail `extension`) from the declaring type or file to `Foo`. Every ref carries its
  `from_member` (`<init>` for `init` blocks, initializers and enum entries).
- **Imports:** `import a.b.C` and `import a.b.C as D` are file aliases, `import a.b.*` an import
  prefix. Same-package types resolve through the scope chain. Unresolved ones are outside
  refs (a Gradle `group:artifact` dependency claims names by its group, its artifact read as a
  package, a small known table (`okhttp3`, `okio` for okhttp) or the last group segment; `libs.versions.toml`
  libraries count as dependencies too); `kotlin.*`, `java.*`, `javax.*` and the default collection names are standard.
- **Entry:** top-level `fun main` is `program-main`, as is a class with `@JvmStatic fun main`
  and an Android `Application` subclass (Activities are not flagged: the manifest decides).
  `*.kts` scripts are `script-main`; `*.gradle.kts` build scripts are left to the stack reader.
- **Limits:** the grammar needs real statement breaks, so a one-line `class A { fun f() {} }`
  can parse as an error and the rest of that declaration is lost. Calls through a variable
  whose type is only inferred from another call are not followed. Built-in types (`Int`,
  `String`, `Unit`, `Any`) are dropped; other stdlib names are emitted like any outside name.
  Java classes a Kotlin file names resolve to the Java reader's nodes through the shared
  ids (and the reverse); Kotlin and Java deps share one `maven` kind.

### 4.5 Levels: a rough guess, then Claude sorts them

Levels are mostly set by Claude, not by a clever heuristic. The scanner only makes a rough
first guess so a fresh scan is usable:

1. Level 1: app starts: autoloads, singletons, the main scene and its root script, program
   mains. Tools (`script-main`: standalone scripts like `make_fonts.py`) start one step down
   (level 2, their parts below) so level 1 shows how the app starts; if nothing else is an
   entry, the tools are level 1.
2. **Hubs**: a class with at least `hub_threshold` distinct neighbours (the same count as the
   god-class check: both directions, no tests, outside code, nesting or self lines) is level 1,
   however it is held, so design mistakes show at the top. It gets the node flag `hub` and
   `hub_degree` (shown as `[hub 80]`; the viewer can say why it is there). Setting: `auto`
   (default, = the god-class threshold, max(20, 6 x median)), a number, or `off`/`0`. Chosen per
   app before scanning: `<data>/settings.json`, set by `add --hub-threshold`, `settings <app>
   hub_threshold=N`, or one-off `scan --hub-threshold`. graph.json records the settings used
   (`settings`, `hubs`); new settings apply at the next rescan (levels are cache-free, so
   only the cheap whole-graph stages rerun). Notes level overrides still win. The deepest
   level the guess uses is the setting `max_level` (default 5, 1-12).
   **Redoing the guess is opt-in, never default.** A rescan keeps per-class `level` notes and the
   saved level count/names. When the guess went wrong: `coderstanding rescan <app> --relevel
   [ai|all]` (viewer: Projects… -> "Redo levels…", with a confirm) rescans, then clears the
   `level` notes through the notes store (`Notes.clear_field`; `ai` = AI drafts only, the default
   scope; `all` = yours too) so the fresh guess shows. What was cleared is first written to
   `notes.levels-<time>.bak.jsonl` in the data folder and reported. Level count/names stay unless
   `--reset-level-names`. `rescan --setting key=value` (repeatable) overrides any scan setting for
   that run only (never saved).
3. Others: 1 + shortest distance from a level-1 node along `composition`/`association`,
   capped at the max level (default 5).

Then a **curation pass** by Claude (on first scan, and for new classes after rescans):

- `coderstanding curate <app>` prints a compact table for every class not yet curated: id,
  file, current level, lines in/out, top calls, folder. Small enough to read in one go.
- Claude answers with one batch: `coderstanding set <app> --file levels.txt` where each line
  is `Renderer level=3 domain=Rendering hint="..."`. Same command sets domains, hints and
  descriptions, so one pass can level, group and describe.
- Every value records who set it: a real author name in `by` (`you` from the viewer, `claude`
  for Claude's writes) plus `ai: true` on AI drafts. Human values always win; an AI write never
  overwrites them, and the viewer shows AI values as "AI draft" (author on hover) you can accept
  or change. Old lines without `ai` count as AI when `by` is `claude`.
- The same pass is how Claude drafts the high-level hints and descriptions.

## 5. Collapsing hidden nodes (derived edges)

Part of the view engine. For the current slider value a node is visible if
`level <= slider`. Every hidden node **folds into a visible node** that stands for it, and its
edges move with it:

1. A hidden class folds into its **owner**: the source of its incoming `composition` edge,
   else `association`, else `dependency`; ties go to the owner with the higher level (smaller
   number). If the owner is hidden too, keep going up.
2. A hidden **interface** folds into its bound implementations (section 9).
3. A hidden class with **no owner** passes its incoming lines forward to what it reaches.
4. Each edge `a → b` is redrawn between the visible stand-ins `A → B`. If `A == B` the edge is
   internal and is dropped. Otherwise it becomes a **derived edge**, remembering the hidden
   classes on the way ("via Viewport, Renderer") and the calls on each hop.

Example: `GameEngine` owns `Viewport`, which owns `Renderer`; `Renderer` calls `IEffectSink`,
bound to `VFX`. At level 1, `Viewport` and `Renderer` fold into `GameEngine`, so the call
shows as `GameEngine ⇢ VFX` via Viewport, Renderer. A camera addon's signal into `Viewport`
shows as `camera ⇢ GameEngine`, not pushed on to whatever Viewport uses.

- All edges between the same `A → B` merge into one, drawn as a hollow outlined line; the
  details panel lists every path and the calls on each hop.
- `generalization`/`realization` edges are only drawn when both ends are visible.
- Notes key edge hints by the pair `A→B`, the same for direct and derived edges, so a hint
  written at level 1 stays put when you slide down and back.

Sizes of a few thousand nodes should be fine to recompute per slider move; cache per level
if not.

## 6. Zoom

Zoom drills into one connection `A → B` seen at level `L`.

- **Shown**: `A`, `B`, and the hidden classes that derived edge went through (its "via"
  list) whose level is at most `L + 1`. Deeper ones stay folded by the section 5 rule. So a
  zoom shows exactly one more level of detail.
- **Faded outside edges**: any edge from a shown node to a node outside the zoom set is drawn
  faded, ending in a stub labelled with the outside node's name (collapsed to its visible
  end at level `L`). Nothing is lost; you can click a faded edge to zoom into that instead.
- **Everything else is gone**: an outside class only appears (faded) when a faded edge ties
  it to the zoom set. Classes with no connection to the zoom are not drawn at all.
- **Drilling**: clicking a connection inside a zoom zooms again (level `L + 2`, and so on).
  The viewer keeps a breadcrumb trail (`GameEngine→VFX › Viewport→VFX`) to step back.
- **Node zoom**: zooming on a single node shows it, its direct neighbours at level `L + 1`,
  and faded edges beyond them.
- **Skipping levels**: if every hidden class on the line is deeper than `L + 1`, the zoom jumps
  to `L'`, the smallest level among them, and shows `A`, `B` and every via class of level at
  most `L'` (deeper ones still fold into lines between them). A jump of more than one level
  hides the extras: no faded outside lines, and `A` and `B` are terminations (only the lines
  between the shown classes). The level meter shows `L'`, and the next drill starts from it.

## 6b. Domains

Domains are cards on the main graph that group classes into broad areas: "Engine",
"Networking", "UI", "Audio". They answer "what part of the app is this?" without showing the
folder tree.

- **Suggested, not shown**: the scanner proposes domains from top folders (`src/net/` →
  "Net") but they stay hidden until you accept, rename, merge or drop them. You can also make
  domains by hand and drag classes into them. Stored in notes.
- One domain per class. A class with none is fine.
- **Domain level**: an extra step at the top of the ruler (level 0; its column is disabled until domains exist). Each domain becomes one
  card (the fold card look below) and lines between domains merge all the calls between their
  classes, by the same fold rule as section 5 (a class folds into its domain). Zoom into a
  domain-to-domain line to see the classes on each side; double-click a card to show only it.
- Text: `coderstanding graph mygame 0` prints domain-to-domain lines.

**Domain frames (built 2026-10-31, approved mock-up `docs/mockups/domain-blocks.html`)**: the
Show › **Domains** toggle (live whenever the app has domains) sorts every box at the current level
(any level >= 1, also inside a zoom; level 0 stays the card view) into one frame per
domain, plus a dashed grey **Unsorted** frame for classes without one. Boxes glide into their
frames and back in 400 ms (none with reduced motion) and the camera fits the frames.
- **Inside a frame**: the layered layout (`viewer/layout.js`) run on that domain's classes only.
  Blocks are ordered by a layered layout of the domain-to-domain graph (callers first) and
  shelf-packed into rows about the canvas's shape (`viewer/domains.js`, pure).
- **Lines**: inside a frame they draw as usual. Between frames, a "Between frames: Bundled /
  Every line" switch (greyed while Domains is off). **Bundled** = one line per pair of frames,
  thicker with more lines, an arrowhead for each direction present and a count badge ("27 ⇄"
  when both ways); hovering it shows the split and the busiest lines (by calls), draws those
  lines in the highlight colour and dims the rest.
- **Fold**: click a frame's header to fold it into a card (its boxes glide into the card and
  fade; lines attach to the card, merged per class with a count in Every line mode); click the
  card to open it. Turning Domains off opens every frame.
- **Drag** a frame by its body, a box in it or its header; the last one dragged is on top.
  Block moves are never saved (View-mode rule: they snap back when Domains or the view changes),
  and while frames show, Edit-mode drags and Auto layout leave the saved layout alone (Auto
  layout says to switch Domains off). Headers sit above the lines so they stay clickable.
- Each domain has a soft tint (a hue from its name, the same everywhere); both themes use the
  page tokens. Hovering a box keeps the usual details.
- The toggle and the Bundled/Every choice are remembered per app (like the hidden types);
  URL options `?domains=1|0`, `?between=every|bundled`.
- **Opening a class keeps the picture** (fix 2026-10-31): frames are laid out and packed with
  closed box sizes and every class line (also the fanned ones), so opening or closing a class
  re-sorts nothing; only the open box's own frame grows right and down to fit it (it may
  overlap a neighbour, like an open box covers boxes outside frames). The domain focus lays out
  closed too and keeps its ring of cards.

**Domain focus (built 2026-10-31)**: double-click a frame (header, body or folded card), or a
domain card, to see **just that domain**: the engine's `domain` view (`compute_view(domain=)`,
`/api/view?domain=`, `coderstanding view --domain`; `Unsorted` = classes without a domain)
shows that domain's classes at the current level (at least 1) with the normal layered layout
in a frame; every other class folds into its domain's card (the fold card), faded on a ring
around it, each near the classes it talks to, with one bundle per card (hover shows its lines).
The ruler keeps working inside it (more or fewer of that domain's classes); zooms work as
usual. The breadcrumb shows `level › domain`: the level (or Esc) goes back to the frames.
URL option `?domain=<name>`.

## 7. Specs (built 2026-10-30, with full add/edit in the viewer)

Specs are the plan for the app, organized like epics: top-level specs hold sub-specs, which
hold their own, as deep as needed. They live in a collapsible **sidebar** in the viewer,
drawn as nested boxes, not as a graph.

**Built (2026-10-30)**: `specs.py` on `items.py` (since round 2: `cards.py`, see 7a, which also
holds notes as memos, stages, priorities and two-way links), CLI `specs` / `spec`, the API below,
and the sidebar (`viewer/spec_view.js`). The user asked to add and edit specs in the viewer too, so the
sidebar is a full editor. Decisions from the build:
- **Folder**: `<data>/specs/<id>.md`, the same rule as tours (the app's data folder; that is the
  repo's `.coderstanding/` unless the app keeps its data elsewhere, e.g. `--data`).
- **File** (round 2 names, 7a): `id, title, parent?, level?, stage?, priority?, importance?,
  order?, links, by, ai?`, body = text (older files with `status` / `classes` still read). `level`
  is stored only when set (default parent + 1); `order` sorts siblings (unset: after the ordered
  ones, by title). Links are CLI targets; the viewer's ids are
  stored as the short name when that is unique.
- **Authors, per field** (notes model): `by` = the spec's author, `ai` = the fields still AI drafts
  (`ai: true` = all; a file with `by: claude` and no `ai` counts as all AI). A human edit makes the
  changed fields the human's (fields sent back unchanged keep their author); Accept makes all
  (or the named) AI fields the human's. An AI write never changes a field a human filled in; the
  CLI says `kept your <field>`.
- **Ids** come from the title once (`slug`, `-2` when taken) and never change on rename.
- **Checks**: a write is refused for a missing parent, a parent cycle, or a set level shallower
  than the parent's + 1. Hand-edited files that break a rule still show (a lost parent or cycle
  at the top; a too-shallow level shows one finer than its parent) and are listed as problems,
  as are unknown classes and unreadable files (never dropped or overwritten). `warnings` prints
  them as `spec problem:` lines.
- **Move**: a spec moved under a parent its set level no longer fits drops the set level
  (follows the new parent). Re-parenting and reordering use `parent` + `position` on PUT.
- **Delete moves the children up** to the deleted spec's parent, at its place (not refused): the
  delete confirm says so.
- **Folding is computed by the server** (`Specs.tree`): top specs always show; with a level,
  finer specs fold into their nearest shown parent (`finer` count, `folded_classes`, and `focus`
  = own + folded classes as view ids). Zoom shows the spec and its direct children (one tree
  level more, so a child that skips levels still shows), with breadcrumbs.
- **API and viewer**: see 7a (one router and one sidebar for specs and notes).

- **Levels like the graph**: every spec has a level, 1 = a broad area ("Rendering"), up to
  the finest ("Player has a turret"). Default is parent + 1; you can set it deeper to skip
  levels, never shallower than its parent. The sidebar has its own detail slider; spec
  levels and graph levels are different things, so it never follows the graph.
- **Folding**: specs finer than the slider fold into their visible parent. The parent box shows
  "+N finer" and the classes of the folded specs as outlined chips (outline = hidden, same as
  the graph). Selecting the parent highlights its own and its folded specs' classes.
- **Zoom**: "+N finer" zooms into that spec: it and one level more, with breadcrumbs back.
- **Search ignores levels**: it finds specs at any level and shows where each one sits
  ("Rendering › Effects pipeline › Hits throw sparks").
- **Attach classes**: a spec lists the classes it covers. Selecting a spec works like a zoom:
  its classes are highlighted, classes one connection away show faded, everything else is
  hidden. If a class is hidden at the current level, the visible node or
  derived edge it collapsed into is highlighted instead, so a spec about `Renderer` still
  lights up `GameEngine ⇢ VFX` at level 1. Clicking a class lists its specs.
- **Search** (you and Claude): titles, text, and attached class names. Sidebar search box,
  and `coderstanding specs <app> [query]` on the CLI.
- **Status** per spec: `idea`, `planned`, `doing`, `done`, `dropped`, shown as a chip.
- **Storage**: one Markdown file per spec in the scanned repo, `.coderstanding/specs/`,
  committed with the code. Front matter holds the structure, the body is free text:

  ```markdown
  ---
  id: effects-pipeline
  title: Effects pipeline
  parent: rendering
  status: doing
  classes: [Renderer, VFX, IEffectSink, ParticlePool]
  ---
  Hits and explosions go through IEffectSink so gameplay never touches particles directly.
  ```

  Plain files mean you, Claude, and the viewer can all edit them; the viewer writes the same
  format through `PUT /api/specs/<id>`.
- **Spec store**: one Python module reads, writes, searches, and validates specs (unknown
  class names show as warnings, like lost notes). Server and CLI both use it. Build it on the
  shared Markdown item store (`items.py`, built with tours, 7c).
- Spec files are tiny on purpose, so Claude can find one by search and read only that.

## 7a. Notes (memos), stages, priorities, two-way links (built 2026-10-30, round 2)

User asks (2026-10-30): "specs can be in stages from todo to implemented, a priority for both
work todo and functionality importance"; "Notes in a tab next to specs that reuse the same code
... for comments and such ... todo and done states, but also just an N/A kind of setting"; "Specs
and notes should be bidirectionally linked to nodes and connections".

- **One store for both kinds** (`cards.py`, "cards"): a `Kind` declares only its folder, stage
  list and default stage; everything else (nesting, levels, folding, search, links, priorities,
  AI drafts, checks, JSON) is shared. Kinds: `spec` in `<data>/specs/`, and `memo` in
  `<data>/memos/`, which the viewer calls **Notes**. **Naming**: in code, storage, CLI and API
  "notes" keeps meaning the per-class note fields (`notes.py`, `notes.jsonl`: hint, description,
  rules ...); the Notes tab's items are **memos** everywhere except the UI text.
- **Target keys** (links, wiki links, the coming comments store): `spec:<id>`, `memo:<id>`.
  Comment threads are not built here; memos are standalone items.
- **Stages** replace the status. Spec: `idea → todo → in-progress → review → implemented`, plus
  `dropped`; default `idea`. Memo: `todo → in-progress → done`, plus `na` (shown "N/A"), the
  default for a note that is just information. Older files map on read (`planned` -> todo,
  `doing` -> in-progress, `done` -> implemented; `status` key -> `stage`, `classes` -> `links`); a
  file is rewritten in the new names only when it is next saved. An unset stage is the default
  (and still free for an AI write).
- **Two priorities, one scale**: `priority` (work priority: how soon) and `importance` (how much
  the functionality matters), each `high | medium | low` or unset. Words, not P0-P3: the same
  three words read right for both meanings ("importance: high"), sort without a legend, and three
  steps leave nothing to argue about. Sorting puts high first, unset last, then tree order.
- **Links**: `links` holds classes, connections (`A>B`) and functions (`A#f`) in CLI target syntax,
  resolved with the shared `parse_target` (`items.resolve_target`). Links live only on the card;
  `cards.link_index` computes the reverse index (view id `A` or `A→B` -> linking cards of both
  kinds; a function link counts for its class), the one function behind the view badges, the
  details panel (`/api/linked`) and the CLI (`node` and `zoom` end with `specs:` / `memos:` lines).
  Badges count direct links on shown classes and lines (a line hidden inside a derived line is
  not counted on it).
- **CLI**: `specs|memos <app> [words] [--level N] [--zoom id] [--stage s] [--priority p]
  [--importance p] [--sort tree|priority|importance]` (a filter or sort prints hits with paths);
  `spec|memo <app> <id>`; writes `--add "Title" [--parent] [--links A,B>C,D#f] [--stage]
  [--priority] [--importance] [--level] [--text]`, `--set stage= priority= importance= links+=
  links-= ...` (old `status=`/`classes=` still accepted), `--delete`, `--accept`, `--by`.
  `warnings` lists `spec problem:` / `memo problem:` lines.
- **API** (one router, the kind's folder as the path): `GET /api/specs|memos?app=[&level=N]
  [&zoom=id][&q=words][&stage=s][&priority=p][&importance=p][&sort=...]` -> `{kind, folder, items:
  {id: card}, tree: [{id, finer, folded, folded_links, focus, children}], roots, crumbs: [{id,
  title}], hits: [{kind, id, title, path: "A › B › C", stage, stage_label, priority, importance}] |
  null, max_level, stages, default_stage, stage_labels, priorities, problems: [{id, problem}]}`;
  a card is `{kind, key, id, title, parent, level, level_set, stage, stage_set, priority,
  importance, links, text, order, by, ai, ai_fields, path, children, unknown_links, focus,
  problems}`. `GET .../<id>`; `POST /api/specs|memos` (new, id from the title); `PUT .../<id>`
  (create or update: some of `{title, stage, priority, importance, level, parent, links, text}`
  plus `position`); `DELETE .../<id>` -> `{deleted, moved}`; `POST .../<id>/accept` `{fields?}`.
  `GET /api/linked?at=<class id | A→B>` -> `{at, items: [hit]}`; `GET /api/view?...&badges=1` adds
  `cards` (count) to every node and edge. `GET /api/find?q=` = the class picker. Writes have the
  same guards as every write.
- **Viewer**: one sidebar component (`spec_view.js`) with tabs [Specs | Notes]; per tab its own
  level, zoom, search, filters, sort and selection. Each box has a quick stage picker (a
  chip-sized select) and `work:` / `imp:` chips; filters (stage, work priority, importance) and
  sort (tree, work priority, importance) show the matching items as a list with paths. The
  selected item's card has the priority selects, Edit form (title, level, text), links (+ Link
  selection takes a class, a line or a function row; a class picker; × unlinks), + Sub-item,
  moves, delete confirm and Accept. Selecting an item focuses its links (lines light up). The
  details panel of a class **or a line** lists its specs and notes ("Specs & notes", kind, path,
  stage and priorities; click opens it on its tab). Classes and lines show `§N` badges (Show menu
  "Specs & notes", on by default). URL: `?specs=1` / `?notes=1`, `&spec=<id>` / `&note=<id>`.

## 7b. Sequence diagrams and wiki links (planned)

**Sequence diagrams** show the order of calls for one flow ("player hits an enemy",
"login"), which the class graph can't show.

- **Storage**: one Markdown file per diagram in `.coderstanding/diagrams/<id>.md`, like specs:
  front matter (`id`, `title`, `edges: [A→B, ...]`, `classes: [...]`, `by: you|claude`) and a
  Mermaid `sequenceDiagram` block as the body. Plain text, so you, Claude and the viewer all
  edit the same file, and Claude reads it cheaply.
- **Attached to connections**: a diagram lists the connections (and classes) it covers. In the
  graph, those lines get a small diagram badge; the details panel lists their diagrams and
  shows one inline. A diagram attached to a hidden connection shows on the derived line it was
  folded into, like specs.
- **List view**: a Diagrams list (sidebar section or tab) with search by title, class and
  connection; opening one renders it full size.
- **Drafting**: Claude can draft a diagram from the scanned calls on a path (the call names and
  their order in the source), an AI draft (`by: claude`, `ai: true`) until you accept it. Static order is a guess,
  so drafts say so.
- **CLI**: `coderstanding diagrams <app> [query]` lists them; `coderstanding diagram <app> <id>`
  prints the Mermaid text.
- **Rendering**: Mermaid, vendored into `viewer/vendor/` like Cytoscape (no CDN).

**Wiki links** work in every hint, description, spec body and diagram note:

- `[[Renderer]]` links a class, `[[GameEngine→VFX]]` (or `[[GameEngine>VFX]]`) a connection,
  `[[spec:effects]]` a spec, `[[diagram:hit-flow]]` a diagram. A bare `[[name]]` tries class,
  then spec, then diagram ids, using the same short-name lookup as the CLI.
- In the viewer a link selects/zooms that item or opens that spec/diagram; in slim text it
  stays as written (`[[diagram:hit-flow]]`), so Claude can follow it with one command.
- Broken links (renamed or deleted targets) are listed with the lost notes.
- One shared link parser/resolver serves viewer API, text output and lost-link checks.

## 7c. Tours (backend and viewer built 2026-10-30; viewer notes in 12)

A **tour** is a guided walk through the code: an ordered list of steps, each a saved view
(classes, a connection or a function highlighted) plus presentation text and, optionally,
the real code lines. Back / Next, or **Play**, which reads each step aloud and moves on.
You and the AI both write them. Approved mock-up: `docs/mockups/tours.html` (see below).

**Built (backend, 2026-10-30)**: `items.py` (the shared Markdown item store), `tours.py` (steps,
anchors, stale, authors, audio files), `compute_view(focus=...)`, CLI `tours` / `tour` /
`view --focus` and the API below. Notes on the build:
- File: each step has `key` (stable, 6 hex digits for new steps; reordering keeps recordings);
  `code` also stores `was: from-to` (the lines when `fp` was taken; the API shows it as `was` on
  stale steps); `audio: {rec: {by, fp, dur, ext}}`. Step `by`/`ai` are written only when they
  differ from the tour's. A real tour of this repo, `.coderstanding/tours/scan-pipeline.md`, is
  committed (the rest of `.coderstanding/` stays untracked) and `tests/test_sample_tour.py`
  fails when one of its steps goes lost or changed, so it stays true.
- Start tours: front matter `start: true` marks a Start-here path (readability idea 6): a short tour
  from an entry class. `views.start_paths` picks it (begin at an entry class, then follow the best
  outgoing line: hinted lines first, then most calls, skipping hubs, outside code and visited classes;
  stop at 6 steps or a dead end; paths under 2 steps are dropped); `Tours.draft_starts` writes them as
  AI drafts (CLI `tour <app> --draft-start`). The viewer's Start here button (graph tab) opens one in
  the Tours tab and `start_here.js` numbers its classes on the boxes.
- View options (built 2026-11-11): front matter `view: {lines: all, selfcalls: false, hide_kind: [signal]}`
  (option URL names and values from the viewer's one table, `viewer/view_options.js`; only the
  options marked `tour` there apply) for the whole tour, and a step row's own `view:` over it. While
  a step plays its graph uses them (URL > step > tour > the user's remembered/preset switches >
  default); leaving the Tours tab restores the user's own. Optional both ways: tour JSON and PUT
  carry `view` on the tour and each step; a PUT without `view` keeps the stored one (an older page),
  unknown names are kept and ignored by the viewer, bad shapes are dropped on read and refused on
  write. Not spoken content: changing it keeps authors and fingerprints. Tour editor: a View section
  (Whole tour / This step only, Use current graph settings = the graph tab's switches that differ
  from the defaults). CLI `tour <app> <id> [--step N] --view key=value ...` (`key=` removes).
- API: `GET /api/tours?app=[&q=]` -> `{"tours":[{id,title,by,ai,start,steps,changed,ai_steps}]}`;
  `GET /api/tours/<id>` -> `{id,title,by,ai,steps:[{key,title,text,targets,by,ai,stale,lost,
  lost_targets,code:{at,path,first,from,to,mark,lines,was} | null,audio:{rec:null|{by,dur,stale,url}},
  level,focus,expand}]}` (`code.lines` = today's source lines from..to, `mark` absolute, `first` = the anchor's first line, so `lines` offsets are `from - first`; `focus`
  = targets as view ids and `expand` = their function classes, for `/api/view?focus=A&focus=B&expand=..` (repeated parameters);
  `level` = the step's level or the lowest that shows every target); `GET /api/tours/<id>.md`;
  `GET /api/tours/<id>.txt[?step=N]` = the `coderstanding tour` text (same `format_tour`);
  `PUT /api/tours/<id>` `{title, steps:[{key?, title, text, targets, code:{at, lines:"+a..+b",
  mark:[absolute]}, level?}]}` (steps sent back unchanged stay as they were; new or changed ones
  become the editor's, not AI, and get a new `fp`); `POST .../still-true` and `.../accept`
  (body `{keys?: [...]}`; default: stale steps / every AI step and the tour); `PUT|DELETE|GET
  /api/tours/<id>/audio/<key>` (raw `audio/webm` or `audio/ogg`, max 5 MB, `?dur=`; DELETE has no
  body). Every write answers the tour as GET does.
- `warnings` adds `stale tour steps (code changed since written): <id> 1, 4` and `lost tour
  steps: ...` lines. `--md` prints a plain `path:from-to` (no Forgejo link yet).

- **Storage**: one Markdown file per tour in `.coderstanding/tours/<id>.md`, committed with the
  code, like specs (7) and diagrams (7b). Front matter holds the structure, the body the text:

  ```markdown
  ---
  id: scan-pipeline
  title: How a scan works
  by: you
  steps:
    - targets: [cli#run_scan, cli>scan]
      code: {at: cli#run_scan, lines: +6..+7, mark: [+6, +7], fp: 3f9a2c1b}
    - targets: [scan>language, PythonModule#parse]
      code: {at: PythonModule, lines: +0..+6, fp: 9c41e2aa}
      by: claude
      ai: true
  ---
  ## Where a scan starts
  Everything begins with the scan command. [[cli#run_scan]] checks the folder ...

  ## A language module reads one file
  ...
  ```

  One `## Title` section per step, in step order (the body is the text Play reads; titles
  live there, not twice). Targets use the CLI target syntax (`Name`, `A>B`, `Name#function`,
  `cli.parse_target`). `level` per step is optional (default: the lowest level that shows
  every target).
- **One store for specs, diagrams and tours** (built: `items.py`): specs and diagrams are not built yet, so the
  first of the three builds a shared Markdown item store (front matter + body, read / write /
  search / validate, unknown targets listed like lost notes, `PUT /api/<kind>/<id>`); each
  kind only adds its fields and checks. No second Markdown parser.
- **Code ranges anchor on a target**, never on raw line numbers: `at` is a class or function,
  `lines` are offsets from its first line (clipped to its span: a class's lines, a function up
  to the next member, as `fingerprints.py` already cuts them). The viewer and `tour` print
  today's line numbers, so a step follows edits above it. `at` gone = the step is listed with
  the lost notes. Optional `mark` = the lines to highlight.
- **Changed since written**: `fp` is `fingerprints.digest` of the excerpt (whitespace-free hash,
  the stale-marks code in 10), stored when the step is saved. Different now = the step shows
  "code changed since written" (badge on the step, a dot on its progress dot, a count in the
  tours list) and a **Still true** button that re-stamps, same words and flow as stale notes.
  `warnings` lists stale tour steps under `stale`.
- **Highlight = the view engine's spec focus**: a step is `compute_view(level, focus=targets,
  expand=classes of #function targets)` with the step's connection/function as the
  selection. Today's `spec_classes` widens to `focus` (classes, `A>B`, `A#f`), so hidden
  targets light up their stand-ins or derived lines exactly as specs do. The viewer computes
  nothing itself. Classes one connection from a target show faded, as in zoom (6); a `#function` target unfades the classes it calls or is called by; text lists the faded on a `near:` line.
- **Comments** (7d): threads on a tour, a step or a code line of a step, for the user to tell the
  AI what to change, or co-workers to talk; `tour --comments`, `comment`, a panel in the viewer.
- **Authors**: `by` / `ai` per tour and per step, the notes model (10): an AI step is an
  "AI draft" chip with **Accept** until a human accepts or edits it; the UI says AI, the file
  keeps the real name.
- **Text** supports wiki links (7b): `[[resolver#build_graph]]` selects that target in the
  graph; `[[tour:scan-pipeline]]` links a tour (the shared link parser gains one prefix).
  Specs, diagrams and notes can link tours.
- **Viewer**: a Tours tab (list with search over titles, step text and targets; step count;
  author chip; changed-step count) and the player: graph with the step's focus, step panel
  (title, text, `step 3/7`, targets, all steps), code pane (repo path, today's line numbers,
  marked lines, **Open in editor** = `vscode://file/<abs path>:<line>`, which builds the 12a
  TODO once for the details panel too), Back / Play-Pause / Next, numbered progress dots to
  jump, speed and voice. Keys: Left/Right step, Space play/pause, Home first step.
  `#tour=<id>&step=N` in the URL. **Edit tour** (yellow edit bar like Edit layout): add a step
  from the current selection (class, line or function row), reorder, delete, edit title,
  targets, anchor/lines and text, file preview; saves through the shared store.
- **Guide on the graph** (built 2026-11-11): a step's view asks `near=1` (`compute_view(open_near=True)`):
  the classes a focused function really calls or is called by open too. In the Tours tab
  (`state.tourStep`) an open box lists only the step's functions (focused ones and the other ends
  of their lines; the rest fold into "▸ N more", no filter box), the focused functions and all
  their lines are lit (hover another function to see its own), and the rest of the lines dim. The
  step gets its own compact layout (`CoderLayout.focusLayout`: targets in the middle, callers left,
  callees right, faded neighbours in the outer columns, boxes lined up on the column edge facing
  the middle) and camera (`focusFrame`: the whole step when it reads at the readable zoom, else
  the targets and what they call; 0.4..1.2). Moving between steps, boxes still shown glide from
  their old spots, new ones fade in, and the camera eases to the new frame (520 ms; a jump with
  reduced motion). Nothing is saved; leaving the tab puts the graph back.
- **Line notes** (built 2026-11-11): short popup callouts on lines of a step's code, pointing things
  out as the step plays. File: `notes: [{lines: +a..+b, text, cue}]` on the step (offsets like
  `mark`; `cue` = words of the step text). API: `notes: [{from, to, text, cue}]` per step in today's
  line numbers (`from` None when the anchor is gone), PUT takes the same (a lost anchor keeps the
  old notes); a notes change makes the step the editor's like any edit. Viewer: a callout under the
  note's last line, its lines marked; all show while browsing, and while playing each pops up
  when the narration reaches its cue (else spread in order over the text; `CoderTours.lineNoteCues`),
  synced to the player's word. Editor: one note per line, `50-51: text @ cue words`. CLI: `tour`
  prints `note 50-51: text (at "cue")`; `--step N --note 50-51 "text" [--cue WORDS]` adds or
  replaces (same lines), `--drop-note 50-51` removes (AI drafts unless `--by`); `--md` quotes them.
- **Read notes aloud** (player bar checkbox, per viewer in localStorage, default off): with the browser voice, when a note pops up at its cue the step pauses at that word, the voice speaks the note (same voice and speed; the popup is marked "reading"), then the step goes on from that word; the clock and seek bar hold meanwhile. Notes at one word read in order; each is read once per play-through (seeking back before its cue allows it again); Pause mid-note resumes the rest of the note; seeking cancels it. A recording is paused for the note (no voice: the note only shows). `StepPlayer.setNotes/readNotes/readingNote` in `tours.js`.
- **Play** (steps with an audio file play it instead, see Audio below): the browser's `speechSynthesis` reads `title. text` (links read as their name),
  advances when the utterance ends, Pause cancels it; Next/Back cancel speech and, while
  playing, read the new step. No voice (or a speech error) = timed advance by word count with
  a note. Linux Firefox and Chromium only have voices when speech-dispatcher has one
  (e.g. `espeak-ng`); voices load late in Chromium, so wait for `voiceschanged` first. No TTS
  on the server and nothing vendored.
- **CLI for the AI** (slim text, 11):
  `coderstanding tours <app> [query]` = one line per tour:
  `scan-pipeline How a scan works 7 steps [you] 2 ai, 1 changed`.
  `coderstanding tour <app> <id> [--step N]` = header, then per step `N. Title {targets}`,
  the text, and the code lines with today's numbers (`>` marks highlighted lines,
  `(changed)` after a stale step). `--step N` prints one step; the `view` command for that
  step is its first line, like Copy for AI. Lean on purpose (2026-10-30): only what the tour
  shows, i.e. each step's own excerpt lines, no graph dump, no neighbours, no notes beyond the
  step text. `--marked` prints only the highlighted lines (`path:line` each), `--no-code` only
  titles, targets and text.
  `--md [-o file]` exports the tour as a readable Markdown document (2026-10-30): title and
  author, then per step a `## N. Title` heading, the text (wiki links turned into plain names
  or links), a `path:from-to` line (a Forgejo link when the repo has one) and a fenced code
  block with today's line numbers and the highlighted lines marked; a changed step gets a
  note. For sharing, docs or reading a tour outside the app; same data as the plain text.
  The viewer has the same export: a "Save as Markdown" button on the tour (and in the tours
  list) downloads `<id>.md` from `GET /api/tours/<id>.md`. One export function in the tour
  store serves the CLI and the API; it is a read.
  `coderstanding tour <app> <id> --draft "<title>" <target> ...` = the AI drafts a tour along
  the targets: step order from the given order (or the call order of the scanned calls, as
  diagram drafts do), code anchors from the functions, text from notes and docs; saved with
  `by: claude, ai: true` until accepted. `set`-style edits (`--step N --text ...`) cover small
  fixes; bigger ones edit the file.

Approved mock-up (round 3, 2026-10-30): `docs/mockups/tours.html`, the reference for the build
(layout, controls, word spans, seek, recording, exports); also at
https://claude.ai/artifact/XAwYYYZTBHh9uR8RxMMDcc. Build against it, not from memory.

### Audio (backend built 2026-10-30: files, upload, stale; mock-up round 3)

Every step has a **seek bar** (scrub, elapsed / total) and a **follow-along highlight** in the
step text, without needing any audio file: the seek bar counts words (user, 2026-10-30).

- **What plays**: your recording if the step has one, else the browser voice
  (`speechSynthesis`) reading today's text, else (no voice installed) a silent timer. Same
  rule as notes: a human value beats the default. Source chip per step: "Your recording ·
  <name>" or "Read aloud · seek by words", plus "Changed text: recording out of date".
- **Chunk-synced voice** (browser voice; replaced plain seek-by-words 2026-10-30): engines
  send no word `boundary` events (Firefox and Chromium with speech-dispatcher, measured), and a
  fixed 0.4 s/word clock drifted up to 7 words from the voice. So the spoken text (title + text,
  links read as names) is split into chunks at sentence ends (from 12 characters) and at
  `, ; :` (from 40 characters), a short tail joining the chunk before; one utterance per chunk,
  all queued at once (`chunksOf`, `tours.js`). Each chunk's `start` puts the highlight on its
  first word and `end` on its last; in between it moves by characters (speech time follows
  syllables) at the voice's learned pace: seconds per character at 1x, a moving average of the
  finished chunks per voice name in localStorage (default 0.07). Where an engine does send
  `boundary` events they place it exactly and the clock does not guess. The slider is that
  character timeline: length = characters × pace, shown as `~0:16`. Seeking cancels and speaks
  from the chunk holding the word under the slider, trimmed to start at that word. Queued
  chunks cost a pause per chunk boundary (measured: ~190 ms Chromium + espeak-ng, ~530 ms
  Firefox + its speech-dispatcher voice), hence the minimum lengths. Drift measured on the
  fixture tour (highlight vs the voice's chunk events): Firefox 7 words before, 2 after (1st
  run, pace not yet learned); Chromium 3 before, 1 after. Steps never go stale for audio,
  since the voice always reads the current text. Speed applies to both.
- **Follow-along highlight**: the step text is rendered as word spans that know which spoken
  words they cover (a link like `[[cli#run_scan]]` is one span that speaks as three words);
  the word at the slider's character position is highlighted and earlier words dim. Same
  index for the voice, the timer and recordings (for a recording it follows time by
  characters, so it is approximate).
- **Recording** (optional): Edit tour has Record / Stop / Re-record / Delete recording per
  step. `MediaRecorder` with `audio/webm;codecs=opus` (fallback `audio/ogg;codecs=opus`),
  mono, 32 kbps, echo cancellation and noise suppression on; uploaded unchanged with
  `PUT /api/tours/<id>/audio/<key>` (JSON-only write rule waived for this one audio type, same
  origin checks; max 5 MB, about 20 minutes). WebM from MediaRecorder often has no duration
  header, so the page sends the measured length as `dur`. A recording plays as a real audio
  element with exact seeking. A stale recording (text changed since) still plays (your words,
  your call) and only gets the chip; it is never replaced automatically.
- **Storage**: `.coderstanding/tours/<id>/<key>.rec.webm`, committed with the tour. `key` is a
  short stable id per step in the front matter (not the step number), so reordering keeps the
  file; deleting a step deletes it. Front matter per step: `audio: {rec: {by, fp, dur}}`, `fp`
  = `fingerprints.digest` of the spoken text when recorded. The tour store owns the files
  (read, write, delete, list orphans with the lost notes).
  Opus at 32 kbps is about 4 kB per second; `tour_audio: ignore` keeps recordings out of git.
- **Voices**: on-device only (`localService`, section 18); otherwise whatever the browser has (Linux Firefox/Chromium need speech-dispatcher with a
  voice, e.g. espeak-ng; Chromium loads voices late). A voice picker per browser. (Generated
  audio files per step were dropped in favour of word-count seeking, 2026-10-30; the built-in
  voices below make clips per speech chunk instead, so the chunk timing still holds.)
- **Built-in voices** (Piper, 2026-11-13; Windows gives apps no Narrator natural voices, so
  Coderstanding brings its own): optional extra `pip install "coderstanding[voices]"` (`piper-tts`,
  GPL: never bundled or vendored; the public MIT copy does not ship it; without it everything
  works as before). Voices come only from a folder the user fills by hand, `<data home>/voices/`
  (`voices.voices_dir`: Linux `~/.local/share/coderstanding/voices`, Windows
  `%LOCALAPPDATA%\coderstanding\data\voices`; follows `CODERSTANDING_DATA_HOME`): one voice =
  `<name>.onnx` + `<name>.onnx.json` from Piper's voice list on Hugging Face. No download code.
  Server (`voices.py` `Voices`, `server.py`): `GET /api/voices` = folder, installed, found count,
  voices `{name, lang, quality}` (none while Piper is missing); `POST /api/voices/speak {voice,
  text}` = one WAV clip, same write rules as other POSTs (JSON body, own origin or the hosted
  page), names only from the listing (no paths). A model loads once and stays; each clip is made
  once and cached in `voices/cache/<sha256(voice, file size+mtime, text)>.wav` (newest 2000 kept).
  Viewer (`tours.js`): built-in voices come first in the picker ("<name> (en-US) - built-in",
  value `built-in:<name>` so a speech-dispatcher Piper voice of the same name stays apart),
  tier 0, auto-picked when present (a remembered voice still wins). The player is unchanged: its
  speech engine is a `VoiceRouter` that sends a request (`SpeechRequest`) in a built-in voice to
  `ClipSynth` (every chunk's clip asked for at once, played one after another at the speed as
  `playbackRate`, start/end/error like an utterance) and any other to the browser as a real
  utterance. So chunk timing, the learned pace, seeking, speed and Read notes aloud work the
  same; the first clip may wait for the model (15 s start timeout, 2.5 s for browser voices).
  The picker's tooltip names the folder; the hint under the player says so too when only robot
  voices exist or voice files wait for Piper; `coderstanding privacy` prints the folder.
  **Licences**: each Piper voice has its own (its model card names the dataset); check it before
  work use. Clear ones: `en_US-ljspeech` (LJ Speech, public domain) and the OpenSLR 83 British
  voices such as `en_GB-northern_english_male` and `en_GB-southern_english_female` (CC BY-SA 4.0).
  `en_US-lessac` (Blizzard 2013 data) has an unclear licence for work use.
- **Hosted page**: works like the local page (every call goes to the local helper, `apiBase`).
- **Exports**: `--md` and "Save as Markdown" leave audio out; the lean `tour` text prints
  `audio: rec (stale)` on a step's title line only when asked (`--audio`).
- **Step view**: tours keep the compact step view (user decision, 2026-11-11).

## 7d. Comments (built 2026-10-30; specs, rules, words and branches 2026-11-28)

Comments on tours (first), then on specs, rules, glossary words and spec branches (user,
2026-11-28: "let me comment on the specs so if I want to remove one I can make for the bot to
remove with a comment"; mock-up `docs/mockups/spec-comments.html` + `.notes.md`): the user shows the
AI what to change, or talks to a co-worker about it. Everything stays local; co-workers share
through git, so comments live next to the item and are committed with it. One store for the app
(`comments.app_comments`, opened by `open_comments`; `Tours.comments` is the same store): a kind
plugs in with `add_kind(prefix, folder, owner)` (the owner, or a function that makes it on first
use, says whether a target exists, which class/function a line comment anchors on, and how
listings name the item and its part: `comment_place`). Tours do this in `tours.py`, specs, rules
and words in `cards.py` (`Cards`), branches in `spec_branches.py`.

- **Targets**: `tour:<id>` (the whole tour) or `tour:<id>#<step key>` (the CLI also takes
  `#<step number>`); `spec:<id>`, `spec:<id>#<line id>`, `rule:<id>[#<line id>]`, `term:<id>`
  (a glossary word); `branch:<id>`, `branch:<id>#<edit id>`. A tour comment can be narrowed to a
  code line: stored as `anchor: {at, off}`, an offset inside the step's code anchor, so it follows
  edits above it like tour code; gone anchor = "Line gone". Or to quoted words of the text (`quote`).
- **A comment**: `id` (8 hex, unique across the whole app, so `--reply ID` finds one), `target`,
  `by` (a real name), `ai` (only when true), `created`, `changed` (every write), `edited` (text
  edits), `text` (Markdown, `[[links]]`), `want` (what it asks for: note (the default, not stored),
  remove, change, merge), `to` (with `want: change`: the new words, e.g. `WHEN … → …`), `parent`
  (replies join the parent's thread and target), `resolved: {by, at}` on a thread's first comment,
  `deleted` (the line stays, text gone; shown as "Deleted comment" while it has replies).
- **Waits**: an open thread waits **for the AI** while its last live word is a person's, and
  **for a person** once the AI wrote last (a reply to read, a question). So the AI's own words are
  never on its "to act on" list.
- **Storage**: `<data>/<folder>/<id>.comments.jsonl` next to the item (`tours/`, `specs/`, `rules/`,
  `glossary/`, `branches/`), one comment per line (sorted keys), sorted by
  thread (its first comment's target, time, id), then time; times in UTC milliseconds. The folder
  gets a `.gitattributes` with `*.comments.jsonl merge=union`, so two people's new lines merge
  without conflicts; a comment changed on both sides then appears twice and reading keeps the
  copy with the newest `changed`. The next write cleans the file up.
- **Lost**: comments whose step, line, edit or item is gone are listed as lost (a "Lost step" chip
  in the Tours tab, "Line gone" on its spec in the Specs tab, `(gone)` in listings, `lost tour
  comments: tour:walk#k9 2` / `lost spec comments: spec:pose-snap#l9 1` in `warnings`), never
  dropped. A resolved lost thread has nothing left to do and does not warn.
- **Authors**: humans write under `notes.human_author()` = `$CODERSTANDING_USER`, else the repo's
  `git config user.name`, else the OS user (never "you"); the same name for notes and tour
  writes from the viewer. The AI writes as `claude` with `ai: true`; the UI says "AI".
  Anyone can resolve or reopen; only the author edits or deletes.
- **One listing** (`Comments.select(where, by, state, ai, kinds)`, the one filter behind the CLI,
  the API and the viewer's counts): `comments <app> [WHERE] [--by NAME ...] [--ai] [--all |
  --resolved]`. WHERE = nothing (every kind), an area (`specs`, `rules`, `glossary` / `words`,
  `tours`, `branches`), an item with an optional part (`spec pose-snap [l2]`, `rule <id>`, `term
  grip`, `tour walk [step 3]`, `branch <id> [e1]`), a target prefix (`spec:pose-snap#l2`) or a
  pasted `@app …` ref (`comments.where_prefix`). `--by` = threads with a comment by that person
  (starter or reply, any case); threads an AI started show only with `--ai` (its replies always
  show); open by default. Header `N open (X for the AI, Y wait for a person), M resolved` (no
  WHERE: open threads per area), then the groups **For the AI**, **Waits for a person** (and
  **Resolved** with `--all`), lost threads last, `(M resolved: --all)`. A row: `[id] <want>
  <kind> <item> <part> <author>, <age>`, then `line:` (the line's words), `to:`, `why:` (a note's
  text sits on the row), replies indented, and for the AI's group `do:` hints (the branch commands
  for a Remove / Change on a spec line or card, else reply and resolve). `tour <app> <id>
  --comments [--all]` is an alias of `comments <app> tour <id>`; a comment ref (`ref`) prints its
  thread the same way. The lean `tour` text adds `(2 open comments)` to a step's title line and the
  header; `specs <app> --lines` adds the open counts to its header and one row under each line,
  spec or word with an open thread (`comment c41f09a2 sam: remove: "why"`, `change to "…"`, `(AI
  replied, waits for a person)`, lost ones under their spec as `(l9 gone)`).
- **CLI writes**: `comment <app> <target> "<text>" [--line N] [--quote ..] [--want
  note|remove|change|merge] [--to "WHEN …"]`, `comment <app> --reply ID "<text>"`, `--resolve ID`,
  `--reopen ID` (`--by NAME` writes as a human).
- **Branch links** (built 2026-11-28; user: the AI never answers a Remove / Change with "I can't", it
  opens a branch): `branch <app> --new "<title>" --from-comment ID` (API: `POST /api/branches
  {title, from_comment}`, `SpecBranches.from_comment`) opens a Draft branch for a comment on a spec,
  rule or word, or joins the open branch that already edits that line or card (or that the thread
  links), records the comment on the branch (`from_comments`) and posts the reply in the thread by
  itself ("Opened branch “X” for this."), author = whoever opened it (an AI: `claude`, `ai: true`). The
  reply carries `branch: <id>` (set by the tool, never typed); listings show the branch's name,
  state, edit count and code worktree from it (`branch` in the API, `comment_branch` hook). A thread
  that links a branch reads as **resolved** once the branch merged (`resolved: {by, at, branch,
  title, ai, asked}`) and **open** again once it closed (`branch_note`: "Branch “X” was closed without
  merging, so this is open again."), derived at read time (`Comments.derive`), never written; a
  Resolve or Reopen by hand after that wins (Reopen stores `reopened`). **Ask AI to merge** = a
  person's `want: merge` comment (a reply in the linked thread, or on the branch); the AI then may
  `branch <app> <id> --merge --asked C` (`Comments.merge_asker`: C must be a person's open merge
  comment on that branch or in a thread that links it; no `--anyway`). `do:` hints: `--from-comment`
  for an open Remove / Change, `--merge --asked C` after a merge ask, and for a comment on a branch
  the rework commands (reword, split, drop, add) in that branch.
- **API**: `GET /api/comments?target=<prefix>` (the item form: `tour:walk` = the tour and its
  steps, resolved and AI threads included) or `?where=<area|target prefix>&by=<name>[&by=…]
  &state=open|resolved|all&ai=1` (as the CLI; default open, no AI-started threads) -> `{me,
  comments: [{id, target, kind, item, title, part, words, want, to, waits, by, ai, created, edited,
  text, parent, thread, anchor, path, line, line_lost, quote, resolved, deleted, lost}], counts:
  {open, resolved, for_ai, for_person, by_area}}`; `GET /api/comments.txt?…` = the CLI text (Copy
  for AI); `POST /api/comments` `{target, text, line?, quote?, want?, to?}` or `{parent, text,
  want?}`; `PATCH /api/comments/<id>` `{text}` (own) or `{resolved: bool}`; `DELETE
  /api/comments/<id>` (own). Writes answer `{me, comment, comments}` (the item's comments); same
  write guards as every write (origin, JSON body); someone else's comment = 403. Tour JSON
  carries `comments` (open threads) on the tour, each step and each tours-list row.
- **Viewer** (`viewer/comments.js`, mounted by `tour_view.js` with a box in the step panel and one
  call after each render): the step's threads, "All on this tour (N open)" with Step links, a
  box to comment (Ctrl+Enter sends), Reply, Resolve (folded into a "Resolved by" summary) /
  Reopen, Edit / Delete on your own; a hover "+" in the code gutter starts a line comment, lines
  with open comments get a mark; open counts on the progress dots, the step list, the tour head
  and the tours list.
- **Specs tab** (`CoderComments.specs` in `viewer/comments.js`, placed by `spec_page.js` and
  `spec_branches.js`; design `docs/mockups/spec-comments.html`): every comment loads with the tab
  (`GET /api/comments?state=all&ai=1`), never on a timer. A line, spec header or word shows a
  comment bubble beside Approve on hover or focus ("…" → Comment…, key C, does the same); it opens
  the box under it: **Note | Remove | Change to …** (Change shows the words now and an editable copy
  with the keyword picker), a Why field, Cancel / Comment, Ctrl+Enter sends. With open threads the
  bubble turns into an always-on badge with the comment count (purple while every thread waits for
  the AI, accent when one waits for you) and the flags row gets the kind chip ("You: remove") and
  "Waits for you" / "For the AI". The badge unfolds the threads in place: comments (an AI's says
  "AI", tinted), a Change's Now / Change to rows with the changed words lit, a reply's branch link
  ("Branch: X · Draft · 3 edits", "Code: <worktree>"), a footer with who it waits for ("Waits for
  you: merge the branch" with Open branch / Merge myself… / Ask AI to merge on a linked open
  branch) and Resolve, a Reply box. Resolved threads fold to "✓ Resolved by … · N comments", or
  "AI merged branch X, as sam asked" / "branch X merged by sam" (click opens, Reopen). Threads whose line is gone show on their spec as "l3 gone". The summary
  sentence adds "N comments open: X for the AI, Y waits for you"; the outline counts open threads
  per card; "Only what needs me" keeps lines whose thread waits for you and hides the AI's, with a
  note saying so. Branches view: a badge per branch row; a branch's page has a Comments box (its
  threads and its edits', each labelled, and Comment on this branch).

## 7e. Location refs (backend built 2026-11-11)

A ref is one text line naming a place in an app, copied in the viewer and pasted to an AI chat,
a person or another program (like an editor pasting a location instead of the lines).
`scanner/coderstanding/refs.py` is the only place that parses, writes, resolves and prints one.

- **Text form**: `@<app> <target> [(<hint>)]`. App names match the registry ignoring case.
  Targets: `path:A-B` / `path:A` (lines of any repo file), `Class` / `Class#function` (the
  `views.resolve_target` forms), `doc.md#Heading`, `tour <id> [step N [lines A-B]]` (N is 1-based,
  `lines` = file line numbers of a line note or a selected excerpt), `comment <id>`, `spec <id>`,
  `memo <id>`, `rule <id>`, `term <id>` (a glossary word), and a Specs-tab line `spec|rule <id> l2`.
  The Specs tab's "…" menus (a line, a spec, a rule, a word) have **Copy address**: it copies this
  ref (never the text); a rule, word or line ref opens the Specs tab on it (`tab=specs&spcard=<folder>/<id>&spline=l2`, `SpecPage.reveal`). Examples in `tests/fixtures/refs.json` (the viewer's JS tests read the same file).
- **Hint for `path:A-B`**: the enclosing unit and the lines' offsets below the unit's first line:
  `(Class#function +3..+17)`, or `(Class +3..+17)` outside functions. If the file changed so the
  unit moved, the offsets find the lines again and a `warning` says so; without offsets (or when
  the unit is unknown) the lines stay as written and a `warning` says when they left the unit.
  Other hints are free text and ignored.
- **Link form** for other apps: `http://127.0.0.1:8517/?app=<app>&ref=<urlencoded ref text>`.
- **API**: `GET /api/ref?app=<app>&ref=<text>` -> `{ok: true, kind: lines|node|function|heading|
  tour|step|comment|spec|memo, app, path?, lines?: [A, B], target?, tour?, step?, comment?, card?,
  view: {...}, warning?}`; `view` = the viewer URL options that show it (`select`; `file` + `hl`
  A-B for lines; `tab=tours&tour=&step=` (+ `hl`, `comment`); `specs=1&spec=`; `notes=1&note=`).
  A miss is 404 `{ok: false, error, did_you_mean: [...]}`.
- **CLI**: `coderstanding ref "<pasted text>"` finds every `@app ...` line (junk around it and
  backticks are fine; `-` reads stdin) and prints what `read`, `tour --step`, `tour --comments`,
  `spec` / `memo` print; `read <app> "@app ..."` does the same. A ref that no longer resolves
  prints `error:` and the nearest targets, the others still print.

## 7f. Planned work: planned and added-manually items, stubs (built 2026-11-11)

Mock-up `docs/mockups/unbuilt.html` (approved 2026-11-11). Things the scan cannot show: work not
built yet, and real things it cannot see.
- **Kinds** (UI words): **Planned** = not in the code yet; **Added manually** = real, but outside
  what the scan reads (loaded by name, generated code, an outside service; `where` says where).
  Loaded-by lines (9b) stay their own thing.
- **Store** (notes.jsonl, `planned.py`): `node:<name>` with `made: planned|manual` (+ `hint`,
  `tags`, `level` like any note, and `stage` / `priority` / `importance` with the spec words of 7a,
  `spec` = a spec id, `where`); `node:<Class>#<fn>` with `made: planned` = a planned function on a
  real or planned class; `edge:A→B` with `made` = a planned (dotted) or hand-added (solid) line.
  Same authors / AI drafts / human-wins rules as every note; notes never touch graph.json, so they
  survive every rescan, and `Notes.key_exists` counts them (never "lost").
- **Stage**: an item's own stage, else its linked spec's (`stage_from: spec`), else `idea`.
- **View engine**: `ViewContext` puts them into its copy of the graph (`planned.hand_graph`, one
  step, the way loaded-by lines are added); show key `planned` (False: planned items left out;
  manual ones stay). Class rows get `made, made_label, where, stage, stage_from, priority,
  importance, spec, made_by, made_ai, matches {exact, close}`; function rows `stub` or `made` +
  stage and `matches`; lines kind `planned` / `manual`; the view `plan` = counts.
- **Stubs** (`languages/stubs.py`, one rule for every reader, `Member.stub`, in graph.json only
  when true): a body that is empty / `pass` / `...` with no comment or a TODO/FIXME comment, or
  one "not built" statement (`raise NotImplementedError`, `throw new NotImplementedException /
  NotImplementedError / UnsupportedOperationException`, Kotlin `TODO()`, GDScript `push_error("not
  implemented")`, any throw/raise whose message says "not implemented"). A docstring is not a
  statement. Never stubs: bodiless (abstract, interface) functions, constructors, Python
  `@abstractmethod` / `@overload`. Readers: Python, GDScript, C#, Java, Kotlin, JS/TS, C/C++.
  Test code is left out of the counts and the list.
- **Built** = `planned.is_built(item)`: not planned and not a stub (a Node, Member or view row);
  the one predicate later features (progress tracks) use.
- **Names that match real code** (`matches`): exact = the same id, name or last dotted part (a
  function: the same name on its class); close = the same words (`node_store` / `NodeStore`) or
  nearly the same letters. Adding an item whose name matches asks first (CLI stops, API answers
  `{ask}`); `--anyway` adds it. A planned function whose class gets a real function of the same
  name is built: same notes key, so its notes carry over with no copying. A planned class whose
  name is real now shows a "built now" banner (Merge = `plan --link`, Keep both = rename to
  `<name> (planned)`, Later); close names are only offered.
- **CLI**: `plan <app>` lists; `--add NAME [--on CLASS] [--kind] [--note] [--stage] [--priority]
  [--importance] [--spec] [--where] [--tags] [--level] [--links A>B,...] [--anyway] [--by]`,
  `--drop T`, `--link PLANNED REAL`, `--keep-both NAME`, `--accept T`; `set` edits fields. Text
  marks: `Name [planned]`, `Name [manual]`, `A ..> B`, `f [stub]`, `f [planned todo]`, `NOT IN CODE`
  on `node`; `--no-planned` on view commands.
- **API**: `GET /api/plan`; `POST /api/plan` `{name, on?, made?, fields?, links?, anyway?}` ->
  `{key}` or `{key, ask}`; `POST /api/plan/drop|link|keep|accept`; plan fields through `PUT
  /api/notes`; `?planned=0` on `/api/view`; `/api/meta` `plan: {stages, priorities}`.
- **Viewer** (`plan_view.js`): view option `planned` = hide | show (default) | only, remembered
  per project (view_options.js), a select at the end of the legend row beside the count; dashed plan-colour box with a hatched header and a "Planned" tab
  (pink while an AI draft), double-outline "Added manually" box with `where:`; dotted planned lines,
  solid manual lines; planned rows dashed and marked "planned", stub rows marked "stub"; toolbar
  count (click: only planned work); details: banner, Plan group (stage / work / importance
  pickers, spec), "built now?" links, Accept, + Planned function, Keep both, Delete; Edit mode
  "Add box" form (kind, name, what it's for, tags, plan, spec, a line from / to) that asks first on
  a matching name.

## 7g. Progress tracks (approved 2026-11-11, core + CLI + API built 2026-11-11)

Generic "how much is done" numbers for any project ("Draft 50% complete", a decomp's "78% proven").
- **Track** (`progress.py`, the one place that computes the numbers; CLI, API and view engine use
  it) = `name` + `of` (what it counts) + `done` (when one of them is done). Per project in
  settings.json `tracks` (a list; no rescan); a setting with a built-in name replaces it; a bad one
  is left out and listed (`note: track N: ...`), never fatal.
  - `of` (all optional, all must match): `units` `classes` (default) | `functions`; `files` (repo
    glob, `*` / `**`), `domain`, `tag` (the architecture rules' sides, `checks.side_matcher`);
    `file_kind` (one or a list; default: code and scenes, not supporting files); `lang`; `tests`
    (true: count test code too; default left out). Outside code is never counted.
  - `done` (exactly one): `{"tag": T}`; `{"field": F}` (the note field is filled, AI drafts too;
    `"by": "person"`: only a person's value); `{"fact": F}`: `tested` (a class: a test file has a
    line to it, `testcode.covering_tests`; a function: a test calls it,
    `testcode.function_test_index`), `built` (`planned.is_built`), `no_warnings` (no shown
    warnings; a function: its class's).
  - Built in, no setup: **Described** (classes, hint filled), **Tested** (classes, tested),
    **Built** (functions, built; planned functions count as not built).
- **Project truth stays outside**: a project's own script tags items through `set --file` (one
  `Class#fn tags=proven` line each). No project formats in Coderstanding.
- **History** (`<map folder>/progress.jsonl`, beside graph.json): every rescan adds a row
  `{scan, scanned_at, tracks: {name: [done, total]}}` (`scan` = graph.json's mtime in ns; the same
  scan replaces its row; last 200 kept). "Since last scan" = now minus the newest row of another
  scan; the trend = the rows of one track.
- **CLI**: `progress <app>` = one line per track: `Proven 26.9% (67/249) · +3 since last scan
  functions in game/** · done: tag proven`; `--track NAME` adds a line per domain, the trend and
  the items not done (40, `--all`); `--spec ID` counts a spec's (and its finer specs') linked
  classes and functions: a class link counts its functions on a functions track, a function link
  its class on a classes track, only units the track's `of` counts, lines ignored.
- **API**: `GET /api/progress[?track=NAME][&cards=specs|memos]` = `{tracks: [{name, of, done_rule,
  builtin, done, total, percent, delta}], problems, track, domains: [{domain, done, total,
  percent}], trend: [{scanned_at, done, total, percent}], cards?: {id: numbers}}`; `/api/view?track=NAME`
  gives each box `progress {done, total, percent}` (its own units plus the hidden classes folded
  into it; units hidden by filters not counted; boxes counting nothing get none), each level 0
  overview domain `progress`, and the view `progress {track, done, total, percent}`. `/api/meta`
  `tracks` = [{name, builtin, of, done_rule}] (the picker's list, no numbers).
  The served view's `progress` also carries `delta` and `trend` (`progress.history_numbers`; the
  history is the app's, so `Api.view` adds them, not the view engine).
- **Viewer** (`progress_view.js`; goals written before building, all checked by the e2e step
  "Progress tracks"): (1) a "Progress" select in the legend row beside Planned work: none, the
  built-in tracks, the project's own; view option `track` (`?track=Proven`, remembered per
  project, presets leave it alone but show Custom); (2) with a track, every box that counts at
  least one unit (domain cards too) gets a pill on its bottom edge, right side: a ring (done arc in
  `--done`) and "33%" (rounded down below 100, so only all done reads 100%); tooltip "Proven: 1 of
  3 done (33%)"; boxes counting nothing get none; (3) beside the select the whole project's
  "27% (67/242) · +3 since last scan" (tooltip: the last 8 scans' percents, the trend); (4) a click on a pill = a click on its box (selects it);
  the details panel shows the box's bar on top; (5) level 0 overview: a bar under each domain
  card's header ("Proven 55% · 32/58"); (6) the Specs | Notes sidebar: a chip "50% Proven" on
  every card whose (and whose finer cards') links count something; (7) choosing none removes
  pills, number and chips; (8) light, dark, contrast and extreme themes: `--done` per theme
  (contrast tests), ring and text checked in each.

## 7h. Specs page: behaviour lines (built 2026-11-25)

User asks (2026-11-25): tiny, easy-to-read specs with sub-specs; "EVERY button and such should end up
as a spec"; specs say **what, never how**: "If we give the specs to another AI we should get
FUNCTIONALLY the same program but its code could be different languages"; the AI cleans up, drafts
missing specs and adds new ones, but "should always run them by me": every part needs a human
approved flag. Small is a goal, not a rule: wordy is a warning, over complex is critical, both
limits configurable. Mock-up `docs/mockups/specs-page.html` (designed from the ground up, then fitted
to the viewer's tokens, chips and words).

- **Lines** (`spec_lines.py`): a spec's (or rule's) behaviours are list items in its body,
  `- WHEN you tap Reset → time goes back <!-- {id: l3, by: sam, links: [Timer#reset]} -->`.
  Keywords (EARS): WHEN (an event), WHILE (a state), IF (something goes wrong), WHERE (an optional
  feature), ALWAYS (true everywhere); text `trigger → result`. The trailing comment holds the line's
  details as a flow map, so the file reads and renders as a plain list; a hand-written line with no
  comment is a person's, approved, and gets an id on the next save. Details: `id` (`l1`, `l2`, ...,
  stable on rewording), `by`, `ai: true` (an AI draft) / `draft: true` (a person's draft; neither =
  approved), `links` (CLI targets: the code that does it), `fp` (`[target, fingerprint]` pairs when
  approved), `recheck`, `suggest` (one line = a rewrite, several = a split) + `why`, `remove` (+ `why`: a removal request), `ask` /
  `answer`, `conflict`. Damaged details make the whole card unreadable (listed, never overwritten).
- **Who may do what**: only a person approves (viewer writes, or `--by NAME`). **Every AI spec
  change goes through a Branch** (user, 2026-11-28): an AI's new lines, rewordings, splits, removal
  requests and new specs / rules / words are draft edits in a Draft branch (Spec branches below);
  main (the approved specs) changes only on a merge. On main an AI only asks (`ask`), notes a
  conflict, links code (`links`) and marks Still true: none of them changes words. A person's direct
  edits on main stay as they are. Approving applies a suggestion (a split inserts the new lines
  after it) and stamps the links' code; an open question blocks approving. A person's edit approves
  the line; rewording a built line sets `recheck` (the code may not match the new words) until
  Still true. `ai: true` lines, `suggest` and `remove` on main are old AI drafts from before the
  rule (still shown and decided as below) until `specs <app> --move-ai-drafts` moves them.
- **Removal** (user, 2026-11-26: "we should not allow you to remove them! BUT allow you to request a
  human removal!"; 2026-11-28: through a Branch): an AI never deletes on main. Its removal request
  (`--suggest-remove --why`) is a `remove` / `remove-card` edit in a Draft branch, merged by a
  person; its `--delete-line` / `--delete` only drop its own branch edit
  (`SpecBranches.ai_drop`). Old requests still on main: on a line `remove: true` + `why` in the
  details, on a card `remove: <reason>` in its front matter. A person approving deletes
  (`approve_line`, `approve_removal` = CLI `--accept --by`, `POST /api/<folder>/<id>/accept`);
  rejecting keeps the item and drops the request (`reject_line`, `keep` = `--keep --by`, `POST
  .../keep`). A request counts as waiting for a person, is a `think` queue item, and is skipped by
  Approve branch (a deletion is always its own decision). The page and viewer are people, so their
  DELETE routes stay. The viewer shows an old request as a quiet "AI asks to remove this" pill that
  opens a note with the reason and Remove / Keep; it counts in the summary ("N removals asked") and
  under Only what needs me.
- **Reality** per line from its links (`Cards.reality`): `none` (no known code), `planned` (a stub,
  `planned.is_built`), `built`, `tested` (`testcode.function_test_index`, else the class's covering
  tests). **Stale** = a link's fingerprint changed since approval (the notes' fingerprints, DESIGN 10).
- **Issues** (`spec_lines.text_issues`, `spec_page.SpecPage`): line: Over complex (critical; more
  than `conditions` conditions in the trigger: 1 + its and / or / unless / except), Wordy (more than
  `line_words`), That's how (a word from `spec_how_words`: localStorage, database, API, modal ...),
  Conflict (critical, AI note), Stale, Recheck, Unknown link; spec: Over complex (more than
  `node_lines` lines), Too deep (`depth`), Big spec (`node_words`). Limits in settings.json
  `spec_limits` (defaults 20 / 150 / 2 / 10 / 3) and `spec_how_words`; never a rescan.
- **Rules and glossary**: two more card kinds on the same store (`cards.RULE` in `rules/`, lines like
  a spec's, true everywhere; `cards.TERM` in `glossary/`, title = the word, text = its one meaning).
  Lines name them as `[[Rule title]]` / `[[word]]`. An AI's new rule or word is a `new-card` branch edit; old AI drafts on main are accepted like any card.
- **Page** (`spec_page.SpecPage.json`, the one builder): the spec tree with each line's approval,
  reality, tests, focus ids and issues, each spec's own issues and a roll-up (`crit`, `need`, `warn`,
  `lines`, `tested`, `built`; a branch shows the worst under it), rules, glossary, totals, and the
  **review queue**: `crit` (critical first), `quick` (a branch's AI edits: the branch view adds them,
  approve all in one click; main has none, since every AI word change is a branch edit), `think`
  (questions, a person's drafts, AI-drafted cards, old AI drafts on main with the
  `--move-ai-drafts` hint).
- **API**: `GET /api/specpage`, `GET /api/specpage.txt` (= `specs <app> --lines`, the tab's Copy for
  AI) (lines and nodes carry `remove`, the reason is the line's `why`); `POST /api/specs|rules/<id>/lines` `{kw, text} | {line: "WHEN x → y"}, links?, position?`;
  `PUT .../lines/<lid>` `{kw?, text?, links?}`; `DELETE .../lines/<lid>`; `POST .../lines/<lid>/approve
  | reject | still-true | answer {answer}`; `POST /api/specpage/approve` `{items: [{folder, card,
  line?}]} | {branch: card id, folder?: specs|rules}` -> `{approved, skipped, page}`; `PUT /api/specpage/limits` `{limits?,
  how_words?}`. Line writes answer the whole page (the roll-ups change). Rules and glossary cards use
  the card routes (`/api/rules`, `/api/glossary`).
- **CLI** (for the AI; without `--by` every word change is a draft edit in a branch: `--branch
  ID|TITLE`, else a new Draft branch named after the change; a change to a line or card an open
  branch already edits joins that branch, so there is no clash, and a Ready one refuses until a
  person moves it back to Draft): `spec <app> <id> --line "WHEN x → y" [--line-links A#f] [--why
  ...]` (an `add` edit), `--line-id l3` with `--line-text` or `--suggest "..." ["..."] [--why]` (a
  `change`; a split adds the extra lines after it), `--suggest-remove --why "..."` (a `remove`, on a
  whole spec / rule / word a `remove-card`), `spec <app> --add "Title" [--parent] [--links]
  [--text]` / `term <app> --add` (a `new-card`; no stage or priority until merged), `--delete-line`
  / a card's `--delete` (drops only your own branch edit: on that line, the add edit `--line-id
  e2`, or your new card); on main: `--ask`, `--conflict`, `--line-links` alone, `--still-true`,
  and a card's `--set` of stage / priority / importance / links / level / parent (never title or
  text). Person only (`--by NAME`): `--answer`, `--approve-line` (deletes a requested line),
  `--reject-line`, on a card `--accept` (deletes a requested card) and `--keep`. `spec-rule` and
  `term` work like `spec`. `specs <app> --lines` prints the page (`✓` approved, `~` AI draft, `?`
  draft; `[reality, issues]`). `specs <app> --move-ai-drafts`: once, moves every old AI draft on
  main into one Draft branch "AI drafts (moved)" (AI lines → adds after the line before them,
  suggestions → changes (+ adds for a split), removal requests → removes, cards nobody touched
  (and all under them) → new cards with their lines); a question on a moved line rides in the
  edit's why, other questions stay on main; it backs up `specs/`, `rules/` and `glossary/` first
  into `<data>/specs-backup-<date-time>/`, prints what moved and which cards keep AI fields on main
  (a person touched them); a second run finds nothing.
- **Viewer** (`viewer/spec_page.js`, a **Specs** tab beside Tours; `?tab=specs`; design:
  `docs/mockups/specs-readable.html`, readable rebuild 2026-11-26): top bar = search (every spec and
  rule), "Only what needs me" (hides approved lines with no flags; replaces the old review queue) and
  the page "…" (Limits… dialog, Copy for AI, Reload, Add a spec / rule / word, on a branch Approve
  every AI edit in this branch (`POST /api/branches/<id>/approve`), Show: Everything / needs me /
  Must fix / Worth a look / Not built / Code changed); one summary sentence (lines, approved, drafts
  (main's unapproved lines plus the AI's edits in open branches, or in the branch you view),
  questions, must fix). Outline + reader: the tree of titles on the
  left (worst flag as a dot; the spec you are reading is marked, scroll-spy by IntersectionObserver),
  one branch (or Rules, or Glossary) at a time on the right as rounded nested cards with a tint step
  per level. A line = approval mark, keyword column, rich text (`[[word]]` dotted with its meaning,
  `[[Rule]]` as a chip), flags (warning = dot + word; question / must fix = pill; "AI has a rewording"
  opens Accept change / Keep mine; the question pill opens the answer field), Approve on hover/focus
  (disabled while a question is open; a spec's or rule's title and why, and a word, get the same hover
  Approve wherever they wait for a person: an old AI draft card on main, an AI's new card or
  title-and-why edit in a branch, which it approves as that edit), line "…" (Approve, Reject, Edit words, Details, Show in graph,
  Still true, Delete). Spec "…": Approve all drafts, Approve title and why, Add a line, Add a sub-spec,
  Edit, Details, Delete. Word "…": Approve, Edit, Reject/Delete. Details modal: approval and who, code
  state, tests, code links with Show in graph (the graph tab focused on them), code changed since
  approval + Still true, flags and AI notes, id and path. Pin headers (default on, remembered per
  browser): the headers you are inside stay stacked at the top (sticky; stuck marks re-checked only
  when IntersectionObservers fire). Collapse (2026-11-26, user: "We should have a collapse option"): every
  spec, rule and the Glossary card folds to its header from a small chevron button left of the title
  or a click on the title row (not the "…", count or links); a folded header shows a quiet summary
  ("6 lines · 2 need you"). Page "…": Collapse all / Expand all; spec "…": Collapse children. Remembered
  per app in this browser (`localStorage`, key `coderstanding.specs.folded:<app>`). Search and filters
  show every match open (the chevron is off meanwhile); picking a card in the tree opens it; editing or
  adding in a card opens it. Folding redraws nothing, so Pin headers and focus carry on. Narrow (container below 860px): the outline becomes a dropdown;
  below 520px the keyword sits above the text. The Specs | Notes sidebar stays as it is.
- **Comments** (DESIGN 7d, 2026-11-28): lines, specs, rules and words take comment threads (Note,
  Remove, Change to …) in the reader; `specs --lines` shows the open ones under their line and
  counts them in its header; the summary sentence and the outline count them too.
- **Spec branches** (idea): pending spec edits that merge into the approved specs, linkable to a code
  branch; the code side is the branch diff (7i).

## 7i. Branch diff: what a code branch changed in the structure (built 2026-11-26)

User ask (2026-11-26): "even supporting it actually scanning branches and it showing the CODE
structure changes and such": the code side of spec branches (7h; a spec branch may link to a code
branch or worktree). Backend, CLI and API only; the page is still being designed.

- **Input**: the branch's own map (`worktree_app`, one map per worktree, refreshed like any reading
  command) against the base **as it was where the branch split off** (default, like GitHub's
  three-dot compare: only the branch's own changes; `--base`, default `main`). The split commit is
  `git merge-base` (a read-only git call; packed objects cannot be read from git's files); its files
  come from `git archive` into a temp folder (removed after: no checkout, no worktree), scanned once
  into `<data>/basemaps/<commit>/` and reused. `--against-now` (API `against_now=1`) compares with the
  base's current map instead. A branch name finds its worktree among the repo's git worktrees by
  reading git's files (`worktrees.checkouts`: no subprocess, nothing checked out, nothing written); a
  branch with no worktree is a plain error naming the checked-out branches. `--repo PATH` or the
  current worktree work too.
- **Compared** (`branch_diff.py`, `diff_graphs`; one pure function, `compare_branch` finds and maps
  the two checkouts): own non-test classes and modules added, removed, changed (members added or
  removed, file moved, size change, `edited` = its code fingerprint differs; empty file-level modules
  are skipped); links = class-to-class lines added and removed (by pair, with their kinds); spec lines
  whose linked code `changed` (fingerprint differs between the two maps) or `removed` (the base had
  the code, the branch has not; links the base never had are new code, not a change; the specs read
  are the branch's own, `target_key` and fingerprints as `Cards.stale_links`); test functions added
  and removed (functions of runnable test files named like tests).
- **Output**: first line `<app> diff <branch> vs <base>: +3 classes · −1 link · 4 spec lines touched ·
  +2 tests` (only what is not zero, else `no structure changes`), then short lists (8 rows, `--all`
  for every row and member). `GET /api/diff?app=&repo=|branch=&base=` returns the same data:
  `{app, base, branch, summary{counts}, summary_text, classes{added,removed,changed}, links{added,
  removed}, spec_lines[{card, line, text, links[{target, state}]}], tests{added,removed}}`; a plain 400
  when nothing can be compared.
- **Cost**: the first diff of a commit scans it (like a rescan, warm cache helps little); later ones
  only refresh the branch's map.

### Spec branches (built 2026-11-26)

User asks (2026-11-26): "I saw a spec I want to change but rather than JUST editing it I want it to be
part of a new change"; "maybe we do spec 'branches'? following a very GitHub-like way of doing
things?"; later: pick many approved lines that are not built yet and tell the AI "do this". Mock-up
`docs/mockups/spec-changes.html` + `.notes.md` (approved: "looks good"). User decisions: the term is
**Branch**; a person may still edit an approved line's words directly on main (branches are for
tracked changes to build); Coderstanding's own records, not git branches; only the person marks
Ready and merges, or an AI merges when a person told it to (user, 2026-11-28); every AI spec change
(a rewording too) goes into a Draft branch (user, 2026-11-28; it replaced "AI rewordings stay
suggestions on main").

- **Main** = the approved specs, the truth about the program now. A **branch** (`spec_branches.py`)
  is a named set of edits that are not true yet: add a line, change a line (before → after), remove a
  line, **build** a line (an approved line with no built code, words kept), a new spec / rule /
  glossary word, or removing one, or a card's title and why (`change-card`: before → after; a word and
  its meaning). Main never changes until a merge.
- **Storage**: `<data>/branches/<id>.md`, front matter only (title, why, by, ai, state, created,
  batch, code {worktree, branch}, merged (a time) + merged_by, merged_ai, merged_asked, merged_asked_in,
  closed, code_merged + code_merged_by, from_comments, and an `edits:` block list: id, kind, folder, card,
  line, after_line, before, before_text, after, links, title, text, parent, fp, made, by, ai, why); batches in
  `<data>/branches/batches/<id>.md` (title, branches in order, code one|each|none, worktree). Plain text,
  synced with the data repo (`!/*/branches/` in its whitelist).
- **Base and clash**: each line edit keeps `before` (main's words then) and `fp` (its code's
  fingerprints then). A clash = two open branches touch the same line or card, or main's words no
  longer match `before` (or the line is gone). A clash blocks the merge; fix it by merging or closing
  one branch, taking the edit out, or (main changed) **rebase**: the base becomes main's words now.
- **Life cycle**: draft → ready (a person OKs it) → building (code linked: in a batch with a
  worktree, or `--code-worktree/--code-branch`) → built (shown, never stored: the code checks pass)
  → merged (archived; the file stays) · closed any time. **Merge checks**: code built (the linked
  parts changed since the base; new / changed / build lines have built code), every new line has
  links, tests (each such line `tested`), the code merged into main, marked Ready, no clash, and "you
  approve the edits". Only "no clash" (and "has edits") blocks; merging is the approval.
  **Merge asks first** (user, 2026-11-26: "Merge should ask me if the code's complete"): each open
  check carries a plain-words `warn` ("The code branch X isn't merged into main yet", "2 lines aren't
  built yet", "Not marked Ready", ...); `branch_json.warnings` lists them. With any, `merge` raises
  `NeedsConfirm` unless confirmed: the page shows a dialog (Merge anyway / Cancel), the API answers
  409 `{needs_confirm, warnings}` unless `confirm` is true, the CLI refuses unless `--anyway`. Ready is
  only a warning line. **Code merged into main** skips the whole question (user, 2026-11-26): an AI (or
  person) marks it after merging the code branch (`--code-merged`, records who and when), or it is
  detected: the linked code branch's tip is in main's history (`filewalk.git_in_history`, read-only
  git, no checkout) and differs from the branch's start commit, recorded in `code.start` (the
  merge-base with main) when the code is linked, so a fast-forward merge counts and a new branch
  with no commits does not (no recorded start: the tip must differ from main's tip). Merge then goes
  straight through, in the page, CLI and API alike; only a clash still blocks. Built checks read the app's main map (after the
  code merges and is rescanned); `/api/diff` shows the code branch itself.
- **Merge** goes through the cards' line operations: a person's change = `edit_line` (approves,
  recheck when it was built), an AI's change = a suggestion approved (`note_line` + `approve_line`, so
  the line keeps the AI as author), adds = `add_line` (+ `approve_line` for an AI's) at `after_line`,
  removes and removed cards last, build = approve if needed + Still true, change-card = the card's
  title and why written as the edit's author; when the branch shows Built,
  changed lines are stamped too. A line with an open question on main blocks the merge.
- **Who**: an AI starts Draft branches (`branch <app> --new`, or by itself through `spec --line /
  --suggest / --suggest-remove / --add`, 7h CLI) and adds edits only to Draft branches (its edits are
  `ai: true` drafts; it may reword or drop only its own); a person marks Ready, moves back to Draft,
  closes, rebases, approves an AI's edit (one, or all of a branch's at once) and merges (`--by NAME`;
  the viewer is a person), or an AI merges when a person told it to: `--merge --asked C` (C = their
  open `want: merge` comment, 7d Branch links); the asker is the approver of every edit, the branch
  records `merged_by: claude`, `merged_ai: true`, `merged_asked: <person>` and shows "merged … by AI,
  as sam asked".
- **Batches**: Ready branches grouped in build order, code = one worktree for the batch (named after
  it), one per branch, or none yet; with code they turn Building. The batch brief
  (`branch <app> --brief ID`, `GET /api/batches/<id>.txt`) tells an AI what to build, in order.
- **CLI**: `branch <app>` (list), `--new "Title" [--why]`, `branch <app> <id>` (show: checks and
  edits), `--change CARD --line-id L --to "WHEN …"`, `--remove CARD --line-id L`, `--add CARD --line
  "…" [--after L] [--links]`, `--build CARD[:L]` (CARD alone: every unbuilt approved line in it and its
  sub-specs), `--remove-card CARD`, `--new-spec/--new-rule/--new-word TITLE [--text] [--parent]`,
  `--folder rules|glossary`, `--edit-id E --to/--links`, `--drop-edit E`, person: `--approve-edit E`,
  `--change-card CARD --to "Title" [--text "why"]`, `--new "Title" --from-comment ID` (7d Branch links),
  `--ready`, `--draft`, `--close`, `--rebase [--edit-id E]`, `--merge [--anyway]` or an AI's `--merge
  --asked C` (lists the open items
  and refuses without `--anyway`), `--code-merged` (an AI may); `--code-worktree PATH
  --code-branch NAME`; `--batch NAME --branches a,b --code one|each|none`, `--brief BATCH`.
- **API**: `GET /api/branches` (list, batches), `GET /api/branches/<id>` (+ checks, edit_list), `POST
  /api/branches {title, why?}`, `PUT /api/branches/<id> {title?, why?, code?}`, `POST
  /api/branches/<id>/ready|draft|close|merge|rebase|code-merged|approve {edit?, confirm?}` (approve = every AI edit; merge with open
  items: 409 `{error, needs_confirm, warnings}`; an AI's merge `{ai: true, asked: C}`: the CLI's check, no
  confirm), `POST /api/branches/<id>/edits {kind,
  folder?, card, line?, after?, links?, after_line?, title?, text?, parent?} | {kind: build, card,
  whole: true} | {items: [{folder, card, line?}]}` (many builds), `PUT|DELETE
  /api/branches/<id>/edits/<eid>`, `POST …/edits/<eid>/approve`, `POST /api/batches {title,
  branches, code}`, `GET /api/batches/<id>.txt`. `GET /api/specpage` lines carry `pending` [{branch,
  title, kind, edit, clash}] and `clash`; `?branch=<id>` answers the branch view: main with diff rows
  (`diff`: before / after / removed / added / build, `edit`, `others`), new cards (`diff: added`),
  per-card `edits`, and `branch` (the branch with checks).
- **Viewer**: a Specs | Branches switch in the Specs tab's top bar. Specs view: a **Viewing** bar
  (main: "N lines have edits waiting in a branch"; a branch: its state, edit count, "New edits go
  here", the added / removed key, Open branch); the switcher menu lists main and open branches, "+ New
  branch…", All branches. On main a touched line shows a quiet teal "Changing / Removing / To build in
  <branch>" (the name switches to it) and a "Branches clash" pill. On a branch: Before (red tint) /
  After (green tint) with changed words lit, Removed, Added, labelled in words, never struck through;
  a build line keeps its look with a small "to build" mark; outline counts edits per spec. Line "…":
  Edit words now (on main, right away), **Change / Remove / Build in a branch…** (an editor in place:
  approved words, new words, a branch picker with "+ New branch…", Add to branch); spec "…": Add a line
  / Build / Remove in a branch…; "+ Add a line in a branch" (on a branch: "to this branch") under the
  top spec. **Not built yet** (pill beside Only what needs me): approved unbuilt lines get a tick box
  and a pick bar "N picked · branch · Add to branch". Branches view: batches (state, code, Copy brief
  for AI), open branches (edits in words, batch, code, clash or all checks pass, state pill; Ready
  ones have a tick box → pick bar → **Make a batch** dialog: name, order by drag or ↑, code one / each /
  none, Copy brief for AI, Make batch), merged and closed folded. Branch page: why, from main N ago,
  by, batch, code; **Ready to merge?** checks with Mark ready, Approve and merge (off while blocked; with open items it asks first: a dialog listing them, Merge anyway / Cancel),
  Close without merging, clash rows with "Use main's words as the base"; **Code changes** (when the
  branch links a checked-out worktree path or a git branch and `GET /api/diff` answers: its summary
  line and lists; else "not available yet"); **Edits** grouped by card. Viewing is remembered per app
  (`localStorage` `coderstanding.specs.viewing:<app>`).

## 7f. Auto-sync of the data folder (built 2026-11-28)

The data home is often a private git repo (one folder per app). Opt-in, the viewer keeps it in
step by itself, so spec edits reach the remote without a manual `sync.sh`.

**Goals (checkable).** (1) Off unless the user setting `auto_sync` is `true` in
`<config folder>/settings.json` (`userconfig.setting`). (2) A viewer write (any per-app POST/PUT/
PATCH/DELETE except `/api/layout`) starts or restarts one timer (5 s); nothing else runs, no
polling, no watcher. (3) When it fires: big files out (`CODERSTANDING_SYNC_LIMIT_MB`, 50), `git add
-A`, commit `<app>: <specs, notes...> edited (<who>)`, `pull --rebase --no-autostash`, push; the
same steps as `sync.sh`, in `datasync.py` only. (4) Only when the app's data folder is in a git
repo with a remote that is not the app's own code repo; else silent. (5) Never breaks the save.
(6) `coderstanding sync [<app>]` runs the same by hand (no app = the whole data home).
**Non-goals.** No pull on start or on a schedule, no auto-resolve, no autostash, no sync of a data
folder that lives inside the app's code repo (that repo's owner pushes), no token storage.

**Approaches compared.** (a) A hook per route: many edits, easy to forget one. (b) A file watcher
or poller: background work the tool must not do. (c) One hook in `route_write` plus a trailing
timer (chosen): one place, work only after a save. What changed is read from `git status` (folder
names: specs, rules, glossary, branches, memos, tours; notes.jsonl, fields.md), not from routes.

**Auth.** Never in git config or a remote URL. Optional setting `auto_sync_token_file` (a path):
its text is sent as `Authorization: token <text>` through `GIT_CONFIG_COUNT/KEY_0/VALUE_0`
(`http.extraHeader`) for the pull and the push only. Without it git uses the user's normal
credentials (`GIT_TERMINAL_PROMPT=0`: a prompt becomes a failure, not a hang).

**Failures.** Offline, login refused, push rejected: the commit stays, the page shows a quiet note
("Not synced: ..."), the next save tries again. A **conflict** (rebase cannot apply): the rebase is
aborted (repo clean, local commit kept, nothing lost), a marker `.git/coderstanding-sync-conflict`
lists the files, and the page shows a visible warning "Sync stopped: conflict with the remote in
<files>. Use git to sort it out." until a sync works. While the marker exists, saves still commit
locally but do not push; `coderstanding sync` retries, and when it stops again it prints the files,
the data folder and the plain git steps. The page learns the state from the existing 3 s page
heartbeat (`/api/alive` carries `sync`: {app: {level, text}}); no extra request.

**Idle exit.** A waiting timer or a running sync counts as busy (`Hub.busy`), so the helper does not
quit before the push. Offline guarantee (18): the opt-in `git pull`/`push` run in a separate git
process the user switched on; every other git call stays `GIT_OFFLINE`.

## 8. Tech stack and external dependencies

A second tab in the viewer (graph | stack & deps), filled by a **stack reader** step in the
scanner. Same data for the CLI: `coderstanding deps <app> [name]`.

What it reads:

| source | gives |
|---|---|
| `project.godot` | Godot version (`config/features`), renderer, C# enabled, autoloads |
| `addons/*/plugin.cfg` | Godot addons with name, version, author |
| `*.csproj`, `Directory.Packages.props` | target framework, NuGet packages + versions, project references |
| `pom.xml` | project name/group/version/packaging, modules, dependencies (`maven` deps `group:artifact`, `${property}` and `dependencyManagement` versions filled in) |
| `build.gradle(.kts)`, `settings.gradle(.kts)` | Kotlin/Android plugin as the stack name, `group:artifact:version` dependencies (the same `maven` deps and `graph.stack["maven"]` list as `pom.xml`, entries with `build: gradle`), included modules |
| `package.json`, `requirements*.txt`, `pyproject.toml` | JS/Python deps for tools or web parts |
| `Dockerfile`, `docker-compose*.yml` | base images, services |
| `.gitmodules` | vendored repos |

Usage: the resolver does not drop outside types. It records them per class and maps
them to a dependency where it can: C# `using` namespaces → NuGet package (by the package's
root namespace), GDScript classes from `addons/` → that addon, Godot API types → "Godot
engine" (counted, not listed one by one). So the tab shows, per dependency, which classes
use it and how much, and a class's detail panel lists its external dependencies.

Addon scripts are not graph nodes by default (they are skipped by the file walk); they show
up here as one dependency each. You can mark an addon as "in the graph" in notes if it is
your own code.

Slim text:

```
$ coderstanding deps mygame
stack: Godot 4.5 (Forward+), GDScript, C# net8.0
addon dialogic 2.0 - used by DialogueBox, NpcTalker
nuget Newtonsoft.Json 13.0.3 - used by SaveSystem
godot-api 214 refs in 38 classes
```

### Outside code in the graph

Packages and addons also show **in the graph** as outside nodes (rounded boxes), one per
dependency, with lines in and out listing their calls (`Viewport → phantom_camera:
follow_target, set_priority`; `phantom_camera → Viewport: signal became_active`). They are
always "visible" at every level, so hidden classes' calls to them fold to the visible owner
like any other line. A toolbar switch hides all outside nodes.

- **Addons are never drawn in full in the core graph.** The core repo does not know an addon's
  insides, only what crosses the boundary. Each addon is one node, so you see what goes in and
  out and how.
- **Your own addons in other repos** (an addon for a game): `coderstanding link mygame
  myaddon` registers it as an addon of the game. Scanning the addon records which game
  classes, signals and hooks it uses; the game's graph then shows one "myaddon" node with
  those lines. Open the addon's own graph to see its insides.
- **The Godot engine API** would connect to almost every class, so it is not a node by
  default; each class's details list the engine types it uses.

- **Library code inside the repo** (built 2026-11-11). A decompiled or vendored C project has statically
  linked libraries (C runtime, graphics, sound) in the same folders as the game. The per-app
  `library` setting lists rules (path glob, `name:`, `tag:`, `domain:`; `library.py`). Decision:
  applied at **view time** (when the map is loaded, `App.checked`), not at scan time, because tag and
  domain rules read the notes, and a rule change then needs no rescan. A marked node becomes an
  `external` node with the `library` flag (kept in memory only; `graph.library_kinds` remembers the old
  kind so a changed rule list undoes it). The viewer's outside-code switch and `--all` already handle
  external nodes. When the marks change, `guess_levels` and `check_graph` run again over the own code,
  so library nodes give no hub, god, cycle or unused warning and no level to anything; their notes and
  domains stay (folder-rule domains too). Costs one pass per mark change, nothing per request.

### Inside the repo (built 2026-11-26)

A Stack-tab section after Dependencies: one row per pair of **top-level parts** (the first folder
of a file; root files belong to no part), "A uses B", with how (edges between the parts: `linked`;
loaded-by links from `Notes.loaders`, 9b: `loaded by name`), the link count and the three most used
modules of B. A part using itself is left out; a repo with one part shows one quiet line. It is
worked out per request (`stack.internal_deps`, no second walker: it reads the graph's edges and
`Notes.loaders`), so loaded-by edits show without a rescan. `/api/stack` carries it as `internal`;
`warnings <app>` prints `inside the repo: A uses B (...)` lines after the `outside` line.

### Communications nodes (built 2026-10-30)

Sockets and network endpoints are their own nodes, so "what talks to the network" is one look.
Built on data the readers already collect (no new scan pass): `stack.py` reads each class's outside
refs and field members against one fixed table, `COMM_TYPES` (`comm_for` looks a name up per language):

- Godot (GDScript and C#): WebSocketPeer, WebSocketMultiplayerPeer, ENetMultiplayerPeer, ENetConnection,
  StreamPeerTCP/TLS, TCPServer, PacketPeerUDP, UDPServer, HTTPClient, HTTPRequest, WebRTC peers.
  C#: TcpListener, TcpClient, UdpClient, Socket, HttpClient, ClientWebSocket, HttpListener.
  Python: `socket.socket`, `websockets.serve/connect`, `asyncio.start_server`, `HTTPServer`,
  aiohttp `ClientSession` / `web.Application`, `discord.Client`. JS/TS: `WebSocket`,
  `net`/`http`/`https` `createServer`.
- **It is a node when** the class holds a field of that type, creates one, or calls a (non-constant)
  function on one. Type checks (`is` / `as`), bare locals, parameters, return types and constant reads
  (`STATUS_OK`) make none. Names the reader loses at the import (socket.io `Server`, discord.js
  `Client`) are not detected: no guessing.
- **Identity**: one node per (owner class, field, type): `comm:<owner-id>#<field>`; a socket only made
  or called in code: `comm:<owner-id>@<type>`. Never the address or port, so ids survive rescans and
  edits. Several fields of one type in a class share that type's calls and role.
- **Kind**: an `external` node with namespace `comm` (so it is always visible, never expands, is
  skipped by the checks and the layout puts it beside its user, like outside code); `file` is empty so
  it is no class of a file type. Its facts are in `node.comm` = `{type, role, owner, field, messages,
  at}`. The owner's edge reuses `composition` (it holds a field) or `dependency`, with the calls made.
- **Role** from the called names (`listen`/`bind`/`create_server`/`serve`... = listens, `connect*`/
  `create_client`/`request` = connects, both = both), else from the type (servers listen, HTTP and
  client types connect), else none. Default name: `_server · TCPServer (listens)`; give it your own
  with a `hint` note on `node:<id>` like any node.
- **Messages**: GDScript `@rpc` functions set `Member.rpc` to their mode words (`any_peer call_local`;
  no mode word = Godot's `authority`); they are listed on the *class* (details "Remote calls", text
  `rpc Class: f, g`), since an RPC belongs to the declaring class, not to a peer.
  JS/TS event names read by the reader (`this.sock.on("message")`) are the comm node's `messages`.
- **Network messages (RPC)** (`rpc_messages.py`, a text pass after the HTTP one, built 2026-11-11): each
  class with remote-callable functions gets one message node per sending class, `comm:<class>#<sender>`
  ("Net messages ← Chat", comm type `rpc`; messages with no known sender share `comm:<class>#(not sent)`;
  a message sent from two classes is a row in both; a box over `SPLIT_BOX_ROWS` (25) rows is split by the sending function,
  `comm:<class>#<sender>#<function>`, each message in the box of the function sending the most of them) whose function members are the messages that sender sends (a real app: 181 rows in 1 box per
  handler became 48 boxes, the biggest 102) (line = the handler's definition; `comm.directions` =
  name -> direction). Lines: sender `dependency` message node (calls = (sending function, message), detail
  `rpc`, through `link_caller`, shared with the HTTP clients), message node `dependency` handler (one
  call per message, message row -> handler function). Like every comm node it is always shown; it opens
  like a class (`expand=<id>`, never by `*`/Expand all) into one row per message, so the map reads
  sender -> message -> handler, and folded it is one box per handling class. A comm node is never a
  hidden class's owner (`ViewContext.owner`). **Direction** from the mode alone (Godot, and C#'s
  `RpcMode` words): `any_peer` = client→server, or `any` when a sender broadcasts it (`.rpc()`,
  `rpc("f")`); else server→client. Names (`_c_`/`_s_`) are not read. **Senders**: every mention of a
  message's name outside comments except its `func` line and plain local calls `f(...)`: `f.rpc_id(..)`,
  `f.rpc(..)`, `rpc_id(1, "f")`, an exact `"f"` string (send helpers like `_send(peer, "f", args)`),
  `f` as a Callable value. A name handled by several classes goes to the sender's own, else to the only
  one the sender already has a line to, else stays unresolved. Readers per file type in `SEND_READERS`
  (GDScript now). Text: `node` prints `sends:` / `handles:`, the message node `messages (N):`; `find`
  hints `message client→server`. Viewer: rows show `c→s`, `s→c`, `⇄`; details "Sends messages",
  "Remote calls" with directions.
- **Switch**: `show.comm` (default on; CLI `--no-comm`, API `comm=0`, viewer "Communications"), apart
  from Outside code. Text tags the node `[comm]` and adds `comm <node>: owner X, role, messages ...`.
- **HTTP routes and clients** (`http_routes.py`, a text pass after the stack reader; literals only, no
  data flow). Server routes: Python `path == "/x"`, `path.startswith("/x/")`, `ROUTES = (...)` tables,
  method + path pairs, `"/x", lambda` / dict / tuple route tables, Flask/FastAPI `@app.get/route`,
  aiohttp `add_get/add_route/web.get`; JS/TS `app|router.get/post/...("/x")`. Each owner class gets one
  node `comm:<owner>@http.server` (role listens, messages = its routes; `:id`, `<id>`, `{id}` cut the
  route there). Clients: `fetch(...)`, `fetch(wrapper("/x"))`, axios, `$.get`, XHR `open`, any JS call
  whose first argument is a literal path (kept only if it matches a route), Python
  `requests/httpx/session.get(...)`, `urlopen`, GDScript `.request("http://...")`; a template literal
  keeps its static prefix. A client path matches the longest route that is the path or a segment prefix
  of it (query and trailing slash ignored): the client gets a `dependency` edge to that server node
  with each matched route as a call. A relative path with no match is dropped; an unmatched URL with a
  literal host (or a non-local host) makes `comm:<owner>#<host>` (type `http.client`, role connects,
  messages = the paths). Only a relative path or a localhost URL links to a server.
- Left out: host/port values of servers, payload kinds, untyped calls, raw C `socket()`, route
  regexes, routes built from variables.

## 9. Views and interface bindings

**All types**: every node, interfaces included, `realization` edges drawn.

**Concrete**: interfaces are removed. Abstract classes stay as nodes when they have real code
(any method with a body, or fields); a pure abstract class (only abstract members) is treated
like an interface and removed.
Every edge `X → IFoo` becomes `X → Impl` for each bound implementation, with its text
prefixed "as IFoo" ("as IEffectSink: pushes effect requests"). `realization` edges are not
drawn.

**Bindings** say which classes stand behind an interface:
- Exactly one implementation in the repo → bound automatically.
- More than one, or none → listed in the viewer's "Needs binding" panel. You pick one or
  more implementations; that is saved to notes.
- No DI analysis. If you want a different binding than the scanner's guess, set it.

### 9b. Loaded-by links (classes loaded by name)

Some classes nothing references in code: plugin registries load files by name, `__main__` is
started by `python -m`, an engine or tool loads a file. Say so by hand: "A is loaded by B".
- **Store**: notes fields on A: `loaded_by` (list of class ids) and `loaded_how` (short text, one
  for all its loaders, e.g. "auto-loaded by the language registry"). Same author / AI-draft
  rules as every note field. The planned interface `bindings` are another thing (interface to
  implementations), so they are not reused.
- **Pattern rule**: `settings.json` `loaded_by`: `[{"loaded_by": "<class id>", "files": "<glob>",
  "how": "..."}]` gives every class in a matching file that link (same glob as warning rules, so
  twenty language modules need one rule). Rules never rescan; `Notes.loaded_rules` carries them.
- **View**: `Notes.loaders(graph)` merges both; the view engine draws a link of kind `loaded-by`
  (B to A, dashed, own legend entry) that folds like any other line. Class JSON has `loaders`
  (`from`, `name`, `how`, `source` note or rule, `by`, `ai`).
- **Checks**: a class with a loader is not `unused`; notes are not part of a scan, so
  `apply_note_warnings` re-decides `unused` on load.
- **UI / CLI**: details panel "Loaded by" (links with author chip, Accept for AI drafts, Remove,
  picker over `/api/find`); `coderstanding set <app> A loaded_by=B,C loaded_how=...`; `node` text
  prints `loaded by: B (how)`.
- **Stack tab**: the links between top-level parts also show in "Inside the repo" (section 8).

Per-class **singleton** flag: guessed (autoload, static `Instance`), editable in notes. The
viewer marks singletons with a badge.

## 10. Files

### graph.json (generated)

```json
{
  "version": 2,
  "repo": "mygame",
  "scannedAt": "2026-10-29T12:00:00Z",
  "nodes": [
    {"id": "GameEngine", "name": "GameEngine", "kind": "class", "lang": "gdscript",
     "file": "src/game_engine.gd", "line": 1, "flags": ["autoload", "singleton"],
     "base": "Node", "level": 1, "lines": 240, "doc": "Runs the game loop.",
     "warnings": [{"kind": "god", "degree": 31, "threshold": 24}]}
  ],
  "edges": [
    {"from": "GameEngine", "to": "Viewport", "kind": "composition", "detail": ["field", "call"],
     "at": [{"file": "src/game_engine.gd", "line": 12}], "unsure": false, "auto": ""}
  ]
}
```

### notes.jsonl (yours)

One item per line, sorted by key, so two branches that touch different items merge without
conflicts. Each line is a small JSON object; `by` records who set it (a name: the human's git
user.name via `notes.human_author()` (7d; older lines say `you`), `claude`) and `ai: true` marks an AI draft:

```
{"key":"edge:GameEngine→VFX","hint":"drives rendering, which triggers effects","description":"Each frame GameEngine asks the Viewport to render...","by":"you"}
{"key":"edge:Renderer→IEffectSink","hint":"pushes effect requests","by":"claude","ai":true}
{"key":"node:IEffectSink","bindings":["VFX"],"by":"you"}
{"key":"node:ParticlePool","level":3,"domain":"Rendering","by":"claude","ai":true}
{"key":"node:Player#take_hit","hint":"loses health, then flashes","by":"you"}
{"key":"node:VFX","singleton":true,"description":"Owns every visual effect...","by":"claude","ai":true}
{"key":"node:Net","status":"fragile","tags":["net"],"rules":"never block the main thread","by":"you"}
```

A key can have one line per author (an AI draft level plus your hint); fields merge on
read and a human value wins per field (`you` first among humans). A human write clears that
field from every other author's line, so the newest human edit is the value.

**Stale marks.** A text value (hint, description, review, rules) is only as good as the code it
was written for. When written, the line also stores `"fp":{"hint":"<hash>"}`: a short hash of
that code *now*. `fingerprints.py` computes them at scan time (each source file read once) and
puts them in graph.json (`fingerprints`: note key -> hash), so a stale check needs
no source read. Per key: a class = its own source lines (modules/scripts: the file's lines outside its classes); a
function `node:A#f` = lines from its first line to the next member; a connection `edge:A→B` =
the lines where it is made (its `at` and call sites), which is cheaper than hashing both
endpoints and does not flag a note when unrelated code of the classes changes. All
whitespace is removed before hashing, so reformatting and moved code do not count. If the
stored hash differs from the current one the value is `stale`; a value without `fp` (written
before this, or no readable code) is unknown, never stale. Re-saving or accepting a value
re-stamps it; `set <app> --still-true <targets>` and the viewer's "Still true" button
re-stamp without editing. Known cost: a function's range ends at the next member, so adding
a function right after it counts as a change to it. Views carry `stale` (a list of field
names) on nodes, connections and function rows; `node`/`zoom`/`view` print `(stale)` after the
value, and `warnings` lists them as `stale`.

`layout.json` uses the same style, one line per class: `{"key":"VFX","x":760,"y":130,"pinned":true}`.

**Nicknames (built 2026-11-11).** Decompiled, minified and old code has useless names
(`F_243e0`, `a.b`). The `nickname` field (`node:` keys only: classes and functions; one word,
no spaces or target separators) gives one a readable name; it is a plain note, so a human value
is never overwritten by an AI write, a renamed target's note is lost like any other, and it is
not fingerprinted (the name stays right when the code changes). One text form, `views.display_name`:
`update_world (F_243e0)`; every text command (graph/zoom/node via `textout.labels`, find/outline/
impact/brief/tests/warnings/hotspots/find via `views.NickNamer`, which also knows the sole-function title; the hub list and the domain `key:` lists too) prints names through it, always `title (id)`, never the title alone. The viewer shows the nickname as
the box's (or function row's) main name and the real name small on the box's second line (a
row: `update_world() · F_243e0`); views carry `nickname` on node and function rows. The target
resolver takes a nickname after the real names (`find_id` for classes, `Class#nickname`, a bare
function nickname; several list the targets; misses suggest close nicknames), and `find`
scores it like a name. Name tables are imported by the project's own script that writes a
`set --file` batch; Coderstanding reads no project-specific name formats.

A module file with exactly one function and no classes is titled by that function (node rows carry
`title` = nickname, else `views.sole_function`; text and viewer both read it; the file name goes on
the box's second line, `find` matches the function name on the module too). Ids and notes keys do not change.

Ids are stable across scans (C# full name, GDScript `class_name` or path). When a rescan no
longer has an id that notes mention (rename, delete), the viewer lists those notes under
"Lost notes" so you can reattach or drop them; they are never silently deleted.

## 11. Slim text output

Made for Claude to read cheaply, and short enough for you to read too. One line per
connection, no decoration. Rules:

- Header: `app level view shown/total`.
- `A > B` direct, `A ~> B` derived (with `(via n)` hop count), `*` after a name = singleton,
  `[I]` = interface.
- Your hint after `:`; if none, the edge kinds in brackets. Calls in `{}` (first few;
  `--calls` for all). `[addon]`/`[nuget]` marks outside nodes.
- Zoom output ends with an `out:` line listing faded outside edges.
- Node info (12a): `node` prints `[kind] file:line L2 120 lines, 8 members [wip] #net: hint`
  (`(file)` after the lines when they are the file's), then `warn: god 34, cycle 5`,
  `tests: <files>`, `rules: <first line>` with further lines indented. `zoom` prints
  `rules A:` / `rules B:` for the two ends once, under the header.
- `warnings <app>`: header with counts per kind, then `unused: A, B`, `god (>= 24): Net 80`,
  one `cycle N: A B C` line per cycle, `unsure: A 2`, `unresolved: A 5`.
- `tests <app> <name> [--deep]`: header, then one test file per line, `(via User)` for the
  deep ones.
- `node <app> <name> --functions` (12c): one `A#f > B: m ×2, n` line per function and target,
  `  in: B#g, C` callers under it (`A#f in: ...` when it calls nothing), `A (fields) > B: [kinds]`
  for lines with no function, `no calls: a, b +N`.
- Reading commands (save opening files; targets use the same parser, `Name` or `Name#function`):
  - `outline <app> <target>`: `[kind] file:first-last N lines`, then `functions:` one
    `  name -> ReturnType  file:first-last  — hint` per function, `fields:`, and `inside:` for
    nested types. Function end lines are stored by the readers (`Member.end`, scanner version 7).
  - `find <app> <words...> [--all] [--tests]`: classes and functions whose name, path, notes
    (hint, description, rules, review) or code doc contain any word, most words first, then best (name beats
    function name beats hint beats other notes); `Name  kind  file:first-last  — hint`, 20 by default.
  - `impact <app> <target> [--depth N]` (default 3): `1: A, B#f` per distance (function targets
    follow calling functions; a caller with no known function counts as its class), then
    `tests:` to rerun for the target and every dependent found (`testcode.retest_files`).
  - `brief <app> <target...>`: paste into an agent brief. Per target: `Name  file:first-last
    [kind] Llevel [status] #tags: hint`, `rules:`, `warn:`, `fns:` with ranges, up to 5 direct
    links, `ripple:` counts, `tests:` covering it (functions show their own call lines instead).
- `view <app> [--level N] [--concrete] [--zoom A [B]] [--zoom-level N] [--expand X ...]
  [--select X|A>B|X#f] [--tests] [--hide-type EXT] [--no-external] [--no-comm]`: what the viewer shows. First
  line is the command itself (`$ coderstanding view mygame --level 2 --zoom main.gd net --expand
  net --select net`), then the graph/zoom/node text, function lines per expanded class, and a
  `selected X:` block (node info, the line with all calls, or a function's notes and calls).
  `textout.view_text` builds it for both this command and `/api/text`; the viewer's
  **Copy for AI** button copies it (**Copy command only** copies the first line).

```
$ coderstanding graph mygame 1 --concrete
mygame L1 concrete 4/10
GameEngine* ~> VFX (via 3): drives rendering, which triggers effects
GameEngine* ~> Player (via 1): spawns the player when a level loads
Player > VFX: as IEffectSink: requests hit sparks {push_effect}
Player > AudioBus*: plays footsteps {play_sfx}
VFX > AudioBus*: [signal] {effect_played → _on_effect}
GameEngine* ~> phantom_camera [addon] (via 1): steers the camera {follow_target, set_priority}

$ coderstanding zoom mygame GameEngine VFX --concrete
mygame zoom GameEngine>VFX L2 concrete
GameEngine* > Viewport: owns the main viewport {resize, render_frame}
Viewport ~> VFX (via 1): as IEffectSink: [composition, association]
out: GameEngine~>Player, Player>VFX, VFX>AudioBus*

$ coderstanding specs mygame 1
rendering L1 Rendering [doing] {Viewport Renderer VFX IEffectSink ParticlePool} +3
player L1 Player [doing] {Player} +1

$ coderstanding specs mygame turret
turret L3 Player has a turret [idea] {Player} in player
```

A Claude skill (`coderstanding` skill in the repo, installable to `~/.claude/skills/`) tells
Claude to run `graph` before exploring an unfamiliar registered repo, then `zoom`/`node`
instead of reading files.

### Copy for AI (planned, 2026-10-29)

A "Copy for AI" button copies what's on screen as slim text: first line is the equivalent command
(`$ coderstanding view mygame --level 2 --zoom main.gd net --expand net --select net`), then the
graph/zoom lines (with fan-out lines for expanded classes), then a short block for the
selected item. "Copy command only" copies just that first line, which Claude can re-run.
`coderstanding view ...` prints the same text; one shared function serves both.

## 12. Viewer (first version)

- **Depth ruler** (replaces the old Detail slider and the crumbs row): row 1 is the zoom crumbs
  (levels by name, `2 · Systems › A→B`), the help hint, "86 of 394 classes" and a "Levels…" button;
  row 2 is one column per level 0..last, a bar as tall as the classes at that level (the view's
  `scale.counts`, following the Show toggles) and the label `N Name · count`. The level shown is
  lit with ◂, shallower levels mid grey, deeper ones light, and levels a zoom skipped (section 6)
  are hatched. Clicking a column sets the level (and leaves a zoom); ←/→ step it outside text
  fields; level 0 is disabled without domains. `?level=` still works.
- View toggle: All types / Concrete.
- Edge style rules, one meaning each:
  - **Outline (hollow line)** = the connection runs through hidden classes. Outside-the-zoom
    classes are plain grey outlines. Hidden-ness is never shown with dashes.
  - **Line pattern and arrowhead = relationship kind**, following UML where it has a
    convention: `composition` solid with a filled diamond at the owner, `association` solid
    with an open arrow, `dependency` dashed, `generalization` solid with a hollow triangle,
    `realization` long-dashed with a hollow triangle, `signal` dotted.
  - Colour: direct, derived, outside (grey), selected spec (highlight).
- Directed edges with arrows; label text
  on the edge when it has a note.
- **Details panel** for whatever you hover over or click. Edge: hint, kinds, every call with
  count and code location, the via path with calls per hop, long description. Node: file,
  kind, flags, level (editable), singleton toggle, bindings (interfaces), lines in and out,
  specs, engine types used, long description. Hint and description are editable here.
- Domain frames, domain focus and domain cards (section 6b) and an outside-code switch.
- **Layout: View and Edit modes.**
  - Every class has one spot, the same at every level, so the graph doesn't jump when the
    slider moves. Domain frames (6b) arrange the boxes for as long as they show, never saved.
  - **View mode** (default): you can drag classes to look around, but nothing is saved; they
    snap back when the level, view, zoom or page changes (opening or closing a class keeps them).
  - **Edit layout mode**: drags are saved. The mode is unmistakable: yellow construction stripes
    across the graph background and a yellow "Editing layout" bar. Undo/redo while editing.
  - **Pin**: a pinned class can't be dragged in View mode and Auto layout never moves it. In
    Edit mode you can still drag it (the pin moves with it).
  - **Auto layout** button places every unpinned class (`viewer/layout.js`): one band per
    level, level 1 at the top, each band layered left to right (callers left, callees right,
    fewer crossings); outside code in a grid at the right of the top band, scenes in their
    script's band. Spots come from the fullest view, so low levels stay compact. In View
    mode it's a preview only and snaps back like any View move; in Edit mode it applies and
    is saved (and can be undone).
  - New classes from a rescan get an automatic spot next to their owner; nothing else moves.
  - Saved spots and pins live in `.coderstanding/layout.json`, one line per class, sorted by
    id, so parallel branches merge cleanly.
- Double-click a line or class to zoom (section 6; the details panel also has a Zoom button); breadcrumb to step back.
- Tabs: Graph | Stack & deps (section 8) | Tours (7c, viewer built 2026-10-30).

### Tours tab (built 2026-10-30)

Built against the approved mock-up (`docs/mockups/tours.html`) and the tours JSON API (7c).
- **Graph**: the graph tab's own canvas (Cytoscape + fan-out layers) moves into the Tours tab
  while it is open; each step asks `/api/view` with the step's `level`, its focus as repeated
  `focus=` parameters (one per view id, like `expand`; never comma-joined) and its `expand`, draws the server's `focus` ids (classes, `from→to` lines) in the highlight
  colour, framed (never below the readable zoom), and selects the first focused function.
  Leaving puts the canvas, level, zoom path and open classes back.
- **Player logic** in `viewer/tours.js` (pure, `node --test`); the tab in `viewer/tour_view.js`.
  Every write (accept, still true, PUT, audio) goes through `CoderApps.request`, so the hosted
  copy writes through the helper and hides + New, Edit tour, Accept, Still true and Record
  unless the helper answers. Save as Markdown is a plain download link to `GET /api/tours/<id>.md`.
  "Step as AI text" shows `GET /api/tours/<id>.txt?step=N` (without `step`: the whole tour),
  exactly the `coderstanding tour <app> <id> --step N` text (one `textout.format_tour` for both),
  with Copy for AI. Writes send `{"keys": [key]}` and show the tour each write answers with.
  The list searches with `GET /api/tours?q=`. The editor's marked lines are today's line
  numbers; its `lines` are offsets inside the anchor, from `code.first` (the anchor's first line
  today, in each step's `code`). A lost anchor has no `first`: its lines field stays empty and
  Save asks for it.
- **Speech findings** (2026-10-30, Fedora, speech-dispatcher + espeak-ng): Chromium lists no
  voices unless started with `--enable-speech-dispatcher`; with it, ~15000 voices arrive about
  100 ms late (`voiceschanged`), the first (Afrikaans) is flagged `default`, `speak()` without
  a user gesture fails with `not-allowed`, and no `boundary` events fire. Firefox lists the
  speech-dispatcher voices, speaks without a gesture (also in a sandboxed cross-origin iframe)
  and fires no `boundary` events either. So: the voice picker lists the page language's voices
  and picks one for that language (never the bare default); the slider always runs on the
  clock (boundary events only correct it) and waits at 98% for the voice's `end`; a voice that
  sends no `start` within 2.5 s, or errors, leaves the step on the clock with a note; voices
  that load late start speaking at the current word.
- **Built-in voices** (Piper, 7c Audio): at start the tab asks `GET /api/voices` (an older server
  or a failure = browser voices only), adds them to the picker first and gives the player a
  `VoiceRouter` (built-in clips through `CoderApps.requestBlob` + blob URLs, else the browser's
  `speechSynthesis`). The picker's tooltip names the voices folder and the licence note.
- Collapsible spec sidebar (section 7): nested boxes, own detail slider, spec zoom, search, status
  chips, highlight attached classes, edit and add specs.
- Search box that also forces a matching hidden node visible.
- Panels: Needs binding, Lost notes.
- **Type toggles** in the toolbar: Outside code, Communications, Tests (scenes and any other file type: the types strip, 12d) (more types can join later).
  **Self calls** (on by default, built 2026-10-31): off = the lines between functions of the same
  open class (the dashed "call inside the class" arcs, `internal` fan-out links) are not drawn and
  take no label space; nothing moves. Viewer only (the view is unchanged), remembered per app like
  the hidden types; the legend entry toggles it too; URL `?selfcalls=0|1`.
  A type switched off folds into its owners like a hidden level, so no connection is lost.
  **Domains** (live when the app has domains) is not a filter: it sorts the shown boxes into
  domain frames, with the "Between frames: Bundled / Every line" switch beside it (6b).
- Edits save to `notes.jsonl` through the server right away.

Later: filter by edge kind, drafting hints and descriptions with Claude
from the code locations.

### Auto layout methods (requested 2026-10-29)

"Auto layout" is a dropdown: **Layered** (default, decided 2026-10-29: bands per level, the
app's start in the first column, tools in a column at the far left), **Organic** (force-directed,
spread out, seeded so it's repeatable), **Hub** (radial around the selected class) and **Grid**
(big graphs; automatic fallback above ~1500 nodes). In every method outside code sits right
beside its first (lowest-level) user. A choice remembered per browser wins over the default.
Pinned and saved spots stay fixed in every method; View previews, Edit saves. Hub centres on the selected class (a
selected function counts as its class, a selected line as its "from" class), else the app's
start; the centre class stays where it is drawn, and the button's tooltip names it ("Hub around
net.gd"). After Auto layout the view re-fits (readable zoom).

First-run spots (2026-10-29 QA): Layered places every class at once (one band per level, so
level 1 is laid out on its own); Organic builds up level by level (level 1 alone, then each level
around the earlier ones), so the hubs at level 1 are not a knot inherited from the full view.
Repulsion and the minimum gap scale with box size. The first fit never zooms below a readable
0.82 (box names ~11px): if the whole graph doesn't fit, it fits the classes without outside code,
else the start and hubs, else centres on the app's start; the user pans for the rest. Class-line
bends never take a detour longer than 1.4x the straight line (+60): such lines stay straight.

Readability pass (2026-11-11, measured with `tests/e2e/layout_bench.mjs` on three real apps;
`CoderLayout.measure` gives the numbers): crossing sweeps keep the best order seen; rows inside
a band line up with their neighbours (median, order kept, one shared row grid); a tall column
folds by where the classes it uses sit in earlier bands, and each band below the first slides
sideways by the median gap to those classes, so lines between bands are shorter and cross less;
bends may run straight out of the end boxes down the gap between columns, or down one gap,
across and down the next (still within the 1.4x limit), and lines that share a gap are spread
a few pixels apart (never past the limit). Tried and dropped: gap keepers for lines that skip
columns (bands grew 3x taller), swap passes (no gain), pulling classes used from above to the
top of their column (no gain).

### Start node (requested 2026-10-29)

One synthetic `start` node (not a class) drawn as a plain arrow at the left edge, visible at
every level, with numbered lines into the real entry points in start order: Godot autoloads
in `project.godot` order, then the main scene (which runs its root script); C#/C++
`Main()`/`main()`; Python/Node app entries. Tool scripts (`script-main`) get no start line.
Built by the view engine (it is view data, not scan data); text output prints
`▶ start > background.gd ①, net.gd ②, ..., main.tscn ⑤`.

## 12a. Extra node info (decided 2026-10-29)

- **Tests**: test code is marked (flag `test`: `tests/`/`test/` folders, `test_*.py`,
  `*_test.*`, `*.test.ts`/`*.spec.ts`, GUT `test_*.gd`, C# test projects) and **hidden by
  default** (a "Tests" type toggle shows them, like Outside code; hidden tests are
  removed, not folded, so they never distort the graph). Every class lists **"Tested by"**: the
  test files with lines to it. `coderstanding tests <app> <name>` prints which test files to
  run after changing it (direct, `--deep` adds tests of its direct users).
- **Status + tags**: a status (`stable`, `wip`, `fragile`, `deprecated`) and free tags, set in
  notes, shown as chips, filterable on the graph.
- **Rules / gotchas**: a notes field for "never do X here" knowledge. Printed by `node`,
  `zoom` (for both ends) and shown in the details panel; meant to be pasted into agent briefs.
- **Warnings** (computed at scan): unused (nothing points to it, not an entry/test), god class
  (connections far above the repo's norm), part of a dependency cycle, unsure or unresolved
  references. Shown as a warning chip and listed in `node` output and a `warnings` command.
- **Size**: line count and member count on every node, shown subtly.
- **Source links** (built 2026-11-01): the details panel of a class (file row) and of a function
  (File row) has **Open in editor** (`vscode://file/<abs path>:<line>`) and, when the repo has a
  usable http(s) or ssh git remote, **View on Forgejo** (web URL + `/src/commit/<sha>/<path>#L<line>`;
  GitHub hosts use `/blob/`; no link without a remote). `/api/meta` `source` = `{root, web}`, read
  from git's files without subprocess (`worktrees.file_link_base`), so it works on the hosted page
  through the helper. Links only; nothing is run.
- **Built (2026-10-29)**:
  - Test rule in one place (`testcode.py`): folders `test`, `tests`, `__tests__`, `*.Tests`,
    `*.Test`; files `test_*.*`, `*_test.*`, `*.test.*`, `*.spec.*`, `*Tests.cs`; C# projects
    whose csproj references xunit/NUnit/MSTest/Microsoft.NET.Test.Sdk. Tests are never
    level-1 roots in the level guess, are left out of `curate`, and lose short-name ties.
    "Tested by" = test files with a line to the node or to a node it is nested in (a test
    of a module covers its classes).
  - Size: classes with a tree-sitter span (C#, Python, JS/TS classes, GDScript inner classes)
    use their own lines; files (modules, scripts, scenes) use the file's lines outside the file's types, counted once (`span` false,
    printed `(file)`). Members = the node's member list.
  - Warnings (`checks.py`, at scan, stored in graph.json v2): unused = no incoming line from
    non-test code, skipping entry/autoload/test/outside nodes and web pages (a person opens them);
    a line to a nested node also uses the nodes it sits in (a module's class, a package's module),
    but a class pointing at its own module is no use; a class decorated by an own function
    (`@register`, a plugin registry) is used by it; a node holding an entry (a Python package
    with `__main__`) is used; god = distinct neighbours
    >= max(20, 6 x repo median); cycle = strongly connected set > 1 over non-inheritance
    lines; degree and cycles ignore tests, outside code and type/nested-type pairs; unsure =
    outgoing unsure lines; unresolved = outside refs that are no package, engine API,
    standard library or "outside" name (host-program modules like `bpy`, asset files like `.glb`,
    optional imports in a `try:` whose `except` catches ImportError, repo files that have no node
    such as stylesheets and vendored scripts (`Edge.repo_file`): counted apart in the stack's
    `outside` bucket, never warned). Static reading misses dynamic loads, so `unused` is a hint.
  - Note fields have one set of rules each (who it is for, what goes in, what does not, a good and
    a bad example), built in as `docs/field_rules.json`; a project may override any part, and add
    house rules for AI notes, in `<data>/fields.md` (beside tours; shared through git; a section per
    field, `key: value` lines, edited by `coderstanding fields`, the details panel's "Edit field
    rules" or by hand). `field_rules.effective` is the one resolver: the viewer's "?" tips and form
    (`GET/PUT /api/fields`), `guide --app`, `curate` and the AI_GUIDE section all read it. `hint` and
    `description` are for a non-technical newcomer: what it is FOR, never how the code works. `set`
    (AI writes only) prints a reminder, never refuses, for a hint over `max` characters or
    code-like hint/description text (identifiers with `()`, `snake_case`, `camelCase`, `::`, generics,
    type names, code fences). The AI_GUIDE field section is checked against the built-in rules by a test. Meaning in short: `hint` = one line, what it is or does; `description` =
    what the class is and what its functions do (a connection: what it represents and why it
    exists), never problems; `review` = code-review findings (smells, risks, suggested splits,
    with concrete targets; classes, connections and functions; `node` prints one short
    `review:` line, `zoom` one under the connection; the details panel has a separate Review
    section, hidden while empty except in Edit mode); `rules` = "never do X here".
  - Status/tags/rules are notes fields (`by: you|claude`), edited in the details panel; the
    toolbar Highlight menu dims classes without the chosen status or tag.
- **Stale notes (built 2026-10-30)**: see "Stale marks" under notes.jsonl (section 10). The
  details panel shows a small "code changed since written" badge and a "Still true" button on
  the field.
- **Later (low priority)**: "Open in editor" (VS Code link to file:line; Tours (7c) need it, so it
  lands with them and the details panel shares it) and a Forgejo file
  link. Git history per file was offered and not picked for now.

### Architecture rules (built 2026-10-30)

User-declared dependency constraints, checked on every scan and shown as warnings. Extends
`checks.py` (no new checker) and the existing per-folder `rules`.

- **Rule shape** (`settings.json` key `layers`, beside `rules`): `{from, to, mode, kind?, why?}`.
  `from` / `to` are a folder glob (the `checks.glob_regex` matcher, matched on `node.file`),
  `domain:<name>` (6b) or `tag:<tag>` (12a). `mode`: `forbid` ("src/ui must not depend on
  src/net") or `only` ("only `src/net/**` may use `tag:network`": every user of `to` outside
  `from` is an offence). Optional `kind` limits it to one edge kind (`call`, `inheritance`,
  `signal`, `dependency`, ...); `why` is a free line shown with the warning.
- **Check**: one pass over the edges in `check_graph`. Tests and outside code on the `from` side
  are skipped unless a rule names them; derived (collapsed) edges are never used, only real
  ones. An edge hitting a rule gives its `from` node a `layer` warning that carries the
  offending edge (target id, kind, line), so the count is the number of bad edges.
- **Warning kind `layer`**: added to `WARNING_HELP`, so it is ignorable like the others (note
  field `ignore_warnings`, or an existing rule with `ignore: ["layer"]`; reason text as today).
  `warning_text` names the edge: "layer: `NetClient` (src/net) via `call` at ui/hud.gd:42".
- **CLI**: `warnings` lists `layer` with the edge; `rules` lists both kinds, numbered
  together, and `rules add-layer FROM TO --forbid|--only [--kind K] [--why TEXT]` /
  `rules remove N` manage them (same `apps.py` path as `add_rule`, validated by a sibling of
  `parse_rule`; unknown domain/tag/glob matching nothing is an error).
- **Viewer**: the warning chip on the `from` class, the offending line drawn in the warning
  colour with a mark, and the connection's details panel says which rule it breaks and its
  `why`.
- **Built notes**: the pass is `checks.layer_warnings`; `check_graph(graph, layers, notes)` runs it,
  but settings and notes are not part of a scan, so loaders (CLI `open_app`, server `notes`) call
  `apply_note_warnings` again (`App.checked`), which makes rule changes live without a rescan. `unused` is re-decided there too (9b). Edge kinds
  are the model's plus `call` (line with calls) and `inheritance`. Tests count on the `from` side
  only when the `from` glob contains "test". Each line shows `edge.layer` in the view JSON; the
  viewer draws it in the warning colour with a warning sign in its label and lists the rule and
  `why` under "Breaks a rule" in the connection panel (the class panel shows `why` beside the
  warning). Expanded-class function wires are not coloured yet.
- **From docs**: rules written in a project's `docs/AGENTS.md` ("UI never touches the
  network layer") can be turned into `layers` entries by the AI (skill: read the doc, call
  `rules add-layer`, show the user the list). Nothing parses prose in the tool itself.

### Godot loose ends (built 2026-10-30)

New warning kinds in `checks.py` for Godot apps, from reader data that exists or is cheap:

| Kind | Meaning | Reader data |
|---|---|---|
| `signal-unconnected` | signal declared (and emitted) but nothing connects it | declared signals: have (member kind `signal`). Connections: have (`signal` edges from `x.sig.connect(...)` and scene `[connection]`). Emits: **missing**, needs `sig.emit()` / `emit_signal("sig")` per member |
| `signal-unemitted` | signal connected but never emitted | same three; ignore signals of engine types (`pressed`, `body_entered`) since only the project's own signals are declared |
| `bad-handler` | scene connection or `connect()` names a method that doesn't exist | connection `method` and the target script's method members: have for scenes (`handler_name` / `[connection] method`); for `connect(` with a `Callable`/bare name, have the name; method lookup must follow `extends` |
| `autoload-unused` | autoload nothing uses | autoload flag and incoming edges: have. **Missing**: autoload calls and signal hookups are read as plain `dependency` (TODO line), so "uses" is unreliable until they get call/signal edges |

- **Reader work** (GDScript module only, no core change): record emits as member-level refs
  (new detail `emit`, same shape as the 12c `from_member` refs, so no new edge kind in the
  normal view); read autoload-name calls (`Events.hit.emit()`, `Game.start()`) as `call` /
  `signal` instead of `dependency`; keep string-form `emit_signal("x")` and `connect("x", ...)`
  (Godot 3 style) when the name is a literal.
- **Static limits**: dynamic names, `Callable(self, name)` with a variable, signals used only by
  an addon or from C#, and `get_node(...).connect` with unknown type are not seen, so these
  are hints like `unused`: ignorable by note or folder rule, and a signal with any unresolved
  hookup in its script counts as connected.
- Warnings go on the declaring class (signal kinds, autoload) or the connecting class
  (`bad-handler`) with the signal/method name in the text. They are Godot-only: other
  language modules never produce them.
- **Built (2026-10-30)**:
  - Readers: an emit is a `dependency` / `association` ref with detail `emit` and the signal
    name as the call (`hit.emit()`, `self.hit.emit()`, `emit_signal("hit")`, `done.emit` passed
    as a Callable, `Events.hit.emit()`, C# `EmitSignal(SignalName.Hit | nameof(Hit) | "Hit")`);
    a non-literal name is `*`. Signal hookups on something untypable (`a.b.sig.connect(h)`,
    `get_node(..).sig.emit()`) go to the engine type `Object`, so the name still counts; the
    check treats names seen on non-class targets as "anywhere". String `connect("sig", ...)`
    (Godot 3 or 4) and C# `Connect` / `Sig += h` read too. Handlers: `Other.m` stays dotted,
    `lambda` and `<callable>` (a variable) are opaque. `func _init()` bodies were skipped before;
    they are read now.
  - Checks (`checks.py`, `SignalUse`): per class, emitted / connected names (a base class and
    its subclasses share them; a plain `await other.sig` access counts as connecting).
    `signal-unconnected` = emitted, not connected; `signal-unemitted` = connected, not emitted
    (declared-only signals get nothing); `bad-handler` = a GDScript `connect` / scene
    `[connection]` handler named `_on..` / `on_..` / `_handle..` that no member of the script or
    its base scripts has (engine functions are unknown, so other names are not checked);
    `autoload-unused` = autoload nothing outside tests points at. Warning dict: `names` + `count`.

## 12c. Expand a class into its functions (mock-up approved 2026-10-29, built 2026-10-29)

- **Scanner**: every reference records the function it sits in (`from_member`: method,
  function, or `<init>`/`<field>` for field initializers and top-level code), next to the
  member it calls on the other side (already kept as `calls`). One field on the shared `Ref`
  and `Call` types; each reader fills it from its enclosing function. Old caches are dropped by
  bumping the scanner version.
- Approved mock-up: https://claude.ai/artifact/L8yqGshbKkRxPrmZvF4XBx (look and behaviour to match).
- **Viewer**: an expand button on a class (and on modules/scripts) turns it into a box holding
  its functions (Cytoscape compound node; fields and signals in a smaller list). Lines that
  touched the class **fan out**: each starts at the function that makes the call, and ends at
  the called function when the other class is expanded too, else at the class. Lines with no
  function (field types, inheritance) stay on the class box. Collapse puts it back. Expanded
  state is per view, not saved; an Edit-mode option can pin a class as always expanded.
- **Levels and folding are unchanged**: expansion is applied after `compute_view`, on visible
  classes only; derived lines fan out at their visible ends using the per-hop calls.
- **Details panel** for a function: its calls out and in (with counts and code locations) and
  the same Hint/Description/Rules notes, keyed `node:<class>#<function>`.
- **Text**: `coderstanding node <app> <name> --functions` prints one line per function with its
  outgoing calls (`net.gd#join_room > media: upload, clean_file_name`) and incoming callers.
  That answers "who calls X?" for Claude without opening files.
- **Built (2026-10-29)**:
  - Engine: `compute_view(..., expand=[ids])` (`*` = every shown class; `fanout.py`) returns
    `expanded` (`{id: {functions: [{name, line, hint, ..}], fields: [{name, kind, type}]}}`:
    method/function members, then callers only seen in calls such as `<init>`; fields,
    properties, consts, events and signals) and `fanout` links `{key, edge, from, from_fn, to,
    to_fn, kinds, direct, internal, faded, as, members: [{name, count}], count, at}`; edges
    touching an open class get `fanned: true` (the viewer draws the links instead).
  - Rules: a call starts at `from#from_member` when the source is open (`<field>`/None stay on
    the class); it ends at `to#member` when the target is open and has that function (a signal
    call `sig → handler` ends at the handler), else at the class with the names on the line.
    Field types, bases and call-less lines are a class-to-class link. Composition calls are
    drawn as association (the diamond stays on the field's line). Derived lines: from each
    calling function of the first hop; to a function only when the last hop calls one name;
    from the class when the source end has no function. Internal links: self-edges of an open
    class (the resolver drops self-references today, so real scans have none yet).
  - Viewer (`viewer/fanout.js`): ▸/▾ on every class box (not outside code), Expand all (capped
    at 30) / Collapse all, open boxes grow right and down from their top-left corner (nothing
    else moves; an open box is drawn over boxes it covers), rows listed in member order (classes with
    more than 40 functions show only the ones with lines, `+N functions without lines here`;
    fields capped at 12), lines in an SVG layer under the boxes with the same UML styles, labels
    over them (click selects the class line, double-click zooms). Hover or click a function:
    its lines light up, others dim, details show Calls / Called by with counts and locations,
    plus Hint/Description/Rules notes. Expanded state is per page (`?expand=` for links).
  - Double-click a line or class zooms (single click selects); only ▸/▾ toggles expanding.
- **Polish (2026-10-29)**: box faces drawn like the mock-up (header 46, rows 24, fields 18,
  tinted header, bold mono name, "N functions · M fields", drawn accent triangle toggle with
  aria-expanded); open boxes list every function (over 20: the list scrolls inside the box with a
  filter box, off-screen rows' lines attach to the list edge with "↑/↓ N more lines").
  **Folded groups (2026-10-31)**: under the functions, private functions and properties each fold into
  one row ("▸ 3 private", "▸ 12 properties"; click or Enter opens its list, scrolling as before; open
  groups are kept per box for the session). Private = a `_name` (GDScript / Python convention;
  the scanner marks nothing private), except Godot engine callbacks (`_ready`, `_process`, ... :
  `GODOT_CALLBACKS` in `fanout.js`, the one list) and Python `__dunder__` methods, which are entry
  points and stay in the list. Lines to a folded private function attach to its group row. The
  filter box narrows the private group too ("▸ 30 private · 3 matching"). Properties = the fields other code can use
  (`Member.public`, set by `model.is_public`: C#/Java need `public` (interface and record members
  are public); Kotlin is public unless private/protected/internal; GDScript and Python hide `_name`;
  JS/TS hide `#name`, `_name`, private/protected; C++ readers track no access sections, so nothing is
  hidden). Functions and messages (RPC rows) are never filtered by it; `coderstanding outline` marks
  hidden fields "[not public]". Field lines stay on the
  class header as before (no line attaches to a field). Fan-out lines: one per function pair, as the mock
  (cubic, dx = max(50, half the gap)); 4+ lines between one class pair share a trunk that splits
  near its ends. Calm views label every line like the mock; busy ones (over 16 lines or 10
  labels) show only ×N counts until a function or line is hovered or selected. Labels are placed
  greedily along their line, off boxes and other labels (`layout.js`), also for class lines;
  class lines that would cross other boxes get bend points. Start badges name the mechanism;
  warnings are a corner mark and can be ignored per kind (notes field `ignore_warnings`) or by app rules (`settings.json` `rules`: folder glob, optional `lang`/`kind`, kinds or `all`; `coderstanding rules`), the ignored list showing the reason ("note" / "rule tools/** unresolved"); rule-ignored cycle members leave the cycle line, which goes below 2 members; a
  `hub` class shows "Hub · N connections".
- **Auto layout methods (2026-10-29)**: a split button picks Organic (default), Layered, Hub or
  Grid, remembered per browser. Organic is a deterministic force layout in `layout.js` (started
  from the layered spots; springs scaled by label width; outside code on short stiff springs;
  `script-main` tools pulled to a left column; fixed spots stay; overlaps pushed apart). Hub =
  rings around the selected class or the app's start. Organic and Hub fall back to Grid above
  1500 classes. Own code instead of Cytoscape `cose` (cannot pin fixed spots) or `fcose` (three
  vendored libraries) so it stays pure and tested.

## 12d. Code-type chips and the types strip (mock-up approved 2026-10-30, built 2026-10-30)

- **Box chip**: every class box shows its file type (`.gd`, `.cs`, `.tscn`, ...) as a small
  coloured chip in front of its sub-line, plus a coloured top edge so the type reads when zoomed
  far out. `viewer/typechips.js` holds the one type -> colour map (light and dark palettes that
  differ in lightness too; ink picked per colour for contrast >= 4.5; unknown types grey).
  The old Scenes checkbox and the engine's `scene` option are gone: hiding scenes = hiding `.tscn`
  (`?scene=0` and `--no-scenes` still work, mapped onto `hide_types`).
  Not built: a second chip for a script's scene (the data does not give it cheaply).
- **Names never cut off**: a box grows to fit its name and sub-line up to a cap width, then
  wraps at camelCase, `_` and `.` boundaries (sub-line at ` · `); a single long word is cut by
  characters. No ellipsis anywhere in a box, open rows included: function and field rows wrap
  with the same helper (`wrapName`); each list's rows stay uniform, as tall as its longest
  wrapped row, so scrolling and line anchors keep their arithmetic, and the box and layout use
  the real heights.
- **Types strip**: a slim row above the graph with the types in the view and their counts, each
  a chip in its colour. Clicking a chip HIDES that type's classes (it stays listed, outlined and
  struck through, so it can be shown again); hovering lights that type's boxes. Chosen in the
  **engine**: `show["hide_types"]` in `views.py` removes the classes like the Tests
  toggle (lines through them go too, never folded), and the CLI has `--hide-type EXT`
  (repeatable), repeated in the command line, with a `hidden types:` line in the text.
  `view["types"]` counts the drawn classes plus the hidden types' allowed classes;
  `view["hidden_types"]` lists the hidden ones. The viewer keeps the choice per app in the browser.
- **Line kinds in the legend**: each legend entry with a `data-kind` (composition, association,
  dependency, signal, generalization, realization, and any kind added later) is a toggle like a
  type chip: click hides that kind's lines (entry stays, dashed and struck through), hover lights
  its lines. **Engine**: `show["hide_kinds"]` (`hide_lines` in `views.py`) drops a merged or derived
  line only when ALL its kinds are hidden; classes never go. Server param `hide_kind` (repeats), CLI
  `--hide-kind KIND` (repeatable, in the command line, with a `hidden kinds:` line in the text),
  `view["hidden_kinds"]`. Saved per app like hidden types (`savedToggles` in `app.js`). The
  non-kind entries (through hidden classes, outside the zoom, call inside the class) are plain.
- **Tag chips** (built 2026-11-11): the `tags` notes of the drawn classes as `#tag N` chips after
  the file-kind chips; a click hides that tag's classes (`show["hide_tags"]`, server `hide_tag`,
  CLI `--hide-tag TAG`, `hidden tags:` line, `view["tags"]` / `view["hidden_tags"]`). `--tag TAG`
  (server `tag`, view option `onlyTags` / `?tag=`, no chip) keeps only classes with one of the
  tags (`view["only_tags"]`). Both remove classes like hidden types (`ViewContext.tag_removed`);
  both are rows of `viewer/view_options.js`.

## 12b. Hosting on your own server

The hosted page on your server (here "the lab") is a thin front door: a container
`coderstanding` on your reverse proxy's network, no host ports, behind your own login proxy
(e.g. oauth2-proxy with your git forge's OIDC and an allow-list of emails) →
`coderstanding:8517`. The maintainer's own setup (host names, proxy, deploy commands) is kept out
of the public copy, in `docs/private/LAB.md`. It serves the viewer only; all data comes from
`coderstanding serve` on the visitor's own PC (v3).

### v3: the hosted page is a shell for the local helper (2026-10-30, current)

**No maps live on the lab.** Decided 2026-10-30 by the user ("all the graphs are local") after a
huge app (28k classes, a 320 MB graph.json) synced to the lab made the 512 MB read-only
hub run out of memory and crash-loop. The v1 read-only mirror and the v2 auto-sync (below, for
the record) were dropped that day: `coderstanding sync` and its script, `sync.py` /
`AutoSync`, `serve --read-only` / `--no-sync` / `--host`, `/api/sync`, the hosted copy's
`tour_code.json` snapshot and the any-scanner graph load are gone. Old data on the lab
was left in place for the user to clear.

- **Hosted page** = the viewer as static files plus `hosted.json` (`{"helper":
  "http://127.0.0.1:8517"}`, from `deploy/hosted.json`), served by Python's built-in
  `http.server` in the same `coderstanding` container (read-only, 64 MB, no Coderstanding
  code), still behind the login gate. The repo's own
  `viewer/hosted.json` says `{"helper": null}`: a local `serve` page talks to its own server.
- **Helper first**: the page reads `hosted.json`; when it names a helper, the page probes
  `<helper>/api/apps` (1.5 s, then once more with 8 s for a cold start through the socket) and then sends **every** API call there: app list, views, node,
  stack, tours, layout, notes, scans and writes. `CoderApps.apiBase(hosted, helper)` is the one
  decider and `CoderApps.url()` / `CoderApps.request()` use it for every request. The page shows
  the PC's own registry, and the toolbar label reads "Running on this PC". Big apps cost only
  the PC's memory.
- **No helper** (phone, PC off, helper stopped): no data and no read-only copy, just an empty
  state: "Open this page on your PC with Coderstanding running", a **Start helper** button
  (`coderstanding://start`; the page then probes every second for up to 15 s and reloads when it
  answers), to allow the browser's link and local network prompts, and how to install it once
  (`coderstanding helper install` / `scripts/install-helper.sh`) for when nothing answers.
- **Deploy** = the lab's deploy script: rsync `viewer/` + `deploy/hosted.json` to `web/`,
  `docker compose up`, one health check of `/hosted.json`. Quick, no data step.
- **Security** (local server, unchanged; offline guarantee in 18): binds 127.0.0.1 only. CORS for exactly one origin,
  read from `~/.config/coderstanding/hosted.json` (`{"origin": "https://code.your-server.example"}`;
  `--allow-origin` / `CODERSTANDING_ALLOW_ORIGIN` override it), now
  on reads too since the page reads everything from the helper; preflights answer
  `Access-Control-Allow-Private-Network: true`. Writes (POST/PUT/DELETE) are refused with 403
  when an Origin header is present and is neither the server's own `http://127.0.0.1|localhost:<port>`
  nor the allowed one, and with 415 unless the body is `application/json` (tour recordings: raw
  audio). Requests whose Host is not 127.0.0.1/localhost are refused (DNS rebinding).
- **On demand, nothing at login** (2026-11-01, user: "nothing Coderstanding should run at login,
  only while a page is open"): every helper the system starts runs `serve --idle-exit 10 --tray`.
  - Idle exit: the page (local and hosted, same `apps.js`) calls `GET /api/alive` every 3 s. The
    helper exits 10 s after the last request from a page (any request without the
    `X-Coderstanding-Monitor` header, which the tray and CLI checks send), also 10 s after start
    when no page comes, never while a scan runs or a request (an upload) is in flight. A
    hand-started `serve` without the flag runs until stopped. Hidden tabs throttle timers, so the
    helper may quit under a background tab: a failed call or the tab becoming visible re-probes
    (which wakes the Linux socket), retries the call once, else shows the Start helper state.
  - Linux: `helper install` writes and enables `coderstanding-helper.socket`
    (`ListenStream=127.0.0.1:8517`, `WantedBy=sockets.target`; the only thing enabled at login,
    not a process) and `coderstanding-helper.service` (no `[Install]`, `Requires=` the socket). `helper
    start` starts the socket; `helper stop` stops socket and service, so nothing listens until
    `helper start`, the link or the next login. Install stops a running (old login-started) service
    so the socket can take the port.
  - `coderstanding://start` link (Linux `.desktop` with `MimeType=x-scheme-handler/coderstanding`
    + `xdg-mime default`; Windows `HKCU\Software\Classes\coderstanding` via `reg add`) runs
    `coderstanding helper url-start`: start the helper (as `helper start`) unless one answers. The URL
    is never used: on Linux it is one ignored argument after `--`, on Windows it is not passed at all.
    `uninstall` removes it.
  - Tray: no longer at login. The helper starts `coderstanding tray --attached` as a child when Qt is
    installed, with a pipe on its stdin; it closes the pipe before it stops answering, and the tray
    then stops polling at once (a poll could wake the socket again) and quits. One tray at a time
    (a lock file). Menu: open pages, restart, stop, log (no "start": it lives only while the helper does).
  - Migration: install removes older login entries (Linux `default.target.wants` link of the
    service, the tray unit and its link; Windows Startup `.cmd` files for helper and tray).
- **Install**: `coderstanding helper install` (`scripts/install-helper.sh`) also starts the helper and
  verifies it (polls `/api/apps` through the no-proxy opener for ~8 s; on failure prints the last 10 log
  lines and the log path; `helper start` verifies the same way, `--no-start` skips). `serve` starts with
  zero projects (empty state, `/api/apps` lists none); `serve --service` startup errors go to the log and
  to a console's stderr, exit code 1.

### App manager (built 2026-10-30)

Toolbar "Projects…" opens a modal listing every project the helper knows: name, repo and data folders,
last scan, scanner version (old ones flagged "refresh"), classes/connections, graph.json size,
notes and tours counts, scan errors. Per app: Open, Refresh, Rename (registry name only; files
stay put), Remove. Remove asks inside the modal: "Remove from the list (keep its files)" or
"Remove and delete its scan data" (graph.json, cache/, layout.json, an old tour_code.json); an
extra box, listing them by name, also deletes notes.jsonl, specs/, tours/, settings.json in the
data folder. Nothing outside the data folder is ever deleted, and a data folder that is (or holds)
the repo, or sits in the repo anywhere but `<repo>/.coderstanding`, is refused. "Add project…"
sits at the bottom. API (helper only, the usual write guards): `GET /api/apps?details=1`,
`DELETE /api/apps/<name>?data=0|1&notes=0|1`, `PATCH /api/apps/<name>` `{"name"}`; CLI
`coderstanding remove <app> [--delete-data [--delete-notes]]`, `coderstanding rename <old> <new>`;
both use `apps.remove_app` / `rename_app`.

### v1: read-only mirror (built 2026-10-29, dropped 2026-10-30)

A read-only copy of the desktop's maps: `serve --read-only` in the container read
`/data/<app>/` synced by `coderstanding sync` (rsync of graph, notes, layout, specs, tours and a
`tour_code.json` excerpt snapshot, plus a merged `apps.json`), refused every write and labelled
itself "Read-only copy · synced …". Dropped with v2 (see v3).

### v2: local helper and auto-sync (built 2026-10-29, dropped 2026-10-30)

The hosted page sent writes to the local helper and read from the hub; `AutoSync` pushed each
changed app ~2 s after a write and the page waited for the push before reloading from the hub.
Replaced by v3: reads and writes all go to the helper, nothing is pushed.

### Lab setup (still current)

- **Public behind a login** (2026-10-29; was LAN-only earlier that day): the reverse proxy
  sends the host to the login proxy, which passes any signed-in Forgejo user
  (Forgejo sign-up is closed; until 2026-11-11 only listed emails); own TLS certificate,
  Force SSL + HSTS. The maintainer's setup: `docs/private/LAB.md`.
- **Scanning never happens on the lab**; it happens on the PC that opens the page (Refresh and
  Add project go to the helper). A browser-only scanner (Pyodide) could come later.

## 13. Testing

- Scanner: pytest with small fixture repos under `tests/fixtures/`
  (`csharp_basic`, `godot_gdscript`, `godot_csharp`, `python_basic`, `ts_basic`), asserting
  nodes and edges. Real-repo smoke runs on Coderstanding, the test game and its addon.
- View engine (collapse, concrete, zoom) and text format: pytest on small graph fixtures.
  Most bugs will live here, so it gets the most tests.
- Viewer UI: manual for now.

## 14. Milestones

1. **Model + scanners**: graph model and JSON writer, resolver, file walk, level guesser,
   `scan` CLI first; then in parallel: C# module; GDScript + Godot project/scene + stack
   reader; Python + JS/TS modules. Then scan Coderstanding, the test game and its addon.
   After the readers: per-file cache + parallel parsing (4.0), timed on the test game.
2. **View engine + text CLI**: collapse, both views, zoom, slim text, `add`/`graph`/`zoom`/
   `node`. Usable by Claude before any UI exists.
3. **Viewer**: `serve`, drawing, slider, view toggle, zoom with breadcrumbs.
   Includes `curate`/`set`, and the first curation pass on the test game to check the levels.
4. **Notes and specs**: hint editing, level overrides, bindings, singletons, lost notes;
   spec store + `specs`/`spec` CLI + sidebar; `deps` CLI + stack tab; Claude skill.
5. **Hosting**: hub mode, apps page, Forgejo scan, upload, deploy to a server (12b).
6. **Expand classes into functions** (12c): `from_member` in every reader, compound nodes with
   fan-out lines, function notes, `node --functions`.
7. **Sequence diagrams and wiki links** (7b): diagram store + CLI, viewer list and badges,
   Mermaid rendering, link parser, Claude-drafted diagrams.
8. **Tours** (7c): shared Markdown store (or reuse it if specs/diagrams built it first), `focus`
   in `compute_view`, anchored code ranges + fingerprints, `tours`/`tour` CLI and AI drafts,
   Tours tab with player, TTS and Edit tour, Open in editor. After 7 (wiki links).
   Then audio: word-count seek bar and follow-along highlight, optional recordings
   (MediaRecorder upload).
9. **Architecture rules** (12a, built): `layers` settings, `layer` warning, `rules` CLI extension, offending lines in the viewer.
10. **Godot loose ends** (12a): built 2026-10-30: GDScript / C# emit and hookup reading, then the signal / handler / autoload warnings.
11. **Tune on real repos**: run on Coderstanding, the test game and its addon, fix resolution gaps, measure token savings (same tasks with and without the graph).

## 15. Out of scope (for now)

- Dependency-injection containers and runtime analysis.
- Languages beyond C#, GDScript, Python and JS/TS (the language-module split keeps the door
  open).
- Method-level graphs (call graphs inside a class).

## 16. Decisions from planning (2026-10-29)

- Specs are this tool's own; `docs/COMPONENTS.md` stays project-specific and is not imported.
- Notes and layout are one item per line, sorted (merge-friendly).
- Selecting a spec shows its classes plus one faded layer out, like zoom.
- Abstract classes with real code stay as nodes in Concrete view.
- Scenes are nodes; type toggles switch outside code / domains on and off, the types strip hides scenes (`.tscn`).
- Claude sets levels, domains and drafts hints through `curate`/`set`; your values win.
- Making it part of Claude's normal flow comes later; what an agent needs is collected in
  `docs/AI_GUIDE.md`.

## 17. Open questions

- Otherwise none blocking. Revisit after the first scan of the test game.

## 18. Offline guarantee (built 2026-10-30)

The user runs it at work on company code: it must make **zero** outside calls (user,
2026-10-30). Rules, each enforced by a test (`tests/test_offline.py`, e2e):

- **Runtime guard** (`offline.py`): `install()` adds a `sys.addaudithook` hook (cannot be
  removed) that raises `OfflineError` naming the destination for every `socket.connect` /
  `connect_ex` / `sendto` / `sendmsg` / `bind` and every name lookup (`getaddrinfo`,
  `gethostbyname[_ex]`, `gethostbyaddr`, `getnameinfo`) that is not loopback. Allowlist:
  127.0.0.0/8, ::1 (also IPv4-mapped), the names `localhost` / `localhost.localdomain` /
  `ip6-localhost` / `ip6-loopback`, AF_UNIX paths, and lookups for no host. The hook sits in the
  C socket module, so `_socket` and Windows (`localhost` = ::1) are covered; nothing in it is
  POSIX-only. Installed by `cli.main` (CLI, `serve`, the `rescan` child), the scan process pool's
  initializer, the tray and the Claude hook.
- **git** (`filewalk.git_files`): only `ls-files`, run with `-c protocol.allow=never -c
  core.fsmonitor=false` and `GIT_NO_LAZY_FETCH=1` (`offline.GIT_OFFLINE`), so no transport and no
  partial-clone lazy fetch can run. No network subcommands anywhere (static test), except the
  opt-in data sync (7f): `datasync.py` runs `pull`/`push` only when the user set `auto_sync` or ran
  `coderstanding sync`, in a separate git process; its other git calls keep `GIT_OFFLINE`.
- **Server**: `make_server` refuses any non-loopback host; there is no CLI option for one (the
  hosted shell on the lab is a separate static server). Every response carries
  `Content-Security-Policy: default-src 'self'; connect-src 'self'; img-src 'self' data: blob:;
  media-src 'self' blob:; style-src 'self' <hash>; script-src 'self'; object-src 'none';
  frame-ancestors 'none'; form-action 'self'; base-uri 'none'`, `Referrer-Policy: no-referrer`,
  `X-Content-Type-Options: nosniff`. The one inline style is Cytoscape's injected container rule,
  allowed by its sha256 (a test recomputes it from the vendored file).
- **Speech**: only voices with `localService === true` (`tours.js` `localVoices`, used by the
  picker, the default choice and the player's "voice ready" check). Chrome's "Google …" and
  Edge's "Microsoft … Online (Natural)" voices send the text away and are never used; no local
  voice = the silent timeline with the usual note. If a browser reports no on-device voice at all,
  the picker lists what it has, marked "online", with "Choose a voice (online)" selected: an online
  voice is used only after you pick it by name, never by default (2026-11-11). "Online" = the name looks like a network voice (`Online`, `Google …`, WaveNet) and `localService` is not true; espeak-ng via speech-dispatcher is reported non-local by Chromium but is on the device, so it is not labelled online and may be auto-picked. The picker shows the best 8 for the page language (tiers: Natural/Neural/Piper/Siri, other plain, espeak base, then espeak `+variants` and robots, exact language first) with "More voices..." for the full list; the top-ranked is auto-picked, a remembered name wins, and an espeak-only best voice shows a hint to install a better one (2026-11-11).
  **Built-in voices** (Piper, section 7c Audio, 2026-11-13) run on this PC: the local server makes
  the clips with the user's own voice files; nothing is downloaded, and the guard stays as it is
  (Piper and onnxruntime make no socket calls; checked under the guard).
- **Hosted page**: the deliberate exception. With no `~/.config/coderstanding/hosted.json` (and
  no `--allow-origin` / env) there is no cross-origin access at all: the **work setting**.
- **Tray**: polls `127.0.0.1:8517` through a no-proxy opener (an `HTTP_PROXY` at work never sees
  it); its "Open hosted page" entry appears only when an origin is configured.
- **Check**: `coderstanding privacy [--port N]` prints guard, bind address, helper running,
  allowed origin (none / which, and where it came from), voice and git policy, and a verdict.
  No systemd or `/proc` checks, so it runs on Windows too.
- **Tests**: unit (loopback rule), runtime in a fresh interpreter (1.1.1.1:443, example.com,
  UDP, bind 0.0.0.0, urlopen and `_socket` refused; 127.0.0.1 and `localhost` work), real CLI
  reports the guard on, a static scan of `scanner/`, `scripts/`, `viewer/` (not vendor) for
  network APIs and off-site URLs against a short commented allowlist, the CSP on every route,
  and e2e: every request over the whole run (CDP `Network.requestWillBeSent`) goes to
  127.0.0.1 / `data:` / `blob:`, and the page has the CSP.
- **Imports**: tree-sitter and the grammar packages load compiled grammars from the installed
  wheels; importing and parsing under the guard makes no socket call at all (tested).
