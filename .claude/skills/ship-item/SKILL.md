---
name: ship-item
description: Close a klayout-tools roadmap item (or one phase of it) in one commit on a work branch - status row, Effort table, guide text, design doc, TO_TEST.md, public-docs style, tests, and the `ID: what now works` commit message. Use when an item such as RTE-10, MAT-3 or PWR-7 is finished, when the user says "ship it", "mark it done" or "close the item", or before committing work that completes an item. Not for releases (the `Version X.Y.Z` commit on main): use the release skill for those.
---

# Ship a roadmap item

CLAUDE.md says that when an item ships, the docs change **in the same commit** as the code. `tests/docs`
checks links, citations and IDs only; the steps below cover the rest. Work on the branch the code is on;
never commit to `main` (main takes release commits only, see the release skill).

Start by naming the item ID and whether it is the whole item or a phase. Read the item's row in
`docs/ROADMAP.md`, its design doc (the row's Details link) and the diff of the work (`git diff main...`).

## 1. Status row

In the item's `### XYZ:` table in `docs/ROADMAP.md`:

- **Whole item:** Status `Done`, Effort `—`, Needs `—`, Details pointing at the guide section (step 3), not
  the design doc. Shorten the Item text to what the feature is; the "(done: …; left: …)" notes go.
- **A phase:** Status stays `Partial`. Update the "(done: …. Left: …)" note inside the Item text, and lower
  Effort to what is left.
- Statuses in use: `Planned`, `Partial`, `Done`.
- Search the roadmap for the ID (`## Where things stand`, `## Order`, `## Milestones`, other rows' Needs) and
  update what the change makes stale. Items that listed this one under Needs may now be unblocked.

## 2. Effort table

Do not adjust `## Effort` by eye. Run:

```sh
python3 .claude/skills/ship-item/effort_sum.py
```

It prints the table the rows give and what differs from the roadmap. Copy the differing cells in, then run it
with `--check` (exit 0 = matches). If the Must total changed, also fix the sentence after the table that quotes it
("The open Must items alone are …").

## 3. Guide text

User-facing text goes in the matching `docs/guide/*.md` (routing.md, schematic.md, centroid.md, lvs.md …),
in the present tense, describing what exists: what the tool does, where it is in the menus, keys, limits.
Leave out plans, phases, history and how it was built. Link the new section from the roadmap row
(link text `routing.md`, target `guide/routing.md#drag-segment`); the anchor is the heading lowercased with spaces as `-`.

## 4. Design doc

If the Details link was a `docs/design/*.md`:

- It names no other open item: `git mv` it to `docs/archive/` (or delete it if nothing in it is worth keeping),
  and fix every link to it (`grep -rn "<name>.md" docs README.md TO_TEST.md`).
- It still names open items: keep it, cut or shorten the shipped section, and keep its first lines naming
  the items it still covers. Every design doc must name its items in its first lines and be cited from the
  roadmap.

## 5. TO_TEST.md

If the feature passes tests but needs a person in KLayout (drag feel, previews, popups, timing), add an
unticked entry under the right heading: what to do, what should happen, the item ID in parentheses, and any
known problem as "Found: …" with leads (file, function). Remove entries this work fixed.

## 6. Public-docs style pass

Read every changed line in `docs/`, `README.md`, `TO_TEST.md` and `designs/README.md`. The docs are public:

| Not this | This |
|---|---|
| "we route", "our router" | "the router routes", "the Route tool" |
| "done Dec 2", "decided Nov 29" | nothing; the roadmap status says it |
| "next week", "once I have time", "after the meeting" | nothing |
| "blazing fast", "powerful", "seamless" | the measurement: "0.22 s per plan on the Miller OTA" |
| a bare date | a date only beside the tool version or commit it pins ("kpex 0.13.0 …") |

Sentences are plain and concrete. Measurements name the design and the setup they came from.

## 7. Tests

Use the `test-runner` agent: the fast tier plus the suites of the packages touched (`docs` always). If the item
touches `route`, `matching`, `power` or `verify`, also run the `verify-design` skill on the affected designs, and
start `scripts/check.sh full` in the background. Report the skip counts with the result.

## 8. Commit message

Draft it and show it; commit only when the user says so.

```
RTE-10: Drag a run of a routed wire sideways, its neighbours stretching

Phase A of RTE-10: the Drag Segment tool moves a run between two bends and redraws it
through the router's clean-up; one undo step. Guide section in routing.md, roadmap row
and Effort table updated, layout-features.md §7 kept for phases B and C.

Checked: fast tier and tests/route pass (gui: 0 skipped); ota5t and ota_miller clean in
KLayout and Magic DRC on sky130A and gf180mcuD, netgen and KLayout LVS match.
```

- Subject: `ID: what now works`, plain words, no trailing period. Several items: `PWR-7, REF-2: …`.
  Roadmap-only changes: `Roadmap: …`.
- Body: what was done, then how it was checked, with the skips named.
- No version number here: versions change only in release commits.
- End with the attribution line the session's instructions give.
