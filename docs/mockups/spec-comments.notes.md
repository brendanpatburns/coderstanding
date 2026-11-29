# Spec comments: mock-up notes (2026-11-28, Claude's draft)

Mock-up: `spec-comments.html`. Hash states (combine with commas): default = every state on one page, `#need` (Only what needs me on), `#dark`, `#light`.
Data: made-up lines for a VR pose tool. Names, branches and worktrees are fake.

## User asks
- 2026-11-28: "let me comment on the specs so if I want to remove one I can make for the bot to remove with a comment so it can and fix things relating to it!" [you]
- 2026-11-28: "OR edit comments of course as well if I want to keep it but have the bot change it". [you]

## Goals (Claude's draft, each one checkable in the mock-up)
- G1 You can comment on a line, a spec, a rule or a glossary word. From where you read, it takes 2 clicks at most (hover bubble, or "…" → Comment…).
- G2 A comment has one kind: **Note** (just words), **Remove** (take this away), or **Change to …** (new words, shown next to the approved words).
- G3 A line, spec or word with open comments shows a bubble badge with the count, without hover. Its kind shows as a small chip.
- G4 The AI's reply sits in the same thread, marked "AI". For Remove and Change, it links the spec branch it opened and the code worktree.
- G5 The AI never changes main itself: every AI spec change is a Branch edit. A Remove or Change comment becomes a branch edit; the line shows the usual teal "Removing in <branch>" flag.
- G5b You can tell the AI to merge from the thread (**Ask AI to merge**); an AI merge is recorded as "Merged by AI, as <person> asked". Without that, a person merges.
- G6 A resolved thread folds to one line ("Resolved · …"). Click opens it again.
- G7 The summary sentence counts open comments, split into "for the AI" and "wait for you". "Only what needs me" shows only the threads that wait for you (an AI reply to read, a branch to merge, an AI question).
- G8 The AI finds open spec comments in text it already reads (`specs <app> --lines`) and in one filtered listing for every kind (`comments <app> …`, see below).
- G9 Same comment store as tours (DESIGN 7d): Reply, Resolve, Reopen, Edit / Delete your own, Ctrl+Enter sends.
- G10 Light and dark; works at 860 px (outline → dropdown) and 520 px (keyword above the text).
- Non-goals: real writes; the AI running by itself (a person tells it "do the spec comments"); notifications; @mentions; comments on quoted words; comments inside the Branches view (a branch is already the review place); comment history.

## UI approaches compared
- A. **Inline thread under the item** (picked): a hover bubble beside Approve (and "…" → Comment…) opens a box right under the line, like the removal note and the branch editors do today. Open threads show as a badge; clicking it unfolds the thread in place. Pros: you read the comment next to the words it is about; one pattern for line, spec header and word; works at 520 px with no extra panel; reuses the tour comments' thread look. Cons: long threads push the next lines down (eased by folding).
- B. **Side panel** (margin comments, like a word processor): threads in a right column lined up with their lines. Pros: the reader never moves. Cons: the page already has the outline on the left, so three columns crowd 1180 px; at 860 / 520 px it must turn into a drawer, so it becomes approach C anyway; lining threads up with lines breaks with Pin headers and folding.
- C. **"…" → Comment only, plus a Comments list view** (a filter or a third Specs | Branches | Comments switch). Pros: the reader stays calm. Cons: no hover start (G1 fails on discoverability); reading a comment means leaving the line; one more top-level view to learn.
- Why A: it meets G1–G10 with the fewest new ideas. It is the same "note opens in place" pattern the Specs tab already uses for "AI asks to remove this" and "Change in a branch…". From C we keep two cheap bits: "…" → Comment… for keyboard users, and the Show menu gets "Open comments".

## Behaviour (draft)
- **Start**: hover or focus a line → a bubble button appears left of Approve. Click → the box opens under the line: kind (Note | Remove | Change to …), a text field ("Why?" for Remove, "Anything else?" for Change), Comment / Cancel. Change to … shows the approved words (read only) and an editable copy with the keyword picker; the changed words light up, like a branch's After row.
- **Spec, rule, word**: the same bubble on the header row (spec / rule) or the word row (glossary). Remove there means the whole card.
- **Badge**: bubble + open count on the line's right, always visible. One chip names the open kind ("You: remove", "You: change"). It does not count as a flag, so the line's flags stay as they are.
- **AI acts** when a person asks it to (e.g. "do the open spec comments"): Note → reply, then resolve; a Note that asks for a change gets a Branch like Change to …. Remove / Change → open a Draft branch named after the comment, add the edit, make a code worktree for the code that goes with it, then reply: what it changed, the branch link, the worktree, tests touched. The thread state becomes "Waits for you: merge the branch".
- **Branch link is automatic** (user, 2026-11-28): opening a branch from a comment (`--from-comment ID`, or the API's `from_comment`) posts the AI reply in that thread with the branch link and the code worktree by itself. The AI never has to add the link; it can reply again with more detail.
- **Never "can't"** (user, 2026-11-28): a comment on main that asks for a change always gets a Branch that does it. The AI never replies that it is not allowed; its reply says what the branch does.
- **Resolve**: a Note thread is resolved by the AI after its reply. A Remove / Change thread resolves by itself when its branch merges ("Resolved · branch merged by sam", or "AI merged branch X, as sam asked"). The AI's reply offers Open branch, Merge myself and **Ask AI to merge**. Closing the branch reopens the thread with a line saying so. Anyone may still Resolve or Reopen by hand.
- **AI unsure**: it may reply with a question and leave the thread open; that counts under "wait for you".
- **Only what needs me**: shows threads whose last word is the AI's (a reply to read, a branch to merge, a question). Your own comments the AI hasn't picked up yet do not need you: they count as "for the AI" in the summary.
- **Lost**: a comment whose line was deleted keeps showing on its spec as "Line gone", never dropped (7d's rule).

## Data shape (sketch for later)
Same store and fields as DESIGN 7d, plus three optional fields:
```
target:  spec:<id>#l3 | spec:<id> | rule:<id>#l2 | rule:<id> | term:<id>
ask:     note | remove | change | merge   (default note; merge = "AI, merge the linked branch"; anyway: true allowed)
to:      "WHEN you double-tap grip → the pose resets"   (ask: change only)
branch:  <spec branch id>               (set by the tool, never typed: on the reply posted when a branch is opened --from-comment; the thread resolves on its merge)
```
Storage: `<data>/specs/<id>.comments.jsonl` (and `rules/`, `glossary/`), next to the card, union-merged.

## What the AI reads (CLI sketch)
`specs <app> --lines` gets one indented line under each line, spec or word with open comments:
```
$ coderstanding specs vrpose --lines
vrpose specs: 42 lines · 38 approved · 2 drafts · 3 comments open (2 for the AI, 1 waits for a person)

Pose snapping (pose-snap) [built]
  ✓ l1 WHEN you let go of a hand near a bone → the hand snaps to it [tested]
  ✓ l2 WHILE Snap is on → a ghost hand shows where it will land [built]
      comment c41f09a2 sam: remove: "We never look at the ghost, it only hides the bone."
  ✓ l3 WHEN you double-tap grip → the hand lets go of the bone [tested]
      comment 9e0b1c77 sam: change to "WHEN you double-tap grip → the hand and arm go back to rest"
        "Letting go isn't enough, I want the whole arm back."
  ✓ l4 IF no bone is in reach → nothing snaps and the hand stays [built]
      comment 5d2a6e10 sam: remove (AI replied: branch remove-snap-limit, waits for a person)

Glossary
  grip: the side button you squeeze to hold
      comment 77a1c3f4 sam: note: "Say which hand: both work."
```
`comments <app>` is the one shared listing (below); `specs <app> --comments` = `comments <app> specs`.
```
$ coderstanding comments vrpose specs
vrpose comments · specs: 3 open (2 for the AI, 1 waits for a person), 5 resolved

For the AI
[c41f09a2] remove  spec pose-snap l2  sam, 20 min ago
  line: WHILE Snap is on → a ghost hand shows where it will land
  why:  We never look at the ghost, it only hides the bone.
  do:   branch <app> --new "Remove ghost hand" --from-comment c41f09a2   (posts the reply with the branch link by itself)
        branch <app> <branch> --remove pose-snap --line-id l2, then fix its code in a worktree
        comment <app> --reply c41f09a2 "…"   (optional: more detail; the link is already there)
[9e0b1c77] change  spec pose-snap l3  sam, 5 min ago
  line: WHEN you double-tap grip → the hand lets go of the bone
  to:   WHEN you double-tap grip → the hand and arm go back to rest
  why:  Letting go isn't enough, I want the whole arm back.

Waits for a person
[5d2a6e10] remove  spec pose-snap l4  branch remove-snap-limit (Ready, code built)

(5 resolved: --all)
```

## One comment listing, with filters (scope add, 2026-11-28)
User ask (via the lead): the AI's listing must filter by everything, across every kind. One command and one API route, built on the existing `comments.py` store (every kind already plugs in with `add_kind`). Spec branches become one more kind (`branch:<id>`, `branch:<id>#<edit id>`).

**CLI**: `comments <app> [WHERE] [--by NAME ...] [--ai | --no-ai] [--all | --resolved] [--ask note|remove|change] [--for-ai | --for-person]`
- No WHERE = every comment in the app, all kinds.
- WHERE = an area: `specs`, `rules`, `glossary` (alias `words`), `tours`, `branches`.
- WHERE = one item: `spec pose-snap`, `rule <id>`, `term grip`, `tour walk`, `branch remove-snap-limit`, or any target prefix (`spec:pose-snap#l2`), or a pasted `@app spec pose-snap l2` ref. An item includes its lines / steps / edits.
- `--by NAME` (repeatable): comments by that person or co-worker (thread starters and replies). Names match `notes.human_author()` names, ignoring case.
- AI comments: shown in context (as replies) always; as their own rows only with `--ai`. `--for-ai` (the default sort's first group) = open threads whose last word is a person's, so the AI's own comments are never in its "to act on" list.
- Open by default; `--all` adds resolved, `--resolved` shows only resolved.
- Output groups: "For the AI", "Waits for a person", then "(N resolved: --all)". Each row: `[id] <ask> <kind> <item> <line/step/edit> <author>, <age>`, then the item's words, `to:`, `why:`, replies indented, `do:` hints for the AI's group only.
- `tour <app> <id> --comments [--all]` stays as an alias of `comments <app> tour <id> [--all]` (same printer, `textout`), so there is one listing.

```
$ coderstanding comments vrpose --by alex
vrpose comments · by alex: 2 open (2 for the AI), 1 resolved
For the AI
[0b7e55c1] note    tour walk  step 3 "Bones"  alex, 1 day ago: The step skips the elbow.
[a91f3d02] change  branch remove-snap-limit  edit e2  alex, 2 h ago
  to:   IF no bone is in reach → the hand shakes once
  why:  Nothing at all feels broken; a small shake says "no".
(1 resolved: --all)

$ coderstanding comments vrpose
vrpose comments: 6 open (4 for the AI, 2 wait for a person), 9 resolved
  specs 3 · glossary 1 · tours 1 · branches 1
…
```

**API**: `GET /api/comments?app=&where=<area|target prefix>&by=<name>[&by=…]&state=open|resolved|all&ai=0|1&ask=&for=ai|person` → the same `{me, comments: [...]}` as 7d (plus `ask`, `to`, `branch`, `kind`, `item` title, `waits: ai|person`) and `counts: {open, resolved, for_ai, for_person, by_area: {specs, tours, …}}`. Today's `?target=<prefix>` stays as the item form. `GET /api/comments.txt?...` = the CLI text (Copy for AI).

**One place**: a filter step in `comments.py` (`select(kinds, where, by, state, ai, ask, waits)`) used by the CLI, the API and the viewer's counts; each kind's owner (`add_kind`) only says how to title its items and lines. No kind keeps its own listing.

New CLI bits: `comment <app> spec:<id>#l3 "<text>" --ask remove|change [--to "WHEN …"]` (person, `--by`), `branch <app> --new "<title>" --from-comment ID` (opens the branch and posts the linked reply in the thread). `warnings` lists lost spec comments like lost tour comments.

## Merging (user decision, 2026-11-28)
User: the AI must use spec Branches for every spec change it makes from a comment; nothing goes straight to main. The AI may merge a branch itself, but only when a person told it to. Otherwise the person merges.
- **Say "merge it"**: in the thread (line, spec or branch page), **Ask AI to merge** posts a reply with `ask: merge` ("Merge it when the checks pass."). A comment on the branch page with kind **Merge** does the same. Free words like "merge it" in a Note do not count: the AI needs the kind, so nothing merges on a guess.
- **The AI merges**: `branch <app> <id> --merge --asked C` (C = the person's merge comment id). It refuses when C is not a person's open `ask: merge` comment on this branch, or on a thread whose AI reply links it. Merge asks first (DESIGN 7h) as usual: with open items the AI stops and replies with the list, unless the person ticked "even with open items" under Ask AI to merge (stored as `anyway: true`).
- **Recorded**: the branch keeps `merged: {by: claude, ai: true, asked_by: sam, asked_in: <comment id>, at}`. The branch page says "Merged by AI, as sam asked" with a link to the comment; the thread folds to "Resolved · AI merged branch X, as sam asked".
- **CLI sketch**:
```
$ coderstanding comment vrpose --reply 5d2a6e10 "Merge it when the checks pass." --ask merge --by sam
$ coderstanding comments vrpose --ask merge
For the AI
[e310aa94] merge  branch remove-snap-limit  sam, 1 min ago: Merge it when the checks pass.
  do:   branch vrpose remove-snap-limit --merge --asked e310aa94
$ coderstanding branch vrpose remove-snap-limit --merge --asked e310aa94
merged remove-snap-limit (2 edits) · by AI, as sam asked (comment e310aa94)
$ coderstanding branch vrpose remove-snap-limit
remove-snap-limit · merged 2026-11-28 by AI, as sam asked (comment e310aa94)
```
- **DESIGN 7h change** (Spec branches): "only the person marks Ready and merges" becomes "a person merges, or an AI merges when a person told it to (an `ask: merge` comment)". The **Who** bullet and the CLI's `--merge` (person only) change the same way. Ready stays a person's step.

## Every AI spec change goes through a Branch (user decision, 2026-11-28)
Not only changes from comments: every spec change the AI makes (new draft lines, rewordings, removals, new specs / rules / words) goes into a Branch. Main changes only on a merge. What this changes in DESIGN 7h (no code yet):
- **AI draft lines on main**: gone. `spec --line` by an AI adds an `add` edit to a Draft branch (the one named with `--branch`, else a new one). The `~` AI draft mark shows only inside a branch.
- **Suggestions** (`--suggest`, rewording pill "AI has a rewording"): become `change` edits in a branch. The pill on main turns into the teal "Changing in <branch>" flag. Spec branches' rule "AI rewordings stay suggestions on main" goes.
- **Removal requests** (`--suggest-remove`, "AI asks to remove this"): become `remove` / `remove-card` edits in a branch.
- **Questions and conflicts** (`--ask`, `--conflict`): stay on main; they change nothing.
- **`quick` queue and Approve all**: on main they have nothing left to approve. "Approve all quick ones" becomes "approve every AI edit in this branch" (Approve branch); the summary's "drafts wait for you" counts branch edits.
- **`--delete-line` (AI)**: deletes only its own edit in a Draft branch (`--drop-edit`); on main the AI deletes nothing.
- **AI-drafted cards** (spec / rule / word with `ai: true` on main): become `new-spec` / `new-rule` / `new-word` edits; `Cards.delete(ai=)` on main goes.
- **Person's direct edits on main** ("Edit words now", approve) stay as they are.
- **Merge**: a person merges, or the AI when a person told it to (see Merging).
- Old AI drafts already on main: a one-time move into one Draft branch "AI drafts (moved)" (user, 2026-11-28: Move).

## Current defaults (Claude's picks; the user has not objected yet)
- One Branch per comment, unless the person asks to group (e.g. "put these in one branch").
- A Note can ask the AI to act (e.g. "this line is unclear, reword it"): the AI then makes a Branch like for Change to …. A Note that asks nothing gets a reply only.
- The button stays "Change to …" (matches "Changing in …").
- Lost comments show in `comments <app>`, marked `lost`, last; `warnings` still counts them.

## Quick approve on title and why (user ask, 2026-11-28)
- A spec's (or rule's) title and why get the same Approve button as a line: on hover/focus, beside the text, when they wait for a person. Today they are only approved from the spec "…" (Approve title and why). Built with the comments work.

## Build plan after the plan audit (Claude, 2026-11-28)
Fixes folded in from the audit:
- **Clash**: a comment on a line (or card) that an open branch already edits adds to that branch, never a second branch.
- **AI merge**: the person who asked is the approver (`approve_line` gets the asker, not `claude`). Records: keep `merged` a string; add `merged_ai: true` and `merged_asked: <person>`, like `code_merged_by`. The API merge route gets the same person check as the CLI.
- **Store**: comments move out of `tours.py` into an app-level `Comments` with kinds tour, spec, rule, term, branch. Comment ids unique across the app (so `--reply`, `--asked`, `--from-comment` find one).
- **Resolve**: a Remove / Change thread's resolved state is derived from its branch (merged = resolved, closed = reopened), never written. Lost threads that are resolved do not warn.
- **Branch add lines**: a comment on a branch's new line targets the branch edit; on merge it moves to the new main line id.
- **Field name**: comment intent is `want: note|remove|change|merge` (`ask` already means a spec line question). The review button that approves a whole spec subtree keeps its name; the branch merge button says "Merge".
- **Branch comments**: the Branches view shows comment threads (drop the non-goal).
- **Auto reply author**: the person who opened the branch (AI = `claude`, ai: true).
- **Move of old AI drafts**: CLI only (`specs <app> --move-ai-drafts`), idempotent (a second run finds nothing), backs up the data folder's specs/rules/glossary first, carries open questions and suggestions into the branch edits; prints what moved.
- **Quick Approve on title and why**: shows wherever a title or why waits for a person (a person's draft card, and AI cards inside a branch), not only `node.ai`.
- **Savings**: no `specs --comments` (use `comments <app> specs`); `--for-ai` / `--for-person` are the default output groups, not flags.
- Data repo whitelist already takes whole `specs/ rules/ glossary/ branches/ tours/` folders: nothing to change.

Branches (in order):
- **A `feat/comments-core`** (Opus): app-level store + kinds, `want`/`to`, app-unique ids, `comments` CLI/API/.txt with filters, `tour --comments` alias, open counts in `specs --lines`, `warnings`, viewer threads and badges in the Specs tab and Branches view, matching the mock-up.
- **B `feat/ai-via-branches`** (Opus, beside A): every AI spec write goes into a Draft branch, queue / Approve all changes, `--delete-line`, the move command, DESIGN 7h edits.
- **C `feat/comment-branch-links`** (after A and B): `--from-comment` + auto reply, add-to-open-branch, derived resolve, Ask AI to merge / `--merge --asked`, merge records, quick Approve on title and why.
