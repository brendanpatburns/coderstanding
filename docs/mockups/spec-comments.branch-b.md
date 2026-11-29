# Branch B `feat/ai-via-branches`: report (Claude, 2026-11-28)

## What changed
- `spec_branches.py`: `branch_for`, `ai_branch`, `ai_edit` (every AI word change is a draft edit in a Draft branch; `--branch` id/title, else a new branch named after the change; joins the open branch that already edits the line or card; a Ready/Building one refuses with "move it back to Draft"; a failed edit leaves no empty branch), `ai_drop` (AI `--delete-line` / `--delete` drop only its own edit), `approve_edits` (Approve every AI edit), branch view `quick` queue + `ai_edits` count, `move_ai_drafts` (+ `plan_ai_drafts`, `backup_specs`, `moving_cards`). New-card edits now carry `links`.
- `cards.py`: `delete(ai=)`, `delete_line(ai=)`, `edit_line(ai=)` guards gone (the AI never reaches main's word operations now).
- `cli.py`: `run_line` / `run_ai_line` / `run_ai_card`, `--branch` on `spec`, `spec-rule`, `term`; `specs <app> --move-ai-drafts`. Memos unchanged (an AI still deletes only its own untouched memo).
- `spec_page.py`: main's queue has no `quick`; old AI drafts are `think` with the move hint.
- `server.py`: `POST /api/branches/<id>/approve`.
- Viewer: page "…" shows "Approve every AI edit in this branch (N)" only on a branch; summary drafts add `ai_edits`.
- `textout.py`: `format_moved`; an edit's `why` is printed.
- Docs: DESIGN 7h + Spec branches, COMPONENTS, AI_GUIDE, docs/skill/SKILL.md.
- Own spec drafts: Draft branch `ai-spec-changes-go-through-branches` (13 AI edits: spec "AI spec changes" + sub-spec "Move old AI drafts") in the coderstanding app's data folder (`~/.local/share/coderstanding/coderstanding/branches/`). `--repo <worktree>` wrote there, not into the worktree.

## Choices made (Claude's; say if you want them different)
1. On main an AI still may: `--ask`, `--conflict`, `--line-links` alone (code links are not words), `--still-true`, and a card's `--set` of stage / priority / importance / links / level / parent.
2. An AI's `--set title=` / `text=` on an existing card is refused: no branch edit kind holds a card's title or why change yet.
3. An AI's new card in a branch takes only title, text, parent, links; stage / priority are refused until merged.
4. A new branch's title comes from the change ("Reword Timer card l2", "Add a line to X", "New spec X").
5. `add` joins an open branch only if it creates or removes that card; line edits join a branch on that line; `remove-card` joins a branch touching anything in the card.
6. Move: a question on a line that leaves main goes into the edit's `why` ("Question: … Answer: …"); other questions stay on main. AI cards move whole only if nobody touched them or anything under them; partly-AI cards stay and are listed. An AI line before any kept line is added at the card's end on merge (merge order rule).
7. Backup folder: `<data>/specs-backup-YYYY-MM-DD-HHMMSS/{specs,rules,glossary}`.

## Follow-ups (not done: out of scope or drive-by)
- `~/AI/Rules/skills/spec-writing/SKILL.md` "In Coderstanding" and "Rewordings … stay suggestions" are out of date now.
- `specs --lines` does not show branch edits; an AI reads them with `branch <app>`. Branch A edits the same printer, so left alone.
- `docs/mockups/spec-comments.notes.md` still says "(no code yet)" for this section.
- Viewer still has the old rewording / removal pills for old data; they go away after the move.
- Coderstanding issue: `outline coderstanding scanner/coderstanding/cards.py` fails "is ambiguous" for a file path; `brief` with a file name too.
- Coderstanding issue: `--repo <worktree>` spec writes land in the registered app's data folder, not the worktree's `.coderstanding/` as docs/AGENTS.md says.
