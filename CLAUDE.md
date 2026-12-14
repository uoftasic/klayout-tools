# klayout-tools

A schematic-driven custom IC layout flow on KLayout for the open PDKs (sky130A, gf180mcuD; IHP later). It depends on
klayout-magic-pcells (device PCells drawn by Magic; `grain.xml` pins its version). Start with `README.md` for
what each tool does and `docs/ROADMAP.md` for what is planned.

## Layout of the repo

- `python/klayout_tools/<pkg>`: `schematic` (xschem import, connectivity, ECO, constraints), `route` (Route
  tool, maze router, Move with routing), `verify` (live DRC, signoff, LVS, kpex, tapeout GDS), `matching`
  (CC_ARRAY), `gen` (GUARD_RING, VIA_STACK, METAL_MESH), `power` (PWR_FINGER, HW_FET, Ron/EM/IR, ERC),
  `rtl` (Verilog blocks hardened with LibreLane), `sim`, `workbench` (menus, sidebar), `core` (shared PDK
  lookup, overlay layers, action IDs, sidecar I/O), `pdk` (one rule table per PDK, used by everything).
- `pymacros/klayout_tools.lym` registers the libraries and menus in KLayout.
- `designs/<name>/<pdk>/`: reference designs (ota5t, ota5t_cc, ota_miller, bandgap, buck, rtl_box, hier_inv…),
  each DRC-clean and LVS-matched in both engines. Treat them as regression fixtures: a change that breaks
  one is a bug, not a reason to edit the design.
- `tests/<suite>/` mirrors the packages; `tests/gui` drives KLayout under Xvfb; `tests/verify/run.py` is signoff.
- `tools/`: one-off scripts (screenshots, benchmarks, comparisons). `scripts/`: test runners and setup.
- `docs/guide` (what exists, present tense), `docs/design` (designs for planned items), `docs/reference`
  (rule table, upstream findings), `docs/archive` (finished plans).

## Rules that are easy to miss

- **Rules come from the rule table** (`klayout_tools.pdk`), never hard-coded widths/spacings. Anything that
  draws geometry must be legal against it for both sky130A and gf180mcuD unless the feature is sky130A-only
  (PWR_FINGER, HW_FET, RTL blocks).
- **Overlay layers and property keys live in `core`.** Don't invent new layer numbers or keys locally.
- **Menu items are built from action IDs in `core`**; add an action there, not a raw menu entry.
- **Imports run one way:** `core ← pdk ← schematic ← route, gen, verify, power, matching, rtl, sim ← workbench`.
  `schematic` never imports `route`, `gen` or the others, not even inside a function. Shared data goes down
  (`pdk`, `core.props`); code that needs a higher package is reached through `schematic.extensions` (register it
  in the provider and name it in `PROVIDERS`). `tests.core.test_imports` (fast tier) checks this.
- **Edits made in the GUI are one undo step** each (a move, an array, a room copy); keep it that way.

## Roadmap and docs conventions (checked by `tests/docs`)

- `docs/ROADMAP.md` is the only plan and the only place status is recorded. Every item has a stable ID
  (`RTE-3`, `MAT-2`, `PWR-5`, `RTL-7`, `DOC-1`, `S-n` for investigations).
- When an item ships, in the **same commit**: move its user-facing text into a guide, mark its row *Done*,
  update the effort table, and move its design doc to `docs/archive/` (or delete it).
- Every design doc names its roadmap items in its first lines and is cited from the roadmap.
- Relative links in Markdown must resolve.
- Session notes go in commit messages, not in `docs/`.
- The docs are public. No project history or dev-log stamps ("decided Nov 29", "done Dec 2"), no first person
  ("our router", "we"), no internal framing (pace, who builds it, private plans). Keep a date only where it pins a
  measurement or a source review, next to the tool version or commit.
- Things that pass tests but need a person in KLayout go in `TO_TEST.md`, with leads if something is broken.

## The xschem contract (`docs/contracts/xschem/`)

xschem-tools (a Tcl add-on for xschem, `/foss/designs/xschem-tools`, its own repo and sessions) and this repo
share only `docs/contracts/xschem/`: the cross-probe messages, the sim config and SIMCMD block, testbench
symbols, environment, and fixtures. This copy is the only editable one; xschem-tools vendors it read-only in
`contract/`. To change it:

1. Edit it here, on a work branch, before any code on either side depends on the change.
2. Bump `VERSION` (major = breaking, minor = additive, patch = wording/fixtures) and add a changelog entry in
   its `README.md`.
3. `tests/docs/test_contract_xschem.py` (fast tier) and `tests/schematic/test_xschem_contract.py` pass, plus the
   suites of any code changed. Commit subject: `Contract xschem X.Y.Z: <what changed>`.
4. `rm -rf /foss/designs/xschem-tools/contract && cp -a docs/contracts/xschem /foss/designs/xschem-tools/contract`,
   then xschem-tools' `scripts/check-contract.sh` and its tests pass; commit there separately (`git -C /foss/designs/xschem-tools`).

Code here that implements a part marked *Proposed* in the contract removes that mark in the same commit.

## Commits

- **Work commits** (on a work branch): the subject starts with the item ID and says what now works, in plain
  words: `RTL-7: Compare standard-cell library fit on the same room`. Roadmap-only commits start `Roadmap:`.
  The body says what was done and how it was checked (e.g. "Clean in KLayout and Magic DRC, netgen LVS
  matches"). Docs and prose: plain, concrete sentences; no marketing words. The `ship-item` skill covers this.
- **How work reaches `main`:** preferably as a release commit (below), squashed from the work branch. When
  that isn't practical (a pull request someone else merges, work another repository already depends on), a
  pull request merged with a merge commit is allowed. Its work commits then sit on `main` as they are; the
  history is to be cleaned up later, so keep their subjects in the format above.
- **Release commits** (preferred on `main`): the work squashed into one commit,
  `Version X.Y.Z: <what ships>`, the work commits' subjects as `- ` bullets in the body, and an annotated tag
  `vX.Y.Z` ("Version X.Y.Z"). Minor version for a new user-visible feature or a new klayout-magic-pcells pin;
  patch for fixes only. Each release adds a `CHANGELOG.md` entry. The version is written in several places
  (`grain.xml`, both `__version__`, the roadmap, the bug form, the changelog); the `release` skill sets them and `.claude/skills/release/check_versions.py` checks they agree.

## Tests

The tests need the iic-osic-tools container (KLayout, Magic, netgen, xschem, the PDKs) and a
klayout-magic-pcells checkout (`$KMP_REPO`, else `../klayout-magic-pcells`). Inside the container, run
`scripts/check.sh` directly; from a host with Docker, `scripts/test_in_docker.sh [fast|full|<suite>...]` runs them
in the pinned image from a clean clone (TESTING.md), or run them through `in_image.sh`:

```sh
KMP_REPO=/path/to/klayout-magic-pcells scripts/in_image.sh 'scripts/check.sh'                  # fast tier, ~40 s
KMP_REPO=/path/to/klayout-magic-pcells scripts/in_image.sh 'scripts/check.sh schematic route'  # named suites
KMP_REPO=/path/to/klayout-magic-pcells scripts/in_image.sh 'scripts/check.sh full'             # ~25 min
```

- `scripts/check.sh` sets `PDK=sky130A`; the container defaults to IHP, which the tests don't use.
- **A pass can hide skips.** Read the skip counts: GUI, Magic, xschem and PDK tests skip when their tool is
  missing. Say which tests were skipped when reporting a result.
- Run the fast tier after every change, plus the suites for the packages you touched. Run `full` (in the
  background) before calling a routing, matching, power or verify change done.
- Use the `test-runner` subagent to run suites and summarize, so long logs stay out of the main context.
- A new feature gets a test in the matching suite; GUI behaviour gets a `tests/gui` case when it can.
