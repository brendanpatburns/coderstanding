# Branch C `feat/comment-branch-links`: report (Claude, 2026-11-28)

## What changed
- `spec_branches.py`: `from_comment` (open the Draft branch for a spec / rule / word comment, or join the open branch that already edits that line or card, or that the thread links; record it in `from_comments`; post the reply with `branch: <id>` as whoever opened it). `ai_branch(..., words=, ai=)`, `branch_for(words=)`. New edit kind `change-card` (title and why, `before` / `before_text` → `title` / `text`; one per card; clash with main; rebase; merged through `Cards.write` as the edit's author; branch view `reword` on the card). `merge(asked_in=)`: the asker approves; records `merged_by`, `merged_ai`, `merged_asked`, `merged_asked_in` (`merged` stays a time string). `comment_branch` hook.
- `comments.py`: `add(branch=)`, `derive` (resolved from a merged branch, open + `branch_note` after a close; a hand Resolve / Reopen after that wins; Reopen stores `reopened`), `thread`, `merge_asker`, `branch` and `branch_note` in comment JSON, `FOLDER_OF`.
- `cli.py`: `branch --new T --from-comment ID`, `--merge --asked C` (AI only; no `--anyway`), `--change-card CARD --to/--text`; `--edit-id E --to` rewords a change-card's title. An AI's `spec <id> --set title=… / --text …` is now a change-card edit (B's gap).
- `server.py`: `POST /api/branches {from_comment}`; merge `{ai: true, asked}` = the CLI check.
- `textout.py`: `do:` hints (`--from-comment`, `--merge --asked`, branch rework: reword / split / drop / add), `(AI replied: branch X, …)` in `specs --lines`, change-card rows, "merged … by AI, as sam asked".
- Viewer: reply branch link + code worktree, "Waits for you: merge the branch", Open branch / Merge myself… / Ask AI to merge, branch page Ask AI to merge, "AI merged branch X, as sam asked" fold, branch-merged meta, hover Approve on title and why (`titleApproveHtml`), change-card Before / After (`rewordHtml`, `editRows`).
- Tests: `tests/test_comment_branch_links.py` (6, incl. the coordinator's "AI reworks a commented branch" flow), `test_spec_page.py` updated (B's refusal is now a branch edit), e2e step "Specs tab: comment branch links".
- Docs: DESIGN 7d "Branch links", 7h (Who, storage, kinds, CLI, API, title Approve), COMPONENTS, AI_GUIDE.
- Spec drafts: 8 AI add edits on `spec-comments` in Draft branch `comment-branch-links` (app data folder).

## Choices (Claude's; say if you want them different)
1. Any thread with a branch link resolves on merge (also a Note that got a branch), not only Remove / Change.
2. `--from-comment` opens / joins and replies; it adds no edit itself (the `do:` hint gives the edit).
3. An AI's merge never takes `--anyway`; with open items it stops and the AI replies with the list.
4. "Merge myself…" opens the branch page (its Approve and merge has the checks and the dialog).
5. Title Approve shows for an old AI draft card on main and for an AI's new card / change-card edit in a branch (approves that edit). "A person's draft card" has no approval state today, so nothing shows there.
6. A card-level comment joins a branch that edits anything in that card.
7. The linked thread keeps a Resolve button (anyone may still resolve by hand).

## Mock-up differences
- Resolve button beside the three branch buttons (mock has none there).
- Code worktree sits on the link row when it fits (mock: own row); no "built, 3 tests changed" text (not in the data yet).
- The AI reply text is the tool's short line ("Opened branch “X” for this."); the AI can reply again with detail.

## Follow-ups (not done)
- `anyway: true` tick under Ask AI to merge (notes "Merging").
- Comments on a branch's new line moving to the new main line id on merge (audit item; not in C's brief).
- `specs --lines` does not show branch edits (B's follow-up still open).
- `~/AI/Rules/skills/spec-writing/SKILL.md` still says rewordings stay suggestions (B's follow-up).
- Server: `post_branch` with `from_comment` nests `tours_lock` → `cards_lock`; a shared comments lock would be clearer (A's follow-up).
