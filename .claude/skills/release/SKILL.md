---
name: release
description: Cut a klayout-tools release - pick the version (minor for features or a new klayout-magic-pcells pin, patch for fixes only), set it everywhere it is written, sign off, squash the work into one `Version X.Y.Z: …` commit on main with the work commits listed in its body, and tag it. Use when the user asks to release, cut a version, bump the version, tag, or squash work onto main. Not for closing a single roadmap item: use ship-item for that.
---

# Release

`main` holds one commit per release, tagged with an annotated tag `vX.Y.Z` whose message is `Version X.Y.Z`.
The work commits (`ID: what now works`, see ship-item) are listed in the release commit's body. Nothing is
pushed, tagged or committed to `main` without the user's go-ahead; draft first, then ask.

## 1. What is in it

```sh
git describe --tags --abbrev=0 main                      # the last release, e.g. v0.13.0
git log --reverse --format='%s' <last tag>..<work branch> # the work commits, oldest first
```

Leave out of the list: the version-bump commit's own subject (it repeats the release subject), merge commits,
and fixups of commits in this same release ("fix typo in …"). A review-fix commit stays if it changed
behaviour (`REF-2, PWR-7: Fixes from a review …`). Every line must start with an item ID or `Roadmap:`;
if one doesn't, ask the user which item it belongs to rather than invent one.

## 2. The version

From the list:

- **Minor** (`0.13.0` → `0.14.0`): any new feature a user can see (a line whose item gained a tool, a menu
  entry, a PDK, a design), or a new klayout-magic-pcells pin.
- **Patch** (`0.13.0` → `0.13.1`): fixes, docs, tests and refactors only.
- A major version is the user's decision; never pick it.

Say which lines decided it.

## 3. Set it everywhere

Package version, in all of:

- `grain.xml` `<version>` (the first one, not the one under `<depends>`)
- `python/klayout_tools/__init__.py` and `python/klayout_tools/power/__init__.py` (`__version__`)
- `docs/ROADMAP.md`: "Package version X.Y.Z." under Where things stand
- `.github/ISSUE_TEMPLATE/bug.yml`: the Versions placeholder
- `CHANGELOG.md`: a new `## X.Y.Z (YYYY-MM-DD)` section at the top of the version list (step 3a)

If the klayout-magic-pcells pin changes: `grain.xml` `<depends><version>`, the roadmap's component table,
the manual install line in `README.md`, `KMP_REF` in `.github/workflows/plugins.yml`, the bug form placeholder.
`scripts/install.sh` reads the pin from `grain.xml` by itself. The `--ref vX.Y.Z` examples in `README.md`
and `scripts/install.sh` are examples; leave them.

Then:

```sh
python3 .claude/skills/release/check_versions.py --expect X.Y.Z [--kmp A.B.C]
```

Exit 0 means every place agrees. If a new place starts holding a version, add it to the script.

## 3a. The changelog entry

`CHANGELOG.md` says what each version added, for users. Under `## X.Y.Z (YYYY-MM-DD)` (the release date),
one `- ` bullet per thing a user notices, newest version first:

- What now works, in plain words; a new tool's name in bold. Not how it was built, not test results.
- The item ID in parentheses (`(RTE-10, first phase)`, `(TPO-7)`), and a link to its guide section or the README
  where there is one: link text `guide`, target `docs/guide/routing.md#drag-segment` (relative to the
  repository root, as the 0.13.0 entry has it).
- A fix says what works now ("Drag Segment picks wires on layers that are not in the layer list"), not what was
  wrong in the code.
- A new klayout-magic-pcells pin gets its own bullet ("Depends on klayout-magic-pcells 0.6.5.").
- Same public-docs style as the guides (no "we", no dev-log framing). The changelog's top part, which points
  at the roadmap for status, stays as it is.

Also bring the roadmap's "Where things stand" table up to date if a feature changed what an area lists.

## 4. Check before committing

- `python3 .claude/skills/ship-item/effort_sum.py --check`: the Effort table matches the rows.
- The `test-runner` agent: `scripts/check.sh full` in the background (about 25 minutes).
- The `verify-design` skill on every design (`tools/verify/audit.py --strict` must pass, and the
  `designs/README.md` table must be current: `audit.py --check`).
- With a new klayout-magic-pcells pin: `$KMP_REPO` checked out at that tag before running any of these.

Report the results with the skip counts. A failure stops the release; don't commit around it.

## 5. The commit and the tag

Squash the work branch onto main (preferred). If the work already reached main through a merged pull request
(allowed when squashing wasn't practical, CLAUDE.md "Commits"), there is nothing to squash: make the version
commit on main, and list the merged work commits as its `- ` bullets.

```sh
git checkout main
git merge --squash <work branch>
```

Message:

```
Version 0.14.0: <short list of what ships, item IDs in parentheses where they help>

- RTE-10: Drag a run of a routed wire sideways, its neighbours stretching
- TPO-7: Install both packages with one script until Salt Mine lists them

<trailers>
```

- Subject: `Version X.Y.Z:` and what a user gets, in plain words, lower case after the colon, at most
  ~90 characters. Name the one or two items that matter most.
- Body, when the release squashes several work commits: one `- ` bullet per work commit from step 1, in
  order, subject only (as in 0.11.4, 0.12.0, 0.13.0).
- Body, when the release is one change made straight on main (as 0.13.1 was): paragraphs like a work
  commit's body: what changed and why, per item ID, then a `Checked:` paragraph naming the tests run, their
  results and skips.
- Trailers: a `Co-authored-by:` line for each person who co-wrote the work (earlier releases carry them;
  `git log -3 --format='%(trailers:only)' main` shows them), then the attribution line the session's
  instructions give.

After the user approves the commit, tag it: `git tag -a vX.Y.Z -m "Version X.Y.Z"`. Pushing `main` and
the tag is a separate question to the user.
