# Changelog

## Unreleased

- Specs tab: "Copy address" in the "…" menu of a line, spec, rule and word copies where it is
  (`@app spec kitchen l2`, `@app rule danger`, `@app term health`), not its text. Pasted back, the
  address opens the Specs tab on it (`rule`, `term` and line refs are new in `/api/ref`).
- Spec branches: named sets of pending spec edits (add, change, remove or build a line; new or
  removed specs, rules and words) that leave the approved specs alone until a person merges them.
  View main or a branch in the Specs tab (before / after in place, changed words lit), start an
  edit from a line's or spec's "…" menu, tick unbuilt lines under "Not built yet" to build them,
  spot clashes, group Ready branches into batches with a brief for an AI, and approve and merge from
  the branch page (Code changes show when `/api/diff` answers). Stored as plain files in
  `<data>/branches/`. `coderstanding branch`, `/api/branches`, `/api/batches`,
  `/api/specpage?branch=`.
- Merging a spec branch asks first when it is not complete: code not merged into main, lines not
  built or tested, not marked Ready. The page shows a calm dialog (Merge anyway / Cancel); the CLI
  needs `--anyway`; the API answers 409 until `confirm`. `branch <app> <id> --code-merged` (an AI sets
  it after merging the code) or a code branch with its own commits already in main's history (also
  after a fast-forward) skips the question altogether. Ready is now only a warning.
- Stack tab: "Inside the repo" lists which top-level part of the repo uses which (linked in code,
  or loaded by name through loaded-by links), with counts and main modules. Also in `/api/stack`
  (`internal`) and as `inside the repo:` lines in `warnings`.
- `coderstanding diff <app> [--branch NAME | --repo PATH] [--base main] [--all]` and `GET /api/diff`: how a code branch's structure differs from main (classes, links, spec lines whose code changed, tests), with a one-line summary first. Shows only the branch's own changes since it split from main (`--against-now`: against main as it is now). Finds a branch's worktree from git's files; nothing is checked out.
- Specs tab: specs as tiny trees of behaviour lines (WHEN / WHILE / IF / WHERE / ALWAYS, "trigger →
  result"), written as what the program does, never how. Every line has an approval (only a person
  approves; the AI drafts, suggests rewrites and splits, asks questions), a reality from its linked
  code (no code, not built, built, tested) and flags (over complex and conflicts are critical; wordy,
  "that's how", stale and recheck are warnings; limits are settings). Roll-ups per branch, a review
  queue with one-click quick approvals, rules and a glossary. `coderstanding spec ... --line /
  --line-id / --suggest / --ask`, `spec-rule`, `term`, `specs <app> --lines`, `/api/specpage`.
- An AI can no longer delete what a person approved or edited (lines, specs, rules, words): it asks
  with `--suggest-remove --why "reason"`, and a person approves (deleted) or keeps it. `/api/specpage`
  shows the request (`remove`); `specs --lines` prints `remove? reason`.

## 0.3.0 (2026-11-12)

- Progress tracks: per-box progress rings, a project number with its trend since the last scan,
  overview bars, spec chips; `coderstanding progress` and `/api/progress`. Settings can set tracks
  (`=`, `+=`, `-=`).
- Planned work: planned and manually added items, stub detection, `is_built`; `coderstanding plan`
  and a Planned work view in the viewer.
- Location refs: `coderstanding ref`, `GET /api/ref`, Copy text / Copy location menus, `?ref=` links.
- Network messages: one message node per RPC-handling class (sender -> message -> handler); big
  message boxes split by sending function.
- File kinds (Code, Scene, Configuration, Data, Build, Web page, Docs) with chips and a filter;
  non-code files start one level lower. Nickname note field and tag filter.
- New readers and reader work: C (compiler words, `function_macros`, typedefs), Gradle package names
  and version catalogs, Kotlin soft keywords, best-effort parsing with a parse-error warning, `include`
  setting for gitignored folders; scans skip vendored files.
- Own calls: same-module and same-class calls as self edges; JS IIFE functions as module members;
  one-function modules titled by their function.
- One view options table for every graph switch, a calmer toolbar with presets; `curate --redo/--path`;
  `tests --diff` finds every affected test file, tour step and viewer check.
- Safety: worktree writes stay in the worktree, add/rescan keep data out of the repo, tests use a
  temporary registry.
- Fixes: specs view stage filter no longer overwritten by a stale load; tour framing on a resized canvas.
- `settings` edits the folder rule lists `domains` and `loaded_by` (`domains+=glob=Name`, `-=`), and the new
  `library` setting marks statically linked library code (by path glob, name, tag or domain) as outside
  code, so it is hidden by default and left out of hubs, levels and warnings.
- Shell reader (`*.sh`, `*.bash`): scripts as modules with their functions (stubs found), calls
  between functions, `source` and running other repo scripts as links; `git`, `docker` and other
  outside commands are platform names, not warnings. Needs `tree-sitter-bash`.

## 0.2.3 (2026-10-30)

- TypeScript projects: far fewer classes that look unconnected. Imports now resolve through
  tsconfig/jsconfig `paths` and `baseUrl` (with `extends`, JSONC comments and trailing commas,
  and `tsconfig.app.json`-style siblings), workspace package names (`@example/shared` -> its
  folder), barrel files (`export * from`, `export { A as B } from`, `export * as ns from`), default
  exports (incl. `export default class { }`), folder `index` files and ESM `./x.js` meaning `./x.ts`.
  The JS/TS reader adds JSX components (`<UserCard/>`, `<Ns.Item/>`), class decorators and the
  classes listed in them (Angular/Nest `@NgModule`/`@Module`/`@Component({imports})`), `inject(X)`
  fields, `readonly` parameter properties, `implements Foo<T>`, type arguments, `as` casts and other
  type positions, interface members, enums, lazy `import('./x')`, and `.jsx`/`.mts`/`.cts` files.
  An imported class counts as used by the importing file.
- `coderstanding diagnose <app> [--examples]`: a privacy-safe summary of why things are unconnected
  (unresolved import patterns, tsconfig counts, unresolved names), safe to paste into a public issue.
  `warnings` points to it when imports found no file. Scanner version 11 (rescan).
- Java reader (`*.java`): types, nested types, members with line ranges, field/parameter/return/
  generic type refs, calls, imports (single, `.*`, static), `main` entry; Maven `pom.xml` in the
  stack reader (`maven` dependencies mapped from imports by groupId).
- Kotlin reader (`*.kt`, `*.kts`): types, companions, supertypes, constructor-injected and
  delegated properties, calls, imports/aliases, extension functions, entry points; Gradle build
  files feed the stack (Kotlin/Android plugin as stack name, dependencies as `maven`, modules).
  Needs `tree-sitter-kotlin`.
- Field rules: every note field now says who it is for, what goes in, what does not, with a good and a bad
  example. `hint` and `description` are for a non-technical newcomer (what it is FOR, not how the code works).
  Shown in the viewer's "?" tips, the AI guide ("Writing note fields"), `set --help` and `curate`; `set`
  reminds an AI (never refuses) about long or code-like hints. Teams override any part, set the hint length
  and add house rules per project: `coderstanding fields`, the details panel's "Edit field rules", or
  `fields.md` in the project data folder (`GET/PUT /api/fields`).

## 0.2.2 (2026-10-30)

- Fixes #2 (Windows helper):
  - No more console windows: every child process (git, the rescan child, taskkill, schtasks)
    starts through one helper (`procs.py`) that hides the window on Windows.
  - Refresh is manual only: the server and the CLI never rescan by themselves, so `git ls-files`
    no longer runs on every request. A project is scanned by Refresh, `coderstanding rescan <app>`
    or `add` (first scan; `--no-scan` skips it); an unscanned project says "press Refresh". Commands read
    the saved graph, also one an older scanner wrote (noted as "made by an older scanner").
  - One helper only: the server binds its port exclusively (`SO_EXCLUSIVEADDRUSE` on Windows),
    `serve` exits if a helper already answers, `helper install`/`start` start nothing when it
    runs, and `restart` waits for the port to free.

## 0.2.1 (2026-10-30)

- Using it with any AI coding agent, not just Claude Code: `coderstanding guide` prints the full
  reference (`docs/AI_GUIDE.md`) from the installed package; `guide --snippet [--app NAME]` and
  `guide --write <file>` add a short block to a repo's agent instructions (`AGENTS.md`, `CLAUDE.md`,
  `.github/copilot-instructions.md`, `.cursor/rules/coderstanding.mdc`). New README section
  "Using it with AI coding agents".

- Fixes #1 (Windows install):
  - Install docs: `py -m pipx ensurepath` and opening a new terminal are required before `pipx`
    works; `py -m pipx install <wheel>` is the fallback without PATH changes.
  - `serve` (and so the helper) starts with no project registered instead of exiting; the page shows
    its empty state and `/api/apps` is empty. `serve --service` startup errors now also reach a
    console's stderr and exit non-zero.
  - `helper install` starts the helper (`--no-start` to skip); `helper install` and `helper start`
    verify it answers on 127.0.0.1:8517 and otherwise print the last log lines and the log path.
    One line of next steps (adding a project) follows.
  - The tray hint says `pipx inject coderstanding PySide6` for a pipx install, else
    `<python> -m pip install "coderstanding[tray]"`.

## 0.2.0 (2026-10-30)

- First installable release (pre-release, first for Windows): graph viewer, Projects, Tours,
  Specs and Notes, comments, the slim CLI for AI agents, and the offline guarantee.
