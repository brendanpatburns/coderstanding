# Branch A `feat/comments-core`: build notes (Claude, 2026-11-28)

## What changed
- `comments.py`: one app store (`app_comments`, `open_comments`); kinds tour, spec, rule, term, branch. Card and branch owners load on first use. `want` (note/remove/change/merge) + `to`; ids unique across the app; `thread_waits`; `select(where, by, state, ai, kinds)` + counts; `where_prefix` (areas, items, targets, `@app` refs); resolved lost threads do not warn.
- Owners: `Cards.comment_exists/anchor/place` (cards.py), `SpecBranches.comment_*` (spec_branches.py), `Tours.comment_place`; `Tours.comments` is now the app store (lazy property).
- CLI: `comments <app> [WHERE] [--by] [--ai] [--all|--resolved]`; `tour --comments` = alias; `comment --want/--to`; `specs --lines` shows open comment rows and counts; `warnings` prints `lost <kind> comments:`.
- API: `GET /api/comments` filters (`target=` keeps the old item form), `counts`; `GET /api/comments.txt`; POST takes `want`, `to`; `/api/specpage.txt` includes comments. Comment refs work for spec kinds (`refs.py`).
- Viewer: `CoderComments.specs` in comments.js; spec_page.js places bubble/badge, chips, threads, "…" → Comment… (key C), summary, outline counts, needs-me, need note; spec_branches.js: row badge + Comments box on the branch page. `commentHtml` / `formHtml` shared with the Tours panel.
- Tests: `tests/test_comment_kinds.py` (4), updated `test_comments.py`, `tests/js/test_comments.mjs` (+2), e2e step "Specs tab: comments: …", tour comments e2e expectation updated.
- Docs: DESIGN 7d rewritten, 7h Comments bullet, COMPONENTS lines.
- Spec drafts: spec `spec-comments` (7 AI draft lines) in the coderstanding app data.

## Remaining mock-up differences
- Approved lines show no hover Approve (existing Specs tab behaviour, not this branch).
- Branch links, Open branch / Merge myself / Ask AI to merge, "AI merged branch X, as sam asked": branch C.
- Composer: the changed words light up only after posting (Now / Change to rows), not live while typing.
- Comment head: Copy text / Copy location icons (shared control) instead of the words "Copy location"; Edit and Delete both shown.
- Chip order: branch flag before "You: remove"; mock has the chip first.
- Glossary is its own view (existing), not a card under the spec.
- Outline count = open threads (mock counted 3 for 2 threads).

## Follow-ups (not done, no drive-by)
- Coderstanding issue: `brief coderstanding comments.py ...` aborts on an ambiguous name (already in `issues/2026-11-12-brief-ambiguous-name-aborts.md`); `outline coderstanding viewer/spec_page.js` lists no functions for this JS file.
- Server comment writes still lock with `tours_lock`; a shared comments lock name would read better.
- No `--want` filter in `comments` (plan's `--ask`); branch C may add it with `merge`.
