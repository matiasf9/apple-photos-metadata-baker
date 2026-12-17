---
name: bake-photos-metadata
description: Run this repo's Apple Photos pipeline end to end - find photos whose date/time/location was fixed only in the Photos database, bake it into the files, re-import, carry albums over, back up, verify quality, stage and verify the deletion of the originals. Use when the user wants to fix, bake, or export Apple Photos metadata, or clean up duplicates this pipeline left behind.
---

# Bake Apple Photos metadata

Follow `AGENTS.md` at the repo root, phase by phase. It is the source of truth; this skill only
sets how to work through it.

1. Read `AGENTS.md` fully before running anything.
2. Track the phases (0-7) as a task list and move on only when a phase's **Check** passed.
3. Run long steps (2, 4, 5, 6) in the background with a log; report progress counts.
4. Before Phase 6, show the user: the backup zip path and size, Step 7's failures, and Step 8's
   staging counts. Ask them to copy the zip to an external drive and to approve the deletion.
5. Never delete photos or empty Recently Deleted on your own. Deleting empty albums is fine.
6. If anything stalls with Photos idle, suspect the "What's New" sheet (Phase 0).
7. Finish with Step 9's numbers and the final reminders from Phase 7.
