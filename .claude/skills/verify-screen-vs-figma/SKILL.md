---
name: verify-screen-vs-figma
version: 1
description: >
  Prove an implemented screen matches its Figma design, for a project whose
  screens are built from a Figma file: the Figma-to-code correspondence map,
  zero-tolerance extent comparison, per-element isolation images, the
  scale-invariance pass that no check at the design width can make, the
  controls without which no number is believed, the coverage census every run
  prints, and the pixel and flat-blue routes with the blind region each one has
  measured. Describes the install's correspondence kit and pixel kit by their
  contract (modes, exits, controls); the install's CONTEXT.md names where they
  live. Load whenever comparing a screen or a single control against its Figma
  design - "does it match the design", a pixel diff, a geometry audit, a check
  after a designer updated a frame - and before trusting ANY
  screen-versus-design gate. Also owns the rule that an id already written
  down can be WRONG and is re-resolved by NAME and BOX, never by remapping the
  recorded one: an oracle whose identifiers are wrong while its measurements
  are right reds nothing at all, because every number the kit compares comes
  out of that oracle and the measurements therefore vouch for the identifiers.
requires_install: false
---

# Verify a screen against its Figma reference

**Scope.** A project whose screens are built from a Figma design file, with an
agent reaching Figma through the hosted MCP connector (`/figma-workspace`) and
staging design work through `/ui-design`. The instruments below measure the
screen as a browser renders it (a web build of the app), with a device arm for
the classes a browser draws differently from a phone. They are described for
React Native and React Native Web, under those names (a `testID`,
`react-native-svg`); the method carries over to a similar component framework
under that framework's own names.

This skill exists because a screen-versus-design gate can report a clean,
sub-pixel score on a screen whose element positions are visibly wrong.
Everything below is the answer to *how is that possible, and what instrument
catches it* - and every part of it rests on a measurement, not on an argument.

The method is here; the install's worked instance, a screen verified end to end
with its oracle, map and rationale, is named in the install's `CONTEXT.md`,
section "The worked instance". Read section 0 before you read anything else.

**This skill is the method's SINGLE home.** A document in the install that
describes screen verification points here and holds no method of its own; the
oracle directory (`paths.oracle_dir`) holds each instance's oracle, map and
evidence. **A second copy of this method is a bug, not a convenience**: the copy
that gets updated and the copy that doesn't is how a corrected rule comes back
wrong, and a stale copy that keeps a retired framing is how a rule gets deleted
for a reason that no longer holds.

**Load first:** `/figma-screen-reference` (how the Figma side is extracted, and
the frame-resolution rules), `/figma-workspace` (how the agent reaches Figma),
`/ui-design` (sections 4, 5 and 7) with `/software-development` section 4 (the
check rules this kit applies), and the install's UI evidence gate (the viewport
set and the screenshot rule).

**The instruments are the install's own.** This skill describes two of them,
the **correspondence kit** (the install's CLI that measures, compares and
couples) and the **pixel kit** (the install's capture-and-diff harness), by
their contract under *The kit*, which also says what an install without one
does. Read every "the kit does X" below as that contract: what any instrument
used in that role does. Where they live, how they are invoked, and the
install's UI evidence gate are named in the install's `CONTEXT.md`, section
"The kit: this install's tools by role". Three tools the kits read are not
theirs but `/figma-screen-reference`'s artifact toolchain, called here by that
skill's role names (*The pixel kit* says which, and where they are stated).

**Every install-specific value below is a key in `config.json`, and the local
human layer is `CONTEXT.md`, both in the skill's install context (`fleet where
verify-screen-vs-figma`).** The keys this document refers to by name:

| Key | What it is |
|---|---|
| `figma.file_key` | the one design file this kit reads and writes |
| `figma.pages.current` | the page mirroring what is shipped on the landing branch. **The only page this kit verifies against** |
| `figma.pages.incoming` | the page where new designs land and move freely. **Never verified against** |
| `figma.pages.scratchpad` | the page every tooling write goes to |
| `repo.landing_branch` | the branch finished work merges into |
| `paths.oracle_dir` | directory, relative to the install root, holding each screen's committed oracle, map and rationale |
| `paths.screen_configs_dir` | directory, relative to the install root, holding the per-screen correspondence configs |
| `paths.dependency_root` | directory, relative to the install root, whose `node_modules` the kits' runtime dependencies resolve from |
| `paths.frame_registry` | path, relative to the install root, of the ONE record of design-file node ids, in two tables. **`screens`** holds a `<screen>/<state>` row per state frame, mapping it to the node id of the frame currently truth for it; a FREEZE writes it (`/figma-screen-reference`, "The two-phase FREEZE", phase 1 step 3a, says what a row carries). **`nodes`** holds a node row per exported asset, recording the asset's design-file provenance, keyed by the asset's repository path (with `#<symbol>` appended for an asset transcribed into a source file); `/figma-implement-screen`, "Assets", writes and cites it, and the install's registry convention may give that table further row forms. An oracle names its `screens` row in its own `frameKey`, and the kit's loader REFUSES a config whose oracle disagrees - a freeze re-issues every copied frame's id, and nothing else in this kit can see an oracle still describing a frame that is gone, because every number it compares comes out of that oracle |

`figma.file_key` and the three `figma.pages.*` keys restate
`/figma-screen-reference`'s keys of the same names, which own them: a change is
made there first and copied here.

**The page keys are SEMANTIC on purpose, and that is a trap's remedy rather
than a naming preference.** A page NAME moves between nodes (section 6), so a
reader who knows only the name cannot tell which board they are on. `current`
and `incoming` say which is which without the id and without the name; the id
lives only in `config.json`.

---

## EVERY ARTIFACT THIS SKILL GENERATES GOES TO `/tmp`. ITS MEASUREMENTS ARE NEVER COMMITTED.

Per-element renders (all four versions), crops, diff maps, captures, geometry
JSON, `comparison.json`, scale-sweep datasets, capture packs - **all of it is
regenerable output.** The **generator** is what earns a place in the repository,
and the generator is what is committed. (`correspondence.json` is the one
script-written file with a committed copy: it is identity rather than
measurement; see the exceptions table below, and do not read this paragraph as
covering it.)

**Where the install has the kit, it enforces this in code, not in this
paragraph**: its output root defaults under `/tmp`, and its output guard
**refuses** any `--out` resolving inside **any git working tree**, with no
override flag, because this failure mode only needs the door open once. Without
the kit nothing enforces it, so check `git status` after every run. A second
line of defence belongs in the repository's ignore rules, for artifacts moved
by hand. *A skill whose prose
says "write to `/tmp`" while its scripts accept a repo path will have artifacts
committed by the first person who runs it without reading.*

**The guard's "inside a repository" test has TWO arms, and neither implies the
other.** The first compares against the kit's own checkout root, derived from
the script's own location, so it names only the checkout the script was loaded
from: where every agent works in a worktree of its own, a root-only test accepts
the main checkout and every sibling worktree, and fills a stranger's
`git status` with artifacts attributable to nobody. So the guard also walks up
for a `.git` entry. **But that walk is not a superset: strip the VCS metadata
(`git archive`, a Docker `COPY`, `npm pack`, a vendored copy) and the kit's own
checkout stops being recognised.** Replacing the root test with the `.git` walk
silently loses that protection, so **keep both arms.** Separately,
`path.resolve` is lexical, so the check resolves through symlinks: without that,
an `--out` link sitting outside the repository but pointing inside is accepted
while every write follows it straight through.

**Where the kit has this guard, its selftest probes all three, and its fixtures
are built to FAIL.** A
probe that is a plain absolute path under the current checkout catches none of
them: that is the one case a lexical guard already handles. **And a no-`.git`
probe using the real checkout root is decorative**: that root has a `.git`, so
the working-tree walk refuses it anyway and the probe passes identically with
the fix reverted. The probe therefore builds a genuine second checkout (the
guard module's directory chain plus a `package.json`, under a `.git`-less
temporary directory) so its own root is the fake root and only the lexical arm
can refuse it. Each probe is verified by reverting the corresponding arm and
confirming the selftest exits 1 naming that hole. **If you change this guard,
re-run that revert check: a probe that cannot fail is worse than no probe,
because it reports GREEN.**

**What it costs when it fires:** generated images that reach a branch's history
leave it only by a full history rewrite. A delete commit does not do it (the
blobs stay reachable from the earlier commits forever), and there is exactly one
moment when the rewrite is cheap: before the branch is shared.

**Three exceptions, and they are INPUTS or IDENTITY, never measurement output:**

| Committed | Why it is not output |
|---|---|
| `<paths.screen_configs_dir>/<screen>-correspondence.js`: **the map's source** | Hand-authored while the screen is built and the correspondence is still fresh in the implementer's head. It is the input every future run depends on; in `/tmp` it dies on the next reboot and the screen loses its map |
| `<paths.oracle_dir>/<screen>/figma-truth-*.json`: **the oracle** | Extracted from Figma by hand. An oracle that cannot be re-run is indistinguishable from one that never worked (see *"What a gate needs in order to remain auditable"* under **The kit**) |
| `<paths.oracle_dir>/<screen>/correspondence.json`: **the resolved map** | **Identity, not numbers.** It records how each Figma node was resolved to an app element (testID, aria-label, tag, full DOM path, resolving rule and confidence), so the binding can be re-executed and re-reviewed without re-deriving it. A code change moves the numbers in `comparison.json` and leaves this file alone, which is what makes a diff of the map meaningful. Where the repository's ignore rules cover the oracle directory, they re-admit this path by name (the install's `CONTEXT.md`, "Repository paths", names them); hand-checked before it is committed |

**The guard and this exception are not in conflict, and the mechanism has to be
stated or the exception is unusable.** The output guard refuses a repository
`--out`, so a run always writes `correspondence.json` under `/tmp`; the committed
copy is placed there **by hand, after a human has read it**, which is exactly
the review step the exception exists for. The guard blocks a *script* from
writing into the repository: it was never meant to block a person from
committing a reviewed file. Where the ignore rules cover the oracle directory,
they must re-admit this one path by name, or that copy is silently ignored on
arrival.

The first two are not written by the scripts at all. `correspondence.json`
**is** script-written, and is the one generated file whose committed copy is
reviewed rather than regenerated, so when a run overwrites it, **read the diff,
do not commit it blind.**

**Working output goes to one directory per screen under `/tmp`**: renders,
captures, diffs, the measurement and ratio JSON, the element images. The kit's
default directory is named in the install's `CONTEXT.md`, section "The kit:
this install's tools by role", and a run by hand uses the same one. Naming the
location matters: a reader who does not know where a run's artifacts land
invents a location, and the location people invent is inside the repository.

### The general rule: the SOURCE is the artifact

**The rule is broader than this kit: one-time-consumable artifacts do not
occupy the repository, to be checked out by every agent on every task.** All the
intermediates of these scripts live in `/tmp`; the real artifact is the source
code, and that is what stays.

**The test, and it is one question:** *can this file be regenerated by running
committed code?* If yes, it does not belong in the repository, no matter how
interesting the numbers are, how carefully they were reviewed, or how much work
the run cost. Commit the **generator**; let the output live and die in `/tmp`.

The cost being removed is the **per-checkout** one. A committed run artifact is
not paid once by its author: it is paid by every clone, every worktree and every
agent on every unrelated task, forever, for a file none of them will open. That
is the asymmetry that makes "it's only 100 KB" wrong.

**The exceptions in the table above are exceptions because they are INPUTS,
not because they are valuable.** An input fails the test at its second clause:
the oracle and the map are *not* regenerable by running committed code (the
oracle comes out of Figma by hand, the map out of the implementer's head while
the screen is fresh) and in `/tmp` they would die at the next reboot, taking the
screen's only binding with them. Value is not the criterion; **re-derivability
is**. A beautiful measurement is still output. Do not extend the list by
analogy: an entry earns its place only by being something a future run *reads*.

**AND `.gitignore` BINDS ONLY WHAT IS UNTRACKED, so a tracked artifact
silently shadows the rules meant to catch it.** While a measurement file sits
in the index the ignore rules are inert for exactly the path that has already
gone wrong: a re-run overwriting it appears as a *modification to commit*, not
as ignored output. Re-derive rather than trusting this paragraph - it should
print **nothing**:
`git ls-files '<paths.oracle_dir>/*' | git check-ignore --stdin --no-index`.
A path reappearing there means a tracked file is shadowing the rules again; the
fix is to delete it, not to widen the exception list.

**This is also why section 10's census must be PRINTED rather than written to
a report.** If nothing generated is committed, **the only place a caveat can
reliably reach a reader is the run itself.** A caveat in a document nobody
reopens has already failed.

**THE FALSIFIABILITY PROOF TRAVELS INSIDE THE ARTIFACT - this is a different
rule from the one above and does not contradict it.** The census is a caveat
about *this* run and belongs in *this* run's stdout. The proof that the
instrument **can go red at all** is a property of the instrument, and **a
perturbation result that lives only in a separate report is one relay away from
being taken on trust, which is how a clean score on a wrong screen survives.**
**A number and its proof of falsifiability must be reachable from the same
place, or only the number travels.**

**How that is satisfied here, and it is NOT by committing a new file.** Every
`comparison.json` carries a `perturbation` field, `null` in a real measurement
as it must be and populated under `--perturb=`, so the proof and the numbers
share one artifact. The instrument's standing ability to go red lives in the
**committed `selftest`** (one case goes red by exactly the injected amount,
another returns INCONCLUSIVE) and the **committed `--perturb=` path**, which
anyone can re-execute at any later date. Without the kit, run the
red-capability control by hand (section 9) and carry its result in the same
report as the numbers it vouches for, never in a separate one.

**NEVER commit a frozen perturbation proof**: a stored run under `--perturb=`
whose numbers stand as the evidence that the instrument can go red. Not for any
screen. A committed proof file is a *photograph of the instrument working once*:
it cannot fail, it goes stale with no signal the moment the instrument changes,
and it keeps reading as authoritative while it does. It is the same defect as an
oracle that cannot be re-run (the thing this whole skill exists to prevent),
merely pointed at the control instead of the gate. **Satisfy this rule with a
re-runnable control, never with a stored artifact:** the kit's `selftest` proves
the red capability on demand, today, against the code as it actually is, and
without the kit the control is re-run by hand, never quoted from a stored file.

---

## 0. Read this first: two clean instruments can be ONE instrument

Two deliberately independent routes, a **layout-box** route and an **ink**
route, can both come back clean on a screen that is wrong. **Their agreement is
not corroboration. Where they share a blind region, they are one instrument
counted twice.**

The correspondence kit's layout-box classifier records and classifies exactly
**five quantities per node**: `rel.x`, `rel.y`, `rel.w`, `rel.h`, `font-size`.
Not recorded, or recorded and never classified: `border-radius`,
`border-width`, `letter-spacing`, SVG `stroke-width`, SVG path and viewBox
coordinates, `gap`, per-side `padding`, `outline-width`, `line-height`,
`font-weight`, `color`, `background-color`; `box-shadow` survives only as a
boolean.

The ink route's cluster gate is blind to **border-radius, SVG geometry,
font-weight and sub-pixel colour** (*Known blindness register: the ink/cluster
route*, near the end of this file). **Those are four of the same classes.**

**And `color` stays in the shared region when a pixelmatch route joins them**:
every pixelmatch check, the 0-pixel bars included, is blind to a text colour
inside a measured band, and on small text the ratio arm and hotspot scan
dilute one outside it below their bars
(*Known blindness register: the pixelmatch routes (text colour)*). The geometry
audit's colour row reads text colour exactly, on bound nodes only.

> The rule: `/software-development` section 4 "Two checks with a shared blind
> region are one check" and `/ui-design` section 7 "Name the properties a check
> covers and those it does not".

**A raw-px literal in any of those uncovered classes yields exactly the same
`RAW-PX = 0`**: naming the actual output the reader will be looking at, because
"a clean result" is easy to read past.

`RAW-PX = 0` is true, and the classifier *earns* it by **refusing rather than
guessing** when the two hypotheses sit closer together than its noise floor. But
it is a statement about **five quantities on the joined elements at one
width**: four extents on each, plus `font-size` on the text-bearing ones only.

---

## 1. The correspondence map is a DEVELOPMENT artifact

A **correspondence map** pairs every Figma node with the code element that
renders it. It is **authored when the screen is built**, committed beside the
screen's other design-reference artifacts, and never reconstructed per run -
and never in `/tmp`, which clears.

Correspondence is knowledge that lives in the implementer's head and nowhere
else. A map rebuilt after the fact from Figma metadata and a DOM walk is most of
the verification work, and it can still leave pairs that cannot be resolved. **So
building or reskinning a screen includes writing its correspondence config**
(part of building it, `/ui-design` section 5), alongside the reference tree and
the reference PNGs.

### Matching order - and it is not negotiable

Position is the property under test. Matching by position **assumes the
answer**: a grossly misplaced element nearest-neighbours onto the wrong node and
then reports a **clean pass**, which is **worse than reporting nothing**: a
refusal sends someone to look, a false zero sends them away.

**Record which rule resolved each pair, and its confidence**, per pair, in the
map. A correspondence whose provenance is not recorded cannot be reviewed, only
believed.

| # | Rule | Basis | Confidence |
|---|---|---|---|
| - | `anchor-stated` | the two roots, asserted as the coordinate system | anchor |
| 1 | `caption-exact` / `caption-ordinal` | exact static caption wording - **immune to position error by construction** | high |
| 2 | `structure-size` | matched-parent subtree + dimensions + document-order window | medium-high |
| 3 | `position` | **LAST**, always low confidence, **always** `needs-human-confirmation` | low |

Rule 2 is where **data-driven text** lands: Figma's sample copy differs from the
app's fixture *by design*, so those must **not** be matched on text even though
they are text.

**Two constraints do the real work.**

- **Monotonic document order.** Both sides are pre-order DFS sequences of a
  tree, so a structure-preserving correspondence must be monotonically
  increasing in both. Without it, a node pairs with whatever happens to sit
  nearest - a system bar with a sub-path inside an icon - and prints a confident
  four-number delta; with it, the position-resolved pairs can fall sharply. Do not
  remove it to "resolve more pairs": it resolves *fewer*, and the pairs it
  refuses are the ones that were wrong.
- **A refusal radius.** Beyond a fixed distance a nearest neighbour is not a
  correspondence, it is the closest thing left in the pool. Those become
  `UNMATCHED` and are enumerated. Accepting them manufactures a four-number
  delta out of an absence.

**Position cannot resolve a dense frame at all.** In a dense frame most visible
nodes have a rival inside the refusal radius, and some pairs sit at exactly
0.0 px apart. A misplacement smaller than the gap to its rival **re-pairs onto
the rival and reports a *small* delta - the quiet pass.** A tight distance is
evidence of ambiguity, not of correctness, so the flag is unconditional. When a
frame has several nodes at one origin, the tiebreak must be **non-geometric**
(child-set correspondence, `data-testid` lineage) - a geometric tiebreak is
guessing with extra steps - and it must be **ENFORCED, not preferred**: a
preference silently degrades to position on exactly the frames where position
cannot work.

**An ambiguity is a property of the FRAME being measured, and how a pair stops
being ambiguous is the point rather than the resolution.** Where several Figma
nodes begin at one origin, no positional or size-based rule can separate them,
and a pair bound across them at 0.0 px reports a delta that **measures the
mispairing, not the screen**: record it as deliberately unresolved in the map's
rationale rather than silently repairing it. Re-truthing the oracle against the
frame the frame registry (`paths.frame_registry`) names can make the same node
pair by `structure-size`, with nothing in the tiebreak changed and nothing
tuned: a different frame does not have the ambiguity. **Do not read that as the
position rule being fixed** - it is still LAST, still low-confidence, and still
`needs-human-confirmation`, because the next dense frame reproduces the original
case exactly.

**Cite a contested pair by the FIGMA NODE, never by row number**: a row number
moves when the map re-resolves an earlier pair, so it silently points at a
different pair. **"By the node" takes the form its reader can use:** inside
`correspondence.json` and any machine input, the node **id**; inside a
rationale's prose and anything else a person reads, the frame **name rendered as
a Figma link**, with the id doing its work inside the URL
(`/figma-screen-reference`, "The counterpart: node ids are for RESOLUTION.
Names and links are for HUMANS."). Either one is anchored to the node; a row
number is anchored to nothing.

**The map is committed and is separate from the measurement.** Identity lives in
`correspondence.json`, numbers live in `comparison.json`. A code change moves the
numbers and leaves the map alone, which is what makes a diff of the map
meaningful.

---

## 2. Element isolation: one element per image, four versions

Per matched element: **(1)** Figma outlined, **(2)** code outlined, **(3)**
Figma as an opaque rectangle, **(4)** code as an opaque rectangle.

**BOTH SIDES USE THE SAME CROP WINDOW**, computed from the Figma box plus a
fixed margin, with the app side using the app's own anchor origin and the
measured divergence offset. **Cropping each side tight to its own box centres
both elements in their frames and makes displacement invisible: the pictures
agree no matter what the numbers say.**

**The images are NOT committed, and no `element<N>_<V>.png` should ever be
added to a screen's directory.** They are regenerable output, not evidence: the
durable half is the **instrument**, which is committed and which re-renders the
whole set from one run's captures. Two reasons, and both are rules rather than
preferences. Binary artifacts do not belong in the repository: once in a
branch's history they leave it only by a history rewrite. And a committed image
set **rots without any signal**: nothing forces it to regenerate when the
screen, the map or the Figma frame moves, so a stale picture outlives the
measurement it illustrated while still looking authoritative, the same failure
mode as a gate whose oracle cannot be re-run.

Regenerate and read them locally; the kit's renderer writes under `/tmp` and
refuses a repo path outright, and images made by hand go under `/tmp` too.

---

## 3. Verdict on EXTENTS, not on a pixel ratio. Zero tolerance.

Render the isolated rectangle, extract its bounding box, **compare integers in
physical px**. Ratios on fractional geometry sit at 99.x% for correct elements
and give nothing to threshold on.

**A pixel ratio whose negative control scores like the state under test has
already said it cannot separate drift from noise.** A whole-state mismatch ratio
can score a **negative control** (a deliberately wrong state pair) within a
tenth of a point of the state under test. A picture that looks damning and a
picture that looks fine are then the same picture at that resolution: **the
harness has declared the image unable to separate real drift from content
noise, and quoting the number anyway overrides it.** An instrument that reports
its own inadequacy and is overridden is worse than one that never reported it,
because the override is now on the record as a judgement.

**This is a statement about GEOMETRY, not a retirement of the pixel gate.**
The pixel ratio keeps its own acceptance criterion (*UI-only non-AA mismatch
< 0.5 % **and** no coherent displacement > 1.5 CSS px*) because it is measuring a
different property space, one where no exact answer exists to compare integers
against. See **"The acceptance criterion"** under *The pixel routes that still
earn their place*, which sets out the two instruments' division of labour.
Reading this section as "pixel ratios are dead" deletes that criterion.

**Rounding rule, stated so it cannot drift:**
`physical = sign(v) * round(|v| * dsf)`, half **away from zero**. `Math.round`
rounds half *up*, which would put a systematic +1 bias on negative deltas and
make leftward drift read smaller than identical rightward drift.

### Verdict vocabulary: LABELS, never suppressions

All four deltas print for **every** row, in physical px **at dsf 2** **and** raw
fractional CSS px beside them, so a 0.4 px near-miss is visible rather than
buried by rounding. (Naming the dsf matters: "2 physical px" and "1 CSS px" are
the same number here and different numbers anywhere else.)

| Label | Meaning |
|---|---|
| `MATCH` | exactly `0,0,0,0` |
| `DRIFT` | non-zero and unexplained - **the finding** |
| `OFFSET-EXPECTED` | below a declared divergence; the **measured** offset was applied (section 7) |
| `HUG` | hug-content on the Figma side; extents advisory but printed. **Per axis** |
| `COPY-DIFFERS` | matched TEXT pair whose strings differ - twin the fixture, don't read past it |
| `WRAP-HEIGHT` | width agrees, height does not: a fixed-width wrapping box is a hug in the *vertical* axis |
| `FIGMA-FIXED-TEXT-BOX` | `textAutoResize: NONE`: the height is **frozen at a value that does not match the frame's own ink**, which is what distinguishes it from `HUG`. **No fixture change can close it.** Read "arbitrary" as a property of the FRAME YOU ARE MEASURING, not of the design: a frozen height can be exactly a whole number of line boxes at the component MASTER's type, and look arbitrary only because the live instances override the type and inherit the box unchanged. And the label is not an instruction: see below the table |
| `FIGMA-STALE-*` | the frame is the stale side by ruling |
| `CLIPPED` | clipped by scroll in the app, fully drawn in Figma |
| `APP-ONLY` / `FIGMA-ONLY` | present on one side only: **a finding in its own right, never a 0 % match** |
| `UNMATCHED` | no correspondence established; enumerated, never dropped |
| `UNRESOLVABLE` | measurable but not classifiable at this width. **Never folded into a pass** |
| `SVG-INHERITED` | structural argument carrying the parent `<svg>`'s **measured** verdict (section 5) |
| `SOURCE-READ` | settled by reading the authored value. A different kind of evidence - label it as such |

**`FIGMA-FIXED-TEXT-BOX` SAYS WHAT THE PAIR IS, NEVER WHAT TO DO ABOUT IT, AND
THE REMEDY GOES BOTH WAYS.** Read as a general ruling that the app should not
follow the frozen box, the label is wrong half the time. **The test is whether
the frozen height MOVES DRAWN INK, not whether the box is frozen:**

- **Do not follow it** where the box places nothing: a frozen body box that is
  the LAST child of a top-packed column. Honouring it buys a green number and
  costs a real displacement.
- **Follow it** where the box places things: a title that is a sibling in a
  CENTRE-aligned column, where the box height sets where the title's ink AND the
  element below it are drawn, and the frame's own positions are unreachable at
  any other value.

**AND FOLLOWING IT DOES NOT CLEAR THE LABEL.** Where the app draws the frozen
box on a WRAPPER and lets the text hug inside it (the shape that works on a
renderer where a height on the text element itself clips a wrapped line), the
frame has no node for that wrapper, so `caption-exact` still binds the frame's
frozen TEXT node to the app's INK node and the row still reports a `dh` under
this label, with the wrapper reported `APP-ONLY`. The `dy` closes; the `dh` is
the PAIRING, not the screen. A geometry gate that can address the wrapper by
test id reads the same screen green. **Two instruments, two property spaces - do
not read this label's survival as the fix not having landed, and do not collapse
the wrapper back to close it.**

**`CLIPPED`, `OFFSET-EXPECTED` and the one-side-only verdicts DO NOT READ AS
"WRONG".** A one-side-only element is never a 0 % match.

**The governing rule:** nothing is ever suppressed. A node legitimately expected
to differ gets a **label**, never a dropped assertion. **A node that cannot be
measured is a FINDING, not an absence.** Every run publishes
`considered / kept / dropped` with the rule that fired, and
`matched / unmatched / one-side-only`.

---

## 4. `du` - and this is why every previous gate was blind

This text writes the install's scale function as `du` (design units): the ONE
function every authored dimension passes through, whose real name
`/figma-implement-screen`'s `naming.scale_fn` holds. It multiplies a design
number by `factor(width) = min(cap, width / W0)`, where `W0` is the design
width (`/figma-implement-screen`'s `design.frame_width`) and `cap` is the
largest factor the scale function allows (unbounded where it has no cap), so
the factor stops growing at the width `cap x W0`. Then **`factor(W0) === 1.0`
and therefore `du(n) === n` at the design width.** This text assumes that
shape: linear in the width up to `cap x W0`. A scale function of any other
shape needs its own `deviceScaleFactor` derivation (section 5) before anything
below that depends on it is used. The install's own definition, with its `W0`
and `cap`, is named in its `CONTEXT.md`, section "The kit: this install's tools
by role".

An instrument that measures only at `W0` is blind here by construction. At that
width **a raw-px literal and a `du()` value are numerically identical**, so no
tolerance, however tight, can separate them. **That is a blindness by
construction, not a tuning problem**: an identifiability problem, where the two
hypotheses predict identical observations.

| Axis | Question | Needs Figma? | Visible where |
|---|---|---|---|
| **Absolute placement** | is the element where the design puts it? | yes | at `W0`, where `du(n) === n` makes the design's numbers directly comparable |
| **Scale invariance** | does it scale like everything else? | no - self-referential | **only away from `W0`** |

Neither subsumes the other. A `du(20)` where the design says `du(24)` scales
perfectly at every width and is wrong at all of them: only the first axis sees
it. A raw-px literal is correct at `W0` and drifts everywhere else: only the
second sees it. **An element that passes one axis and is never shown to the
other is UNEXAMINED.**

---

## 5. Cross-resolution: reuse the install's cross-resolution core, do not reinvent it

**The trick that makes zero tolerance achievable:** set the browser context's
`deviceScaleFactor = 2 x W0 / W`, so `factor(W) x dsf = 2` **exactly** and every
`du` element renders at identical physical px **with no resampling**, at every
width below `cap x W0`, where `factor(W) = W / W0`. Verify it for the
install's `W0` at each width used, over the range of authored values, before
relying on it. The math lives in ONE
module, the install's cross-resolution core, which the cross-resolution gates
share (the install's `CONTEXT.md`, section "The kit: this install's tools by
role", names it and them). **Require it; never copy it.** An inline copy can
sit twice inside a single file, where no cross-file search finds it.

**Gate on CLUSTER SIZE, not aggregate percentage.** A single missed literal can
move a whole-window average by as little as hundredths of a percent; only the
cluster arm catches it.

### Width guidance

**Separation** is the instrument's discriminating power: how far apart the two
hypotheses' predictions sit. A `du` extent scales by `factor(W)`, a raw-px
literal scales by exactly 1.0, so separation = `|1 - factor(W)|`. It is the
quantity that makes *"bigger separation is not automatically a better
instrument"* a measurable claim rather than a slogan. Measure the per-width
census (`PURE-DU` / `MIXED` / `SVG-INHERITED` / `N/A`, balancing to the joined
elements times four extents) at each candidate width, and say which width a
result was taken at; take any coverage claim from a run's own census. The
install's measured widths are in its `CONTEXT.md`, the section whose heading
begins "Width guidance".

- **The primary width is below `W0`** (the narrowest width the install
  supports, say), **inside the regime the install's cross-resolution gates
  already sweep, and needs no product change**: its separation is non-zero, and
  `cap` is *provably inert* there rather than newly disabled. **Prefer the
  measurement with fewer failure modes over the one with the bigger number.**
- **A width near a cap discontinuity is NOT a safe middle.** A container that
  stops growing at its own cap width (a content column,
  `/figma-implement-screen`'s `design.content_column_cap_pt`, which may
  coincide with `cap x W0`) puts a discontinuity in the sweep, and a width
  within a CSS px of it can produce far more **false MIXED rows** at high
  du-share than the primary does, for all its larger separation. Bigger
  separation is not automatically a better instrument. Do not use it.
- **A width beyond `cap x W0` (3 x `W0`, say) is a TIEBREAKER FOR SMALL VALUES
  ONLY**: it resolves extents the primary cannot, and that is the whole of its
  warrant; it is not a better primary. It needs `cap` removed from the scale
  function. That is an **experiment in a worktree, NEVER committed**, and it must
  be **proven reverted by the running bundle**: an in-page `factor` assertion
  going **red -> green -> red** across the experiment, reading exactly `W / W0`
  during it and failing at `cap` after the revert, which is what makes the
  middle number mean anything. An md5, a clean `git status`, and even *"the path
  is absent from every commit on this branch"* are necessary and **not
  sufficient**: every one of them is a claim about **disk**, and none of them
  says what the bundler actually served.

### Two traps, each producing a confident screen-wide FALSE FAILURE

1. **A structural selector under a container's cap.** A container clamped at
   its cap width **centres** at any larger width, inserting a margin a structural
   selector counts as inset, and a canary built on it reads a factor many times
   the true one. **Measure an element's WIDTH, addressed by testid.**
2. **Viewport height must scale with the width.** A layout cap expressed as a
   ratio of the window HEIGHT (a bottom sheet's maximum height, say) is NOT a
   `du()`, so it does not move with the width at all: at 3 x `W0` an unscaled
   phone height clamps the sheet and scrolls it internally, and every element
   below the clamp reports a huge delta. That is exactly why an unscaled height
   corrupts a cross-resolution sweep.

**SVG sub-paths are unitless viewBox coordinates and cannot be raw-px by
construction.** Their rendered size is entirely the nearest ancestor `<svg>`'s,
and viewBox scaling is strictly proportional. Carry the parent's verdict as
`SVG-INHERITED`: **a structural argument, never folded into a measured
`PURE-DU`**. A reader must be able to tell *"measured to scale correctly"* from
*"cannot fail to scale correctly"*; collapsing them reports an inference as an
observation.

---

## 6. Figma: the scratchpad, and the reference source

**Any Figma WRITE goes to the design file (`figma.file_key`), tooling
scratchpad page (`figma.pages.scratchpad`), NEVER a design page** that people
work from. That means not the current page (`figma.pages.current`, which
mirrors what is shipped on the landing branch (`repo.landing_branch`), and is
the page this kit VERIFIES AGAINST), not the incoming page
(`figma.pages.incoming`, where new designs land), and not the drafts page
(`/figma-screen-reference`'s `figma.pages.drafts`, which takes design frames
only). Delete your own nodes when done; leave the page itself, which every
verification run shares.

That page exists for **per-element comparison exports** (this kit's primary use
of it) and takes the other two classes of tooling write too (flat-blue frame
duplicates, clone-then-rescale of a single node). All three on one page, so a
stray has exactly one place to be found: `/figma-screen-reference`, "The tooling
scratchpad: THREE classes of write, ONE target". And after any node-creating
operation, sweep **every** design page for strays of your own - the drafts,
incoming and current pages - not just the page you think you are on. The sweep
is `/figma-screen-reference`'s: "`upload_assets` leaves STRAY FRAMES, and it
drops them on the CURRENT page".

**A RETIRED scratchpad target is still WRITABLE, so a stale coordinate returns
a clean receipt for work that reaches nothing.** Retirement is by POLICY, not by
permissions: the old file and node stay readable and writable, the write
succeeds, and nothing anywhere reports that it landed somewhere no reader will
look. The install's `CONTEXT.md` (section "Figma coordinates") names any retired
target so a coordinate found in an old document can be recognised as dead;
`/figma-screen-reference` owns the retirement note.

**Pages are resolved by id, never by name** (`/ui-design` section 4): page names
move between nodes. This is why the two pages carry semantic key names
(`figma.pages.current`, `figma.pages.incoming`) rather than the names they wear
in the Figma UI: a reader must be able to tell which page is which **without**
the id, precisely because the names move.

**This kit always verifies against the current page (`figma.pages.current`),
never against the incoming page (`figma.pages.incoming`).** The current page
mirrors what is shipped on the landing branch (`repo.landing_branch`) and
carries the frames a task FROZE into it at the start of implementation: that
frozen copy is what the code was built from and is the only thing parity can
mean. The incoming page is where new designs land and is free to move at any
time; a mismatch against it is a design that was never frozen across, i.e. new
work, not a verification failure (`/figma-screen-reference`, "The
bug-versus-feature test").

**Counterpart, for the other direction: to a person (a verdict, a finding, an
ask), a frame, page or section is its name as a Figma link, never an id**
(`/ui-design` section 4). Ids stay where they already belong in this kit:
`correspondence.json`, the truth baselines, script constants, the coordinate
tables. The ambiguous-name case is `/ui-design` section 4 too, and the link
template is in `/figma-screen-reference`, "The counterpart: node ids are for
RESOLUTION. Names and links are for HUMANS."

**Overlay, never flatten.** Converting a node to a rectangle **reflows
hug-content nodes**, so preparing the reference would move the thing being
measured. A reference can be prepared with **zero Figma writes**: composite it
locally from one untouched 2x render plus each node's box.

- **`absoluteBoundingBox` is post-transform rendered bounds; raw `x`/`y` is
  pre-transform.** A node with `rotation: 180` keeps its raw x/y at its own
  `clipsContent` parent's opposite corner: naive parent-space math places it a
  whole box right of and below truth, *outside the clip*, i.e. concludes it is
  not drawn.
- **AN ID THAT IS ALREADY WRITTEN DOWN CAN BE WRONG, AND RE-RESOLVING IT IS
  DONE BY NAME *AND* BOX, NEVER BY REMAPPING THE RECORDED ONE.** An oracle can
  cite the wrong node in its per-node ids while **every box on those rows is
  correct**, and then not a single gate reddens: the geometry the kit compares
  comes out of the oracle, and the oracle's numbers are right. **That is the
  worst case this kit has, because the measurements VOUCH FOR the
  identifiers** - a reader checking the pixels finds them exact and concludes
  the citation beside them is exact too. Nothing here can catch it: an id is an
  input, not a measurement, and no arm of this skill measures an input. So when
  a migration or a freeze moves a frame, **re-resolve each node by its NAME and
  its BOX against the live tree** and confirm the pair agrees (a frame's name is
  compared with the in-build mark stripped: the mark is a status, `/ui-design`
  section 2, and its literal is the design map's In-build mark row); do NOT
  apply a per-frame offset to the ids you already hold. A constant offset is the
  seductive form of the error, because it is arithmetically tidy and it
  reproduces the original mistake on every row at once.
- **Resolve frames BY NODE ID, never by name.** A superseded design kept under
  the same layer name produces **no error and no symptom**. Where a frame has
  two children with one name (a compact sheet and a superseded taller design,
  say), state them to an agent with ids and sizes, precisely so a reader can
  tell them apart, which a warning without ids does not allow; put the same
  distinction to a PERSON and it becomes two name-as-links plus the sizes in
  words, per the counterpart rule above: the distinction survives, the form
  changes with the reader. **A recorded id can be dead, and checking takes
  care**: a null lookup on an unloaded page means "not loaded", not "deleted"
  (`/figma-screen-reference`, "Freeze mechanics: proving the write landed"), and
  on the connector's Plugin-API endpoint `loadAllPagesAsync` is unavailable
  (measured 2026-09-12), so load every page by hand and run the walk with a
  positive control that resolves and a negative control that does not. The
  rule ends at the frame registry (`paths.frame_registry`), not at a
  transcription. Layer names repeat within
  one frame (several `Input`, `Vector`, `Text`), and a name can lie: a layer
  whose name says it is hidden by default can be visible and draw.
- **Hidden subtrees carry stale geometry.** Hidden nodes leave auto-layout flow
  and sit where they last flowed (a collapsed disclosure's hidden subtree can
  run far below the bottom of its sheet, `absoluteRenderBounds` null). Count
  them: the count is how much `FIGMA-ONLY` mass a reader should expect and not
  mistake for findings. Never anchor to them; they are `FIGMA-ONLY` by
  construction.
- **Anchor sheet-relative, never frame-relative** for a modal or sheet.
  Frame-anchoring folds the container's own residue into every element, and
  every number becomes somebody else's bug.
- **Three different text quantities.** Figma's `absoluteBoundingBox` on a TEXT
  node is the **text frame**; the browser gives a **line box**; glyph **ink** is
  a third. The leading between them is asymmetric top to bottom, **not constant
  across nodes**, and of the same order of magnitude as the residue being
  hunted. Compare like with like and **say which two quantities each row
  compared**.

---

## 7. A declared divergence is a MEASURED offset, never a crop, never inherited

When the app draws something the design has no node for, that row displaces
every sibling below it: an error-caption row the code draws where the frame's
error state has no node at all, recolouring the field label instead and going
straight from the field to the next control, is one such case.

**Apply a measured offset to the siblings below.** **Never crop**: dropping
those elements, or subtracting a blanket constant and calling the remainder
zero, leaves every element below reporting the same delta with the real one
buried underneath.

**Derive it from the app's own two renders** (the state under test and a control
state in which the divergent row is absent) with **Figma nowhere in the
derivation**. That carries its own control for free: every node **above** the
row must shift by exactly 0, and if any does not, the two renders differ by
something else and the offset is **INCONCLUSIVE**, not applied anyway.

**The control's measured result belongs in the report, not just its
definition**: how many nodes above the row shifted, each by exactly `0.000`, and
how many below shifted, by what uniform amount. Stating only the rule leaves the
reader unable to tell a run whose control fired clean from a run whose control
was never evaluated.

**NEVER INHERIT A CONSTANT FROM A PREVIOUS PACK.** A constant carried from an
earlier pack can be the true offset plus a different quantity (the state's
sheet-height delta, say). The wrong constant is not wrong once: it
**over-corrects every element below the row** by that difference, uniformly, so
the whole table stays plausible while shifting, and it can turn a real defect
into an invisible small one of the opposite sign.

---

## 8. Collapse coupled chains, or the table lies

In a flow layout one misplacement moves everything after it. **Measure the
coupling**: grow one element by 1 CSS px and count the non-descendants that
move. An independent header moves nothing; an element high in a flow column
moves everything below it. **So a single misplacement there surfaces as one red
row per element it carries**, and reporting each as a finding sends someone
chasing ghosts.

**Collapse on the vertical component alone**: **vertical flow propagates only
the vertical component**, so `dy` is the grouping key by mechanism, not by
convenience. Whole-vector grouping can collapse almost nothing: rows that share
one `dy` can each carry a different `dx`/`dw`/`dh`.

**Report each dependent DECOMPOSED, never hidden:**

```
carried  = (0, dy, 0, 0)    attributed to the chain head
residual = (dx, 0, dw, dh)  THIS element's own contribution  <- act on this
```

### Track INDEPENDENT HEADS across a fix, never the raw DRIFT row count

**A raw row count can RISE while the screen gets strictly better**, so it is the
wrong number to quote in a before/after, and quoting it invites someone to
revert a real improvement.

Fixing one element can make a node that was **FIGMA-ONLY** start PAIRING, and a
newly paired node enters the comparison table as a row: raw DRIFT rises while
independent heads fall, and both describe the same strictly-better screen.

Quote all four together, because coverage and correctness move independently:

| Quantity | What its change means |
|---|---|
| **independent heads** | the correctness metric |
| raw DRIFT rows | rises with coverage |
| pairs established | coverage |
| FIGMA-ONLY | falls as nodes start pairing, which is why the rows rose |

The rule: **a change in the raw row count is only readable alongside the change
in pairs.** Rows up + pairs up = better coverage. Rows up + pairs flat = a real
regression.

That is how a table of DRIFT rows becomes a few independent heads plus their
carried consequences, without discarding anything.

**This is a LABEL, not a suppression.** Every dependent still prints all four of
its own numbers. A reader can always expand a chain; a reader can never recover a
dropped row. **Do not "tidy" this into filtering dependents out of the table.**
Residual risk, stated: two independent faults producing the identical `dy` merge
under one head, which is exactly why the dependents stay printed.

---

## 9. Controls: nothing is believed without them

**The population control.** Every run must contain elements reporting exactly
`0,0,0,0`, **derived from the measurement, never pre-selected** from anyone's
reading of a diff image. If none does, the harness is presumed broken (the anchor
first) and **nothing it says about any element counts**: exit `3 = INCONCLUSIVE`,
which is a **third state and never a pass**.

**The reason this control specifically is mandatory: a run that flags
EVERYTHING is indistinguishable from a broken harness without it.** A wrong
anchor produces a full table of confident, uniform, entirely meaningless deltas,
and there is no other signal in the output that separates that from a genuinely
broken screen. **If you delete this control, the failure it catches becomes
undetectable rather than merely unreported.**

**The red-capability control.** Displace one element by a known amount and
confirm the pipeline reports **exactly that and nothing else**; revert and
confirm it returns to zero.

**The negative control is the half people skip.** **Break the thing
deliberately** (pin an element at a raw-px literal, squash a corner radius),
**confirm RED BY NAME**, revert, confirm green. *By name* is load-bearing: a
sweep that goes red on the right run for the wrong reason has proved nothing, so
the verdict label and the element must both be checked, not just the exit code.
A `RAW-PX = 0` is meaningful *only* because pinning one element at a raw literal
flags `RAW-PX` on THAT element, far above the noise floor.

**ASSERT THE STATE BEFORE MEASURING A SINGLE PIXEL, and refuse to write a file
if any precondition fails.** A run that drives the wrong state (an **expanded**
sheet against a **compact** frame) produces numbers that are all meaningless and
**screenshots that look entirely plausible**; geometry catches it, not anyone
looking at the PNG, which is precisely why "review the capture" is not a
substitute. State preconditions as machine-checked assertions (an element
count, a toggle's state with its `aria-expanded`, a caption's text and colour, a
border colour, and **exactly one** of an element that must be unique). **If they
start failing, fix the driver, never the assertion.**

**A PRECONDITION THAT PINS PRODUCT COPY IS ITSELF A FAN-OUT SITE.** A method
document that quotes the literal goes on describing a precondition the driver no
longer asserts once the copy changes, which is a method document teaching a
stale gate. The literal lives in the driver and its config, where a copy change
is already expected to reach - say WHICH property is asserted, not what its value
currently is.

**EVERY PERTURBATION MUST BE SHOWN TO HAVE REACHED ITS SUBJECT, not merely the
bundle.** A mutation that never reaches running code produces confident output
anyway: a build failure's exit code can coincide with the test's prediction, and
a changed capture checksum can look like proof while the screen does not render
the element at all. The kit refuses (`NO VERDICT`) when a pin or perturbation
leaves its target's rect unchanged; by hand, read the target's rect before and
after, and an unchanged rect is `NO VERDICT` the same way.

**For a product-edit experiment: red -> green -> red.** The runtime reading is
what makes the middle number mean anything.

**Never let one instrument audit its own work.** Have each result checked by a
second party with its own instrument: an anchor rationale describing one state
inside a harness for another, or a replacement constant that is the wrong
quantity, is invisible to the party that made it and plain to the other.

**A negative control that PASSES means NO VERDICT.** A check reporting GREEN
while its own control also went green has not passed: its instrument is broken,
and reporting a pass launders that into a confident answer.

---

## 10. Coverage honesty: the most important section

This kit's covered and uncovered property space (`/ui-design` section 7):

| | quantities |
|---|---|
| **Classified** (5 per node) | `rel.x`, `rel.y`, `rel.w`, `rel.h`, `font-size` (text-bearing nodes only) |
| **Recorded, never classified** | `border-*-width`/`-color`/`-radius` (x4 each), `padding-*`, `margin-*`, `gap`/`rowGap`/`columnGap`, `line-height`, `font-weight`, `font-family`, `color`, `background-color`, `transform`, `opacity` |
| **Never recorded at all** | SVG `stroke-width`, SVG path `d` and viewBox coordinates, `letter-spacing`, `outline-width` |
| **Recorded lossily** | `box-shadow` - a boolean; offsets, blur and spread discarded |

The ink/cluster route is measured **blind** to corner radius, glyph weight, SVG
geometry and sub-pixel colour (*Known blindness register: the ink/cluster
route*, below). **Four of those classes are the same on both routes**, so on
those two "independent" instruments are one instrument counted twice.

`color`, in the *recorded, never classified* row, has no pixel route to fall
back on for text either: the pixelmatch routes are blind to a text colour inside
a measured band and, on small text, dilute one outside it below the ratio
arm's bar (*Known blindness register: the pixelmatch routes (text colour)*,
below). Text colour is measured exactly only by the geometry audit's colour row,
and only on bound nodes.

**A stroke's width as a phone draws it, and a text run's advance, are the two
classes the browser-based routes do not read.** Chromium floors a border to
whole device pixels of the dsf it lays out at, where a device rounds at its own
scale. Launched with `--force-device-scale-factor` at the context's dsf (the
capture module's rule 6, *The pixel kit*), a raw
2.5px border computes 2.5px at dsf 2 and 2.33333px at dsf 3; under Playwright's
emulated `deviceScaleFactor` alone, which lays out and snaps at 1x, it computes
2px at both (a 1.5px border: 1.5px / 1.33333px forced, 1px emulated; measured
2026-12-01). Where the scale function rounds a stroke to the device pixel before
Chromium sees it (`du(2.5)` is then 8/3 at dsf 3), a forced capture at a
phone's own dsf would draw it as the phone does - but a parity canvas at dsf 2
is not that capture. And Chromium draws a typeface at its own advance, which
need not be the phone's. So for those two the instrument is the pixel kit's
DEVICE arm (*The pixel kit*, the device pixel arm). It covers those two
and one more cut, a GRAPHIC's ink edges (a vector the app draws at one uniform
scale: each ink run's outer edges, read through the *never recorded* SVG
geometry row as extents, never as its path, its fill or its colour), and
nothing else in this table.

**And the table above is a property space, not a coverage claim: it says nothing
about WHEN the properties are sampled.** Everything here is measured at rest, so
a transient defect is outside the whole table, and a `MATCH` on a hug-content
control covers its outer box only. Both are worked in *Known blindness register:
the layout-box / extent route*, below.

**The kit's runner PRINTS its coverage census and blind-region list on every
invocation, and a check run by hand states both in its report, beside its
numbers.** That is deliberate and it is the section most likely to be deleted
as noise. **Nothing this kit generates is committed** (see the rule at the top),
so there is no standing report to carry the caveat: **the only place it can
reliably reach a reader is the run itself.** Printing it beside the number is
what makes it travel. **And the census must balance**: an extent that appears in
no printed bucket is a defect of the census even when the extent itself is
benign, because **uncounted is not clean**, and a census that does not add up is
the shape of defect this kit exists to remove.

---

## The kit

The kit is the install's own tooling, not part of this skill, and optional: two
instruments, each described below by its contract (what it reads, its modes, its
exits and its controls). An instrument the install has meets the contract for
its role, or it is not a gate (*What a gate needs in order to remain auditable*,
below). An install that lacks one follows `/figma-screen-reference` section
"The install's own tools, and an install without one". The install's
`CONTEXT.md`, section "The kit: this install's tools by role", names where each
part lives and how it is invoked; every other pointer below into the install's
`CONTEXT.md` names the section it means.

**Exit 3 is ONE state in every tool below, whatever word it prints**: a tool
that prints INCONCLUSIVE and one that prints NO VERDICT both mean the instrument
could not issue a verdict, and neither is ever a pass. (A check the install has
no tool for is reported NOT RUN: that is not an exit at all,
`/figma-screen-reference`, "The install's own tools, and an install without
one".)

### The correspondence kit

One CLI, run from the repository root, that measures the app, compares it with
the oracle and couples the result (sections 1 to 5, 7 to 9). Its dependencies
resolve **from the dependency root (`paths.dependency_root`)**, explicitly.
Node's upward walk stops at the first `node_modules` it finds, so in a
repository whose root holds one of the kit's packages and not another, a bare
`require` **succeeds** for the first and throws for the second: a half-loaded
kit whose failure looks like a bug in whichever file needed the missing package
first. That is why the indirection is explicit and named rather than left to
the walk.

| Mode | Purpose |
|---|---|
| `selftest` | **RUN THIS FIRST.** No dev stack, no Figma, no network (no case COUNT quoted: a number in prose beside a growing test file rots on the next commit). Proves the scanner can say "nothing is here", the comparator goes RED by exactly the injected amount and can say INCONCLUSIVE, the classifier separates `du` from raw-px and refuses when it cannot, the isolation images make a displacement visible, the physical-px rounding is symmetric about zero (a half-up rounding would make leftward drift read smaller than identical rightward drift), a declared divergence is MEASURED or REFUSED and never guessed, `du()` renders at identical physical px away from the design width (the precondition for zero tolerance), the skill config refuses a missing, malformed or incomplete `config.json` while accepting a complete one, the dependencies resolve, and the repository is unwritable for generated artifacts: that last one asserted **both ways** (REFUSED inside the repository, ACCEPTED under `/tmp`), because a guard that refused *everything* would pass half the test while making the kit unusable, and nothing downstream would notice. **Exit 3 means the instrument is broken and nothing below may be read.** |
| `config [screen]` | the config schema, or one screen's resolved config |
| `measure <screen> --url=<base-url> [--state=...] [--width=<w>] [--pin=...] [--perturb=...] [--expect-factor=...]` | drive one state, assert it, walk the anchor subtree, measure layout **and painted** boxes -> `app-measure-<state>.json` |
| `compare <screen> [--control=<state>]` | Figma truth x app measure -> `comparison.json` + `correspondence.json` |
| `ratio <screen> --alt=<a measure at another width>` | the scale-invariance pass (sections 4, 5) |
| `elements <screen> --figma=<2x render> --app=<app shot>` | the four per-element isolation images (section 2): **never committed** |
| `couple <screen> --url=<base-url>` | red-capability proof + the coupling map (sections 8, 9) |

**Exit codes: `0` clean, `1` findings, `2` usage or crash, `3` INCONCLUSIVE.**
3 is a failure under its own label: what failed is the instrument, not the
screen. Collapsing it into 0 or 1 throws away the only state that means "do not
trust the numbers".

**Output goes under `/tmp` by default** (`--out` only accepts a path outside the
repository; the kit refuses a repository path and has no override; see the
artifact rule at the top of this file).

**Per-screen inputs are a config**, at
`<paths.screen_configs_dir>/<screen>-correspondence.js`, **not** in the skill
and **not** in a new per-screen directory. Point `paths.screen_configs_dir` at a
directory the ignore rules do not cover, and verify that with your VCS rather
than by eye: **`git add <ignored-dir>` ERRORS LOUDLY while `git add -A` SKIPS AN
IGNORED PATH IN SILENCE.** The contrast is the whole trap: the explicit form
*does* tell you, so the reader's mental model ("git would have warned me") is
correct everywhere except the form everyone actually uses, and harness code can
then be written, committed, pushed and land as *nothing*, with a clean-looking
commit. Verify with `git check-ignore -v <path>` returning nothing, and run it
against a known-ignored path first, so you know the check itself works. The
install's `CONTEXT.md`, section "Repository paths", names the ignore rules that
make its configs directory the right one, and a worked example.

**A per-screen harness directory kept alive by its own negation in an ignore
file is the shape NOT to repeat**: a screen-agnostic driver plus a config under
a directory the ignore rules already exempt means no new ignored directory can
ever appear, and therefore no new chance to land harness code as nothing.

**The oracle is committed**, at `<paths.oracle_dir>/<screen>/figma-truth-*.json`.
**An oracle that cannot be re-run is indistinguishable from one that never
worked.** An ignore rule aimed at regenerable artifacts can quietly swallow the
oracle too, and an oracle that lives only in a throwaway worktree dies with it:
from then on the number it produced can no longer be re-executed, re-read or
falsified by anyone. Check with your VCS that the oracle's path is tracked. The
kit refuses to measure against a truth file it cannot open.

**And a tracked projection of the oracle cannot stand in for it.** A witness
file (the truth-baseline witness's tracked baseline, *The pixel kit*, below)
that **deliberately strips `selector`**, which is *precisely* the field needed
to re-bind the audit to the DOM, has a real benefit (legitimate rebinds stay
green while truth edits go red) **and** a real cost (the surviving artifact
cannot drive the surviving gate). **State both; each half alone is misleading.**

### What a gate needs in order to remain auditable

Five rules (three about what is committed, two about how the run reports) and a
gate that cannot satisfy all five is **not a gate; it is a number somebody once
saw.**

1. *(committed)* **The oracle is committed**: complete, and carrying its own
   extraction conventions. No ignored truth.
2. *(committed)* **The binding is committed**: `correspondence.json`, recording
   how each Figma node resolved to an app element, so the map can be re-executed
   and re-reviewed without re-deriving it.
3. *(committed)* **The instrument's self-controls are committed and runnable**:
   the `selftest` mode and the `--perturb=` path, by anyone, at any later date.
4. *(reporting)* **The map is kept separate from the measurement**: identity in
   `correspondence.json`, numbers in `comparison.json`. This is a **layout**
   constraint, not a second instruction to commit `comparison.json`: the numbers
   go to `/tmp` like every other measurement.
5. *(reporting)* **Coverage is stated numerically in the run's own output**,
   never implied by row count: **printed**, not written to a report (see the
   artifact rule at the top of this file).

**A kit whose reference tree stays ignored, witnessed by a tracked baseline,
does not satisfy rule 1, and the witness is the MITIGATION, not compliance.**
The baseline witnesses that the tree has not been edited, which is a real
guarantee and a *weaker* one than the oracle being committed: it can tell you
the tree changed, and it cannot give you the tree back. Say which of the two you
have when you quote a result from such a kit; the install's `CONTEXT.md`,
section "What a gate needs in order to remain auditable", says which its pixel
kit has.

**The same sentence applies to the IMAGE oracle, with the identical asymmetry.**
Ignored 2x reference PNGs and asset exports, witnessed by sha256 and intrinsic
dimensions: the witness can tell you the reference changed (a swap, a stale
copy, a re-export at the wrong scale) and it cannot give you the picture back.
Unwitnessed, a diff can measure the app against a different picture and report
a real-looking percentage with no signal anywhere. **And a tracked copy is not
automatically the safe half**: a gate that resolves a tracked reference first
**with an ignored fallback** can read a copy that differs from the copy git
witnessed.

**The per-screen `<paths.oracle_dir>/<screen>/README.md` carries the map's
RATIONALE**: why each contested pair resolved as it did, which rows are known
defects, what is deliberately unresolved. The JSON records *what* was decided;
the README is the only place that records *why*, and a binding whose reasoning
exists nowhere can be re-litigated but not reviewed.

### The pixel kit

The install's capture-and-diff harness. Still the right instrument for what
extents cannot see (gradients, assets, ink-only properties) and for the
flat-blue backstop. Read the blindness registers below, *Known blindness
register: the ink/cluster route*, *Known blindness register: the pixelmatch
routes (text colour)*, and for the displacement arm the paint-order owner
register, *Known blindness register: the frame repeats itself*, *Known blindness
register: a patch's owner is its centre, its match is its texture* and *Known
blindness register: a co-banded group outvotes a smaller one*, before believing
a clean result from it.

Its parts, by role, each with the contract the method relies on. In every part
`3` is NO VERDICT, never a pass; what `1` and `2` mean is each tool's own (the
cross-resolution gates use `2` for FAIL).

- **The screenshot shooter.** Screenshots at the named resolutions of the
  install's UI evidence gate. It waits for `document.fonts.ready`, then on every
  in-viewport image: a pending or failed one writes no file for that
  resolution, the rest are still shot, and the run exits 3.
- **The pixel differ.** A pixelmatch red-pixel map with row-range masks and an
  optional **CORNER mask**, which blanks the four regions outside the frame's
  rounded rect on BOTH images and removes them from BOTH denominators: the one
  place a rounded reference and a rectangular screenshot are reconciled, named
  in the census like every other suppression. Its controls are the pair that
  matters: a defect INSIDE the mask is not counted (with a regime control
  proving the same perturbation IS seen with the mask off), and one JUST INSIDE
  the rounded edge STILL fails, which is what stops the mask growing until a
  red goes away. A rects file adds a **mechanical** UI-only percentage: never
  attribute residue to "photo noise" by narrative. The rects come from the
  reference tree (the geometry audit produces them); a rect may carry
  `exclude: true`, and the list resolves in **PAINT ORDER, LAST MATCH WINS**: a
  control drawn ON TOP of an excluded photo wins its own pixels back, which set
  subtraction cannot do (the opaque rule refines this: *Known blindness
  register: the paint-order owner*, below). Exclusion is still required: a
  dynamic-content node is normally a DESCENDANT of a UI container, so with none
  the photo comes back via the container's box. **Zero considered pixels
  REFUSES (exit 3), never prints 0 %, on BOTH denominators**, the UI-only area
  and the full frame's. A refusal that an earlier refusal always pre-empts at a
  call site is unreachable code that reads as coverage there: when you cite a
  refusal as a caller's guard, say which one that caller can actually reach.
- **The displacement arm.** Displacement vectors from block matching (sum of
  absolute differences, SAD, over a grid of patches), reduced to one verdict:
  the largest per-band median in CSS px against the `<= 1.5 CSS px` arm of the
  acceptance criterion, with the robust global median beside it. Under the
  runner it is handed images whose corner regions are already neutralised,
  because it takes IMAGES rather than a mask spec, so its blind region there is
  up to one patch wider than the masked pixels. A band is a full-width strip of
  the frame, so a smaller element whose vectors share a band with a larger group
  at another displacement never reaches the verdict, however exact its own
  vectors are (*Known blindness register: a co-banded group outvotes a smaller
  one*, below). It **LABELS, never drops**: a vector whose patch an EXCLUDED
  rect owns, by the differ's own paint-order rule (imported, so the two arms
  cannot disagree about an owner), is `EXCLUDED:<rect>`; a scored vector whose
  **scored** pixels have no texture is `UNTEXTURED-SCORED:<owner>` (*Known
  blindness register: a patch's owner is its centre, its match is its texture*,
  below); a vector whose match is the FRAME repeating itself is `FRAME-REPEAT`
  (*Known blindness register: the frame repeats itself*, below). Each is
  printed, counted in the considered / kept / dropped line, and kept out of the
  verdict. It is a module as well as a CLI, so the runner runs it and a hand run
  cannot diverge from the gate. **A scored coherent vector pinned at the search
  window's edge is never noise, and the run REFUSES (exit 3)** rather than
  printing the window as a result: it is a **CLIP** ("true displacement >=
  window") *or* an **ALIAS**, and the arm cannot tell which. The window is
  configurable, and bigger is **not** safer: a larger window can degrade the
  regions it had already resolved. **A pinned vector is not always a clip: on a
  SELF-SIMILAR region it can be an ALIAS**, where the SAD is exactly zero at the
  true offset AND at a second one, and a coarse-to-fine search that refines
  around ONE coarse basin snaps to whichever the coarse grid happened to favour.
  Carrying several coarse basins into the fine scan escapes a near-TIE and
  **not** a PLATEAU: a densely self-similar region still pins, and that refusal
  is correct. Its selftest proves the arm with no stack, and runs the pre-fix
  search on the same fixture, so the fixed case's green cannot come from a
  fixture with no degeneracy in it.
- **The capture module.** What a capture may depend on, six rules in one owner:
  1. **A FRESH browser context per state**: a shared one makes a reading depend
     on state order (*The flat-blue full-screen gate*, below).
  2. **No screenshot over a pending in-viewport image** (`<img>`, CSS
     `background-image` and SVG `<image>`, then two animation frames), with any
     image that FAILED during the state caught at the network level AND in the
     page: a 200 that is not an image passes the network record, and React
     Native Web removes a failed picture from the DOM. Pending at the deadline
     or failed is INCONCLUSIVE, exit 3. Scoped to what the shutter paints: a
     LOCATOR shot's box or a `clip` (an image, or a failure placed by where it
     was drawn, counts if its box overlaps that rectangle by positive area; a
     failure nothing places still refuses), else the viewport, widened to the
     whole document for a full-page shot. Blind to a source behind a displayed
     `defaultSource`. A refused shot leaves no file at its path, not even an
     earlier run's.
  3. **Re-raster at rest, OPT-IN per state**: a raster that depends on how the
     page got to rest (one of several rasters across loads, byte-stable inside a
     load) is re-rasterized by a 1-px resize and back, refused unless no test-id
     box or scroll offset moved and no pixel beyond the measured raster noise.
  4. **A route ledger**: a runner whose states share a context refuses a state
     that would start with an earlier state's page or context route still
     armed, checked on the list actually RUN (a finding measured before the
     refusal is still reported and outranks it).
  5. **Greyscale text in every browser the kit launches** (Chromium's
     `--disable-lcd-text`): Chromium otherwise takes its text anti-aliasing from
     the machine's fontconfig and, on a subpixel machine, draws every glyph edge
     in colour fringes a Figma export never has. A census holds every launch
     site in the kit to it, and a control proves that census can go red.
  6. **A forced device scale factor on the gate paths**: draw at Chromium's own
     `--force-device-scale-factor=<dsf>` with a context at the same dsf, because
     the EMULATED factor lays out and snaps at 1x: it rasterizes at the
     context's dsf but holds paint rects, scroll offsets and border widths to
     whole CSS px (section 10 carries the measurement). The correspondence kit,
     the fractional-dsf tools and the functional e2e specs keep the emulated
     factor. A census of the gate paths,
     with its predicate tested, holds them to it.

  The module names every capture path that shoots through it and every file
  that may still call the browser's screenshot itself (each of which waits
  itself or photographs no app), and its selftest holds that list equal to the
  files on disk, with a control that its delayed fixtures mount after `load`.
- **The overflow guard.** The runner refuses (exit 3) rather than scoring a
  capture whose scroll container runs past the reference frame, and this guard is
  the ONE place that decides which element it asks about. A page-wide
  `max(scrollHeight - clientHeight)` is the subject on a full-screen route and
  NOT on a SHEET: the screen underneath stays mounted and keeps overflowing, so
  the max reports the BACKDROP and the frame's own subject is never asked about.
  A config declares its scroll subject; declaring none keeps the page-wide
  measurement, and every scroller is printed beside the subject's number. **A
  declared subject matching zero or two elements is UNRESOLVED and REFUSES,
  never a clean 0**: a fallback would make a broken binding indistinguishable
  from a healthy one. Its selftest carries the cases an instrument change owes
  and a fixture control that exits 3 rather than passing vacuously.
- **The hotspot scanner.** The HARD-RULE scanner (*The hotspot scan*, below): a
  20 x 20 sliding window, clusters of windows more than 50 % mismatched, and 3x
  side-by-side crops of each. Its row mask comes from the mask module.
- **The mask module.** **The ONE owner of the row-mask string**, shared by every
  instrument that masks rows. **Its pair function is where the two masks and the
  denominator meet**: every gate that blanks a pair of images and divides by
  what is left goes through it, so a corner pixel already inside a masked row is
  charged exactly once and two gates cannot disagree about the subject of one
  verdict. Semantics are **half-open `[a,b)`**. Private parsers drift: one
  inclusive parser among half-open ones makes one spec name different rows to
  different instruments inside a single verdict. Every consumer prints the
  census of what the mask removed. **It also owns the CORNER mask**, a REGION
  mask over the four areas outside a frame's rounded rect. Its radius is the
  FRAME'S OWN, read from the reference tree's state root, never a constant; a
  square root yields an INERT mask whose numbers are byte-identical to having no
  corner mask, and an inert mask still prints `corner mask "(none)"`, so that
  "the radius is 0" and "nobody wired it" cannot look alike. A feather on the
  mask's edge that was derived rather than measured is stated as derived, and
  owes a measurement on the first rounded reference export. Its selftest drives
  the instruments AS PROCESSES and compares what each prints.
- **The spec overlay.** Truth rects drawn as labelled outlines over an image.
- **The per-control isolation verdict, defined ONCE** for every per-control
  driver. Four outcomes, never two: COMPARED (bar 0 non-AA px), SIZE (a
  measurement: the control is not the size the design draws it, so a finding),
  REFUSED (the differ's exit 3), UNREADABLE (a missing reference PNG, the
  ordinary state of a fresh worktree where references are ignored: exit 3, never
  an accusation against the screen). A control shot the image wait refused is
  exit 3 through the same path: the control was never photographed. Zero rows,
  or zero GATED rows, REFUSES. A report-only registration is a LABEL: it prints,
  never reds, covers SIZE too, pardons only itself, and says so when it starts
  measuring zero. A driver's findings from another instrument (a hotspot scan, a
  geometry audit of its capture run) enter the same verdict as PASS / FAIL /
  INCONCLUSIVE rows, counted like rows, never a substitute for an empty tally,
  byte-identical output when there are none: no driver pronounces through an
  exit of its own.
- **The device pixel arm.** A state captured on the iOS Simulator and the
  Android emulator from the native dev build, measured against the frame
  exported at THAT device's scale (capture width over the design width, so
  nothing is resampled). It reads the two classes the web arms cannot read as a
  device draws them: a STROKE's width (four axis scanlines, anti-aliased edges
  counted by coverage) and a TEXT LINE's edges and advance (per word,
  sub-pixel). The scale function's snap to the device pixel is PREDICTED from
  the tree's own values (a stroke drawn at `round(v*s)`, a font at
  `round(fs*s)`), never absorbed into a bar. On iOS so is Core Text's
  whole-pixel glyph placement (each glyph at the floor of its pen, from shaping
  the tree's string with the app's font file, once an identity check has matched
  those words' edges to the reference's within 0.5 px; word edges only, never
  the letters inside a word). On both platforms so is React Native's
  left-overhang clip (a text view clips the ink a line's first glyph draws left
  of the view, so that line's left edge is predicted at the box origin and its
  later edges from its unclipped start). The residual is held to 0.5 px (stroke)
  and 1 px (text edge). A third class is a GRAPHIC, a vector the app draws at one
  uniform scale: each ink run's edges and size predicted at the snap ratio of
  the ONE box dimension the app passes through the scale function, held to the
  1 px edge bar; react-native-svg draws at the smaller side's ratio (`meet`), so
  the other side's snap is NOT predicted and FAILS as the size the user sees. A
  graphic's vertical POSITION is not covered (a graphic drawn several px too low
  passes), nor its colour or fill, nor its shape inside an ink run. iOS text
  can keep a blind region: where each line's residual leans one way, one word
  drawn a whole device pixel against that lean passes (the install's
  `CONTEXT.md`, section "The pixel kit", carries the measured lean).
  Vertical position is located, not measured. Every row names device, scale and
  frame id, and a reference whose manifest frame id disagrees with the tree
  state is NO VERDICT. It shares no measured quantity with the web arms for
  these classes, so a web and a native result on them are not one property
  measured twice; and it measures nothing else (no colour, weight, glyph shape,
  vertical position or radius). Its committed control is its selftest.
- **The cross-resolution ink gates**, and the cross-resolution core they require
  (section 5). One of the core's functions can serve two callers at two bars for
  two jobs (a per-crop "nothing rendered" check, and a per-row check that a live
  feed is photographic rather than flat, the precondition refusal below): one
  definition, two bars, which is the point of requiring it.
- **The per-screen runner.** Modes `states`, `pack`, `geometry` and **`diff`**,
  over a per-screen config. Its selftest is the `diff` path's wiring control: it
  drives the code a real run scores with, on a fixture whose only move is inside
  an EXCLUDED photo, and reds if the displacement arm stops labelling it. `diff`
  is the pixel arm's call site: it captures each pixel-declaring state on the
  reference frame's own canvas, derives the rects, the OS-chrome ROW mask AND
  the CORNER mask from that state's reference tree, prints both percentages with
  both of the differ's controls beside them, and rules the ratio arm on the
  UI-only one (the full-frame figure is printed, never ruled, and the runner's
  selftest reds if the ruling moves). A state whose
  hotspot scan is not `none` is NOT SCOREABLE rather than scored. It evaluates
  **both arms**: the displacement arm runs on the same capture behind the same
  derived mask, with two controls of its own **on that image**, the capture
  against ITSELF (must report no displacement) and against a **copy of itself
  shifted 2 CSS px** (must resolve exactly that). The second doubles as a
  **measured noise floor**: the worst band it produces under a known shift names
  the rows where this arm cannot resolve a translation at all. A REFUSING
  displacement arm makes the state INCONCLUSIVE, and a pinned vector is a CLIP
  *or* an ALIAS, so widening the window answers only one of the two. Its
  refusals, each exit 3:
  - **a state whose tree derives an EMPTY OS-chrome row mask, unless it says
    why**, and a declaration beside a NON-empty mask (*AN EMPTY OS-CHROME ROW
    MASK IS A DECLARED CONDITION*, under the flat-blue gate below);
  - **a run that owns no dev-stack slot of its own, unless a base URL is passed
    explicitly**: where several worktrees run dev stacks on one host, a default
    URL names whichever stack holds the default slot, and the runner would score
    a neighbour's app;
  - **a base URL that is not a SECURE CONTEXT, explicit or not**: the runner
    library's rule, below;
  - **zero checks, in any mode**: a `states` run whose audit binds nothing exits
    3 after writing its screenshots, which are that mode's deliverable;
  - **a `geometry` run that audited NOTHING**: it writes no screenshots, so a
    run where no state was audited has produced nothing at all;
  - **`diff` over an EMPTY verdict list**: `.some()` is false over `[]`, so a
    run in which every state opted out of capture would otherwise print the
    whole census with no rows under it and exit 0;
  - **a state about to start with a route an earlier state left armed**, in a
    config without a fresh context per state (a finding measured before it is
    still reported and makes the run exit 1); it sees routes only, so a server
    write or an init script a state leaves behind still needs a fresh context.

  **Every shutter waits on the images** (the capture module's rule 2): a refused
  `states` or `pack` shot is not written and the run exits 3 at the end (1 if
  the audit holds a finding), a refused `diff` state is INCONCLUSIVE, and a state
  whose subject IS a broken image declares it.
- **The runner library, and the ONE home of the SECURE-CONTEXT REFUSAL** plus
  the base-URL resolution it guards. Web Crypto is gated on the secure context,
  so on an origin that is neither https nor loopback `crypto.randomUUID` and
  `crypto.subtle` are `undefined` and every app path reaching them throws
  (measured 2026-09-15 on one dev stack and two origins: `http://127.0.0.1`
  reports `isSecureContext` true, `http://0.0.0.0` false). A state reached there
  can hang on a locator and be read as a code regression, or, once the app
  catches the throw, **SCORE a clean pass** over a state reached by a TypeError
  rather than by the condition it exists to prove: a loud hang becomes a quiet
  wrong answer. **EVERY entry point that drives a browser at a base URL calls
  it**, before any navigation: exit 3, NO VERDICT, in about a second, naming the
  loopback URL for the same stack. **No override, deliberately**: a dev-stack
  slot refusal can have one, because "drive that other stack" is a thing an
  operator can mean; "drive an origin where the app's crypto throws" is not. An
  https preview passes untouched. **The set of entry points that owe the call is
  DERIVED FROM THE FILESYSTEM, never listed**: every script under both kit
  roots, RECURSIVELY, because the blind regions that matter sit one directory
  down and in the OTHER root (the correspondence kit takes its URL from the
  operator, which is exactly where an unexpected origin arrives). A file owes
  the call if it LAUNCHES a browser and has a base URL, or NAVIGATES one it
  OBTAINED ITSELF; the second arm reaches a driver handed a page by several
  callers, and the OWNS-versus-HAS distinction keeps out the configs, which are
  handed a URL by a runner that already refused. A selftest case runs that audit
  on every invocation, so a new driver added without the call reds by name,
  which no grep for a symbol could find, because the symbol is what is missing.
  It carries a red-capability control, a regime control (a predicate matching
  everything would satisfy both) and a control on the control. An empty
  enumeration, or one that has lost the runner, is **NO VERDICT**, never
  "nothing is missing". **A reference or oracle preflight firing FIRST is not
  this refusal failing**: a gate whose references are absent exits 3 for that
  reason and never reads the origin; both are NO VERDICT, and that ordering is
  correct.

**Three tools the pixel kit reads are not its parts.** The truth-baseline
witness, the cache tool and the geometry audit are `/figma-screen-reference`'s
artifact toolchain: that skill states them by contract ("The install's own
tools, and an install without one", and "Output artifacts"), and its install
`CONTEXT.md` ("The artifact toolchain in this repo") locates them. What follows
is only the contract this method relies on beyond that one:

- **The truth-baseline witness.** **An integrity witness for the ignored
  reference tree AND for the reference IMAGES**, against a *tracked* baseline
  per screen. It witnesses geometry, copy, colour, font and the audit's
  suppressions, and deliberately IGNORES `selector`, so legitimate rebinds stay
  green and truth edits go red. Its `images` block witnesses the 2x reference
  PNGs, the flat-blue variants and the asset exports by **sha256 + intrinsic
  dimensions**: a swapped reference of the SAME size is caught by the checksum,
  a re-export at the wrong scale by the dimensions (the dimensions are
  DIAGNOSTIC, not a second detector: they live inside the file, so nothing
  changes them without moving the checksum). **Name the roots a gate can read
  and which of them the witness covers**: a root it does not cover (a legacy
  directory, an override flag) is not witnessed. An ABSENT image is not reported
  as drift: it fails the preflight as exit 3, NO VERDICT; a PRESENT-and-DIFFERENT
  one is red everywhere and refuses the gate by name. Its `write` refuses to
  re-freeze drifted truth, to DROP an absent image, or to RE-RECORD a swapped one
  without an explicit flag, and each flag unlocks only its own oracle. It is
  enforced inside the tree loader, the step every tool that reads a tree runs
  first (`/figma-screen-reference`'s tree validator), so every tool that reads
  the tree runs it. **What it does NOT cover follows this list, under *THE
  TRUTH-BASELINE WITNESS COVERS THE TOOLS THAT LOAD THE TREE*, and so does
  *NEVER RE-FREEZE TO CLOSE A RED*.** Its exits and its tamper test are
  `/figma-screen-reference`'s ("Output artifacts"); its `3` is **INCONCLUSIVE,
  never a pass**.
- **The cache tool.** The reason a fresh or merged worktree can run a gate at
  all; its whole contract is `/figma-screen-reference`'s section "The artifact
  cache", stated once there. This method relies on two parts of it: the cache
  keeps no second manifest and no second hash (the membership list, the
  checksums and the verification are all the truth-baseline witness's), and a
  set that is neither on disk nor cached, or whose cached copy fails its
  witness, is **exit 3, NO VERDICT**: a failure that points at the set, never a
  pass and never a finding about the screen.
- **The geometry audit.** **The LEGACY per-node audit of the reference tree
  against the DOM: read *Why the previous gate was blind*, below, before quoting
  it.** "Legacy" is a judgement about the AUDIT, not about the file: the same
  file is the **producer** for the pixel arm's UI-only rects (each marked
  `exclude` or `opaque` from the tree's own `raster`, `audit.skip`, `fill` and
  `opacity`), its OS-chrome row mask and that mask's coverage challenge, the
  corner mask (and the ONE radius a single-mask runner is handed, refused when
  the states disagree), and the cross-state comparisons of chrome and corners;
  retiring it would take the pixel arm's rect producer with it. An offline census
  of which screens are rounded reads the TRACKED baselines, never the ignored
  trees. Its rules:
  - **A STATE ROOT's `radius` is not asserted as an app-drawn corner radius.** A
    phone frame has a corner radius because the DEVICE clips its display
    corners; the app draws none, so asserting it would red every screen at once
    on a value the design never asked any code to produce, and it would
    contradict the corner mask, which excludes those pixels on exactly that
    premise. The exemption is the state root and nothing else, and a regime
    control stops it becoming a deletion of the property.
  - **Chrome is chrome only at the FRAME's own edge.** A chrome-NAMED strip
    flush with neither edge is a fragment of another screen pasted into the
    frame, not this frame's chrome, and masking its rows would delete a
    full-width band of the real subject; it is REPORTED by name rather than
    dropped in silence.
  - **A rounded root cannot trip the coverage challenge, and the reason is not
    the root exemption**: the challenge keys on HEIGHT and EDGE POSITION and
    never reads `radius`, so its whole output is byte-identical with and without
    one. Asserting the SILENCE instead proves nothing: a full-height root already
    fails the height ceiling, so a silence-shaped check stays green with the
    exemption deleted.
  - **ZERO CHECKS IS EXIT 3, NEVER A PASS.** A reference tree whose nodes carry
    no `selector` (a fresh extraction, nothing bound) audits to `0/0 checks
    passed`: a green about a screen nothing looked at. **ZERO ROWS HAS THREE
    CAUSES AND THE REFUSAL NAMES WHICH**: nothing bound; everything bound but
    SUPPRESSED (`audit.skip` prunes a node *and its subtree*, so one suppression
    high in a tree empties an audit whose selectors are all correct); or bound
    and reached with every property waived. Same exit code, three different
    files to go and fix. A bound-but-ABSENT selector stays a **red** (exit 1,
    NOT FOUND): that is evidence about the screen, and the order of the two
    branches is what keeps it from being laundered into "no verdict".
  - **A node may declare a measurement address other than its element's box**,
    and the one that exists is the text line of a single-line `<input>`. An
    input stretched to its field draws its value on a line centred in its
    content box that no DOM element boxes, so a TEXT node bound to the input
    could only red `y` and `h` on a line that is right. Declared, the node is
    measured on that line: the content box (the rect less computed border and
    padding), `h` the px `line-height`, `y` centred, `x` and `w` the content
    box's; every row names the address in a `via` field, and the run prints
    each such node's line beside its element box and the frame's. Opt-in per
    node: an undeclared node measures exactly as before. It cannot see a
    `<textarea>`, another element, a decorated input type, `line-height:
    normal`, a scaling transform on the input or above it, or where the glyphs
    sit inside the line (`text-align`, RTL, ink); each of the first five is
    **NO VERDICT** for that node, never an element-box fallback. The rows keep
    the element's own bar class (*The geometry audit's acceptance bar*, below):
    a 1 px padding change moves the centred line only 0.5 px, inside the EXTENT
    bar, and a line-box `y` beside a sibling that renders text is TEXT-ADVANCE,
    where a whole 1 px shift is invisible. Declare it in the TRACKED config,
    never by hand in the ignored tree, where neither git nor the witness sees
    it.
  - Its selftest runs every self-control family with no stack, and one case
    deletes the zero-check refusal from an in-memory copy of the file and
    requires the false green to come back, so removing the guard reds the
    control. Three exit states: `0`, `1` a case failed, `3` NO VERDICT (a control
    that could not run, **and only when nothing also failed**: a real finding
    outranks an unrunnable control, or the tool diagnoses a regression and then
    tells you to ignore it).

Do not write new ad-hoc comparison scripts; add a config, or extend a runner.

**THE TRUTH-BASELINE WITNESS COVERS THE TOOLS THAT LOAD THE TREE, NOT THE KIT.
STATE THE GAP WHENEVER YOU QUOTE IT AS AN INTEGRITY GUARANTEE.** It is enforced
inside the tree loader, so only the tools that open the tree through it are
witnessed by it. **Its IMAGE half reaches further, and by a different route**:
it runs from the reference-asset preflight, so every gate that goes through the
runner, or that calls the preflight itself, has its reference PNGs verified
before the browser starts, including the pixel and flat-blue routes that never
open the tree. That is a real widening and it is still NOT the kit: a script
that neither opens the tree nor preflights (the screenshot shooter, the differ,
the displacement arm, the hotspot scanner, the spec overlay, invoked directly)
is witnessed by neither half. The loader WARNS by name on a screen whose
baseline witnesses no images rather than passing in silence; do not read a green
from that screen as covering its references. **Which baselines witness their
images is a count to RE-DERIVE from the MERGED tree, never to quote**: it moves
with every freeze on every branch, and two agents adjusting a printed number by
the delta they think they made merge cleanly and are both wrong.

**An unwitnessed image set has two shapes with different causes**: a baseline
with no `images` key at all (written by a witness that did not record images), or
one with an EMPTY `images` block (written when no reference PNGs were on disk to
witness, because `write` records only what it can see). Nothing stops the second
recurring on the next screen whose first freeze predates its references. And an
empty object is truthy: only a length check on `images` stands between that
shape and a confident `match` over zero recorded files, printed on exactly the
run that creates a screen's first baseline.

A config that DERIVES its masks, its reference checksums, its neutralized rects
or their colours from the oracle, rather than typing them beside it, is
witnessed through the oracle; one that types them is not. Re-derive which
configs derive what by grepping for the derivation, never by reading an ordinal
out of prose.

The tools that **never open the tree** witness nothing about their inputs: the
spec overlay draws a hand-authored rects file, and per-control drivers that carry
rects hardcoded *from* a tree hold **copies of the oracle that this witness
structurally cannot see.** **One narrow exception, and it is narrow on
purpose**: a rects file the runner DERIVED is witnessed, because the runner
obtained it through the loader. That covers the rects of a runner `diff` run and
nothing else: hand the same rects file to the differ on the command line and it
is as unwitnessed as it ever was, because the witness lives in the producer, not
in the consumer. (Tracked files are witnessed by git instead; that is a
different guarantee with a different reader, and it is not automatic.)

This caveat is written down because losing it is invisible: the witness keeps
printing `MATCH`, the run keeps looking guarded, and the unguarded half never
announces itself. **If you are removing this paragraph, you are removing the only
statement of what the witness does not cover.**

**NEVER RE-FREEZE TO CLOSE A RED. THE WITNESS'S `write` IS NOT A REMEDY FOR ITS
`check` GOING RED.** Re-freezing to silence a drift you have not explained is the
same act as nudging a control until the diff goes away and then regenerating
the reference against the nudged output, and it is strictly worse than leaving
the red standing, because the next run is green and **no instrument anywhere can
tell that the goalpost moved.** A truth value tampered by a few px still produces
a box that sits over real ink, so the audit measures the app against a moved
goalpost and calls it green; that is the one failure in this whole skill that
becomes *permanently* invisible.

Re-freeze **only** after a real re-extraction from Figma, and let the baseline
diff be reviewed by someone who is not the person whose red it closes. Read
`INCONCLUSIVE` (exit 3) the same way: it means either no baseline exists (the
oracle is unwitnessed) or the witness's own self-controls misbehaved. **Report it
as inconclusive; do not proceed to score the screen on it, and do not "fix" it by
writing a baseline.**

**A capture landing mid-reveal-cascade is blank, and a blank-vs-blank diff
scores 0.00 %**, a vacuous false pass. A cross-resolution gate therefore runs
the cross-resolution core's vacuous check and emits a third verdict, `VACUOUS` /
exit 3, kept distinct from FAIL's exit 2 so "nothing rendered" cannot read as
"the screens differ". A second gate that keeps its own, *weaker* inline guard is
not repointed at the core's in passing: the two are not equivalent, so
repointing it is a behaviour change, not a refactor.

**Exit 3 has several producers, at different phases, and a reader who knows only
about `VACUOUS` will misread it.** Count them in the install's tools, never in
this paragraph. The kinds:

- **The SHUTTER**: every capture waits on its images (the capture module's rule
  2) and refuses, naming the image, when one is still loading at the deadline or
  has failed: the frame would score an empty box.
- **A PRECONDITION refusal**: a route whose comparison is only meaningful under a
  condition (a flat camera feed rather than a photographic one) reads that
  condition off the capture and REFUSES, naming it, when it does not hold. **A
  gate whose precondition is unmet must REFUSE and not pronounce, and a stated
  precondition is not a met one**: an unmet one yields a confident, detailed
  FAIL naming innocent controls, from an instrument whose own header states the
  precondition. Read the predicate off the PIXELS rather than off a build flag
  (a flag inlined at bundle time says what was asked for, not whether it
  reached the RENDER), and at the granularity that separates the regimes (per
  row where a graduated scrim over a feed makes whole-crop uniformity separate
  them barely, if at all).
- **`VACUOUS`**, a COMPARISON-time refusal: "nothing rendered".
- **`ANCHOR DRIFT`**, a CAPTURE-time refusal. A sweep that reads absolute DOM
  anchors and a diff that crops a LATER screenshot with them must describe the
  same settled frame, so the sweep brackets the shot (measure, shoot,
  re-measure) and raises `NO VERDICT` / **exit 3** naming the moved anchor if
  the page reflowed in between: "the frame I measured is not the frame I shot".
  Its committed red-capability control forces the losing order and refuses
  unless the perturbation is shown to have reached its subject.

Each means *do not score this run*, and none may be collapsed onto 0 or 2.

**A tool can carry a SECOND committed control on a DIFFERENT arm with a DIFFERENT
expected exit code, and generalising one to the other misreads a correct run.**
A control that pins a control's size and position to raw px at every
non-reference width (the defect a scale-function oracle exists to find) expects
**FAIL, exit 2**, where the anchor-bracket control expects **exit 3, NO
VERDICT**. Both refuse unless the perturbation is shown to have reached its
subject, and a control that pins two properties shows it on BOTH axes, because
either half can go inert alone.

**A control that still goes red is not therefore a control that still measures
what it did.** A control that pins one property can get a second for free: pin
the width of a flex-centred element and its x moves as a side effect. When the
subject's layout changes (the element starts being placed at an absolute offset),
the free half goes inert **with the control still failing**, on fewer widths and
by less, and nothing but re-measuring the control says so. Declare every pinned
property explicitly, and re-measure a control's figures after any change to its
subject.

**And the reason a bracket is needed at all, rather than trusting the diff to
notice**: a dsf-compensated comparison makes an element that arrives late worth
exactly the same number of physical px at *every* width, because that is what
the compensation guarantees. Injected at one width, the diff returns FAIL with
structural clusters labelled "a control bypassed `du()`": a false finding
pointing at the app. Injected at every width, it returns PASS with 0 structural
clusters while every crop is short at the bottom by that amount: silent coverage
loss. **A cross-resolution comparator is structurally blind to a displacement
that is identical at every width**; only comparing the anchors against
themselves sees it.

---

## Why the previous gate was blind: the pattern not to repeat

A per-node geometry audit of a reference tree can report a clean "N/N,
sub-pixel" on a screen whose element positions are visibly wrong. That number
counts **property assertions over nodes**, and the suppressions land exactly
where the defects are. The mechanisms such an audit offers:

| Mechanism | Effect |
|---|---|
| a size-to-content flag (`audit.sizeToContent`), typically on every text node | drops **both `w` and `h`** |
| a centre-only flag (`audit.centerOnly`) | replaces `x`/`y` with a centre check |
| a skip flag (`audit.skip`) | drops the node **and all descendants** |
| the measurement guard on a node having a selector | **a selector-less node is never audited and leaves no visible gap** |
| a per-property skip (`audit.skipProps`) | drops the named properties of one node |
| the acceptance bar | slack, per row (*The geometry audit's acceptance bar*, below) |

The install's `CONTEXT.md`, section "Why the previous gate was blind: the
pattern not to repeat", carries the worked instance: the run, its count, and
where each mechanism sits in the audit's code.

**Address a code site by SYMBOL, not by line number.** A line anchor rots the
first time the file grows, and a stale line number keeps the argument reading as
valid while the pointer silently is not. **And a list of suppressions is not a
census** until it is re-derived from the code it describes.

"N/N" and "the positions are wrong" are never in contradiction: the gate never
asserted most of what a human was looking at. The **selector-less** case is the
sharpest: no assertion, no failure, **and no visible gap**, so coverage silently
shrinks as the tree grows.

Such an audit stays in use where per-screen configs still run it. **Quote it as
"N property assertions over M nodes, with these suppressions", never as a
coverage figure**, and prefer the correspondence kit for any screen whose
geometry is actually in question.

### The geometry audit's acceptance bar: TWO CLASSES, and why it is not one number

**A single `|delta| <= 1` CSS px bar has ZERO MARGIN against the defect it
exists to catch.** At the design width the scale factor is exactly 1.0, so
`du(n) === n`, and a **one-design-unit** defect displaces a box by exactly
**1.00** CSS px. On a row whose shipped residue is 0, that lands at delta 1.00,
and `Math.abs(1) <= 1` **passes**: a run with a shipped control's
scale-function argument taken up by one unit prints every check passed, with the
defect visible in its own table. Such a defect reds only where the displacement
ACCUMULATES onto a row below; on a row with nothing below it, it is invisible
outright.

**AND IT CANNOT BE CLOSED BY MAKING THE COMPARISON STRICT.** Correct, shipped
screens carry rows whose residue is exactly 1.00 CSS px, every one attributable
to Chrome-versus-Figma glyph advance or line-box rounding (*Known web-vs-Figma
artifacts*, below): the per-line advance difference routinely exceeds a whole
pixel. A `< 1` bar reds all of them. **A legitimate residue and a one-`du`
defect live at the same magnitude**, so no bar keyed on |delta| alone can
separate them; the only thing that can is **whether glyph metrics can reach the
row**.

So the bar is **per row**, declared once in the audit and **never in a config**,
with the class read off the **live element**:

| class | bar | when |
|---|---|---|
| `TEXT-ADVANCE` | **1 CSS px** | the element renders text (its box hugs an advance, its position sits on a rounded line box); or the row is a POSITION and a sibling renders text (it is displaced by that sibling's hug); **or the class could not be read at all** |
| `EXTENT` | **0.5 CSS px** | everything else: no glyph metric can reach it, so its only legitimate residue is device-pixel snapping, which is 0.5 CSS px = 1 physical px at dsf 2, the comparator's own measured sensitivity |

**AN UNREADABLE CLASS WIDENS, NEVER NARROWS.** Tightening on ignorance
manufactures findings on exactly the elements the instrument understands least,
and a manufactured finding is spent on the screen rather than on the gate. The
audit's selftest holds that at the run level and at the unit level.

**An explicit per-node tolerance (`audit.tolerance`) still wins outright, in both
directions**, and a node carrying one is not classified at all. It is not made
redundant by the classes: a label row that binds a TEXT element is widened to 1
by its class, so an explicit `0.5` on it can be the only thing still gating a
sub-pixel gap.

**What it buys, and what it does NOT, is printed by every run, because nothing
this kit generates is committed (section 10)**: how many rows sit on each bar.
**A one-`du` defect on a row still above the EXTENT bar remains invisible on that
row** and is caught only where it accumulates onto a row below. That surface is
UNMEASURED here by construction; the instrument for it is the correspondence
kit, which compares integers in physical px at zero tolerance.

**A change to the bar owes red-capability controls on real screens, each
reverted and re-proved green**: take a shipped control's scale-function argument
up by one unit (`du(n)` to `du(n + 1)`) and require its row to red, alone or with
exactly its coupled rows. Each mutation is proved to have reached its subject by
the row moving from delta 0 to delta exactly 1.00, not by the exit code. Before
the change, measure the full |delta| distribution of the rows on the bar over a
named, re-derivable corpus (the screens, the commit, which trees were present and
witnessed, and which were not), so the change can say how many rows moved and
that none went green to red. The install's `CONTEXT.md`, section "The geometry
audit's acceptance bar: TWO CLASSES, and why it is not one number", keeps that
measurement.

### The named residue classes, and the largest one is an INSTRUMENT artifact

Count the residue classes over the same corpus; the install's `CONTEXT.md`,
section "The named residue classes, and the largest one is an INSTRUMENT
artifact", carries its counts. The classes:

- **`WEB-GLYPH-NUDGE`: it can be the largest single class, and it is the
  instrument's own.** A web-only paint nudge (`transform: translateY(...)` on web
  text, correcting where the browser draws a face's glyphs in the line box)
  moves the box `getBoundingClientRect()` returns, while the Figma truth is the
  **line box**. So a nudged text node reads its own `y` at truth **+ the nudge,
  exactly**. Confirm the attribution by reading the computed transform back off
  each element, not by matching the number. Subtract it in the audit table per
  row, where it is declared, and deliberately NOT mechanically: subtracted from
  every nudged row, it enlarges the residue on a nudged row whose residue has
  another cause, a real question this kit cannot answer and must not absorb
  silently.
- **`GLYPH-ADVANCE`**: the class that makes `TEXT-ADVANCE` 1 rather than 0.5.
- **`FIGMA-TEXT-BOX` rounding**: strictly sub-pixel, and it propagates below the
  node (*Figma rounds TEXT-FRAME heights to whole pixels*, below).
- **`DEVICE-PIXEL SNAPPING`**: <= 0.5 CSS px, the only class that reaches a row
  with no text near it, and exactly what the EXTENT bar is set to.

**A STROKE COMPARED AGAINST ONE SIDE IS THE SIDE-AGNOSTIC STROKE BUG, AND ITS
FAILURE HAS THREE FACES.** Comparing a Figma `stroke`/`strokeWidth` against
`border-top-*` only is right for the uniform stroke they describe and
catastrophic for anything else: a component that draws a bottom border only
scores a false FAIL on every screen that carries it, on pixels that are exactly
right: an instrument fault reported as an implementation defect. Face two:
silencing it with a per-property skip is a truth edit wearing a policy hat, and
a gate silenced to go green has stopped being a gate. Face three, the quiet one:
recording the stroke per side in the tree without anything reading it removes
the false FAIL *and* the assertion, so the property becomes UNMEASURED while the
run looks cleaner.

The fix reads the per-side stroke (`strokeSides` + `strokeSideColor` in the
tree) and asserts **all four sides**, colour only where the weight is non-zero
(CSS resolves `border-<side>-color` to `currentColor` on a side with no border,
so asserting it there compares the truth against the text colour). **The zeros
are the half that makes it mean anything**: a drawn-side-only check passes a
component that borders all four edges. Prove it both ways on a real component:
removing the drawn side's width reds that row alone (expected 1, got 0), and
widening it to every side reds the three ZERO rows alone (expected 0, got 1).
The tree validator refuses a node carrying the per-side stroke AND the uniform
one together, because the two assert a top border and a zero top border on the
same element, and one row would then fail whatever the screen does.

**THE PROHIBITION IS ON THE REASON, NOT ON THE PROPERTY PAIR, and it has to be
read that way or it forbids the one thing a per-property skip is for.** What is
banned is skipping a property the engine CAN read, to make a red go away. What
is legitimate is skipping a property that does not EXIST at the address being
measured: a VECTOR's fill is an SVG path colour, so the engine reads the
positioning wrapper's transparent background; a ring drawn as an SVG `<Rect>`
child has no CSS border for the engine to read. Re-derive the live set by
grepping the configs for the skip field, never from a list in prose. **The test
is one question: could the engine have read this property if the app were
wrong?** If yes, a skip is the banned kind. If no, the skip is a hand-off, and it
owes you the name of the instrument it hands to.

**AND "THE ELEMENT SETS NO BORDER AT ALL" IS A PROPERTY OF THE SITE, NOT OF THE
PATTERN: CHECK IT PER SITE.** Two sites of one pattern can differ: one sets no
border width, while another draws a border in its base style and sets it to
**0** in a highlighted variant. At that second address the CSS border is
readable, and `0px` MEANS "the border was removed because the ring replaced it".
The skip can still be correct there (the truth is an INSIDE stroke, which a CSS
border can never equal), but it leaves the REMOVAL unmeasured, so the hand-off
carries that half too: the instrument it hands to asserts the computed border
width is `0px`. **A skip justified by a mechanism that is true of a NEIGHBOURING
site is the banned kind wearing the legitimate one's clothes.**

**A skip's rationale does NOT belong in the tree's style notes alone.** The tree
is ignored, and the truth-baseline witness deliberately does not witness its
notes (its own negative control asserts that), so a rationale kept only there is
dropped by the next re-extraction with nothing anywhere going red, while tracked
files go on citing it. Put it in the tracked config, and let the tree's copy be
a convenience for whoever opens the tree.

**NEITHER IS AN `<svg>` GLYPH'S INK, AND IT IS THE SAME BUG WITH A DIFFERENT
PROPERTY.** A Figma glyph is an INSTANCE carrying a `fill`; the app draws it as
an `<svg>` whose colour lives on the path's SVG paint. Read as
`background-color`, which is what a non-text node's `fill` is compared against,
EVERY glyph in the app reports `rgba(0, 0, 0, 0)`, so a bound glyph node can
only ever FAIL, on ink that is exactly right. All three faces of the stroke bug
are available again: the false FAIL, the skip that removes the assertion with
it, and recording the ink somewhere nothing reads. The fix falls back to the SVG
reading for `fill`, `stroke`, `stroke-width` and a single stroked `<rect>`'s
OUTER radius, the last derived as `rx + strokeWidth/2` **only where the rect's
inset is asserted to equal `strokeWidth/2`**, which is the `strokeAlign: INSIDE`
arithmetic and not an inference. Three properties make such a fallback safe to
land against screens whose ignored trees are not on the machine: it fires **only
after the CSS read has already failed** (so no currently-green row can change);
it keeps the row's canonical property and names the source in a `via` field
(renaming the property hides the row from every name-based filter, the skip list
included); and it **REFUSES** (`AMBIGUOUS`) on a multi-coloured `<svg>` rather
than picking a paint. The control that matters is the one a lazy fallback fails:
a fallback that returns "agrees" unconditionally satisfies every positive case
while turning every glyph colour into a guaranteed pass, so one case must show a
wrong colour still FAILS through it.

**AN EMPTY INPUT'S PLACEHOLDER IS THE THIRD FACE OF THE SAME BUG, AND IT IS READ
THE SAME WAY.** A Figma TEXT node inside a field is often the placeholder, which
the app draws as the `placeholder` of an empty `<input>`; the element's own
`color` is the VALUE colour, which the empty field never paints. After the CSS
read (and the SVG read) has failed, a TEXT node's `color` falls back to
`getComputedStyle(el, '::placeholder')`, only on an `<input>` or `<textarea>`
that is EMPTY and whose placeholder IS the node's own text, with `via:
'placeholder paint'`. Monotone for the same reason. Its controls run the in-page
function against a fake element: it fires, a wrong placeholder still FAILS, and
each fence arm (value, string, element) keeps its row failing unattributed, so
deleting an arm reds its case.

**A SIDE-SPECIFIC STROKE IS NOT A CANDIDATE FOR EITHER KIND OF SKIP.** The
tree records it per side and the audit reads it (above), so the engine CAN read
the property, and a skip over it is the banned kind.

**And such a skip is LIVE, not inert: delete it because it hides a real
assertion, never because it suppresses nothing.** The per-side check routes every
side through the same `border-<side>-width` / `border-<side>-color` skip names a
config would write, so a leftover `border-top-width` entry on a bottom-bordered
component suppresses that node's TOP ZERO ROW, which is the load-bearing half,
since the zeros are what stop a component that borders all four edges from
passing a bottom-only truth. A skip that was inert while nothing read its
property goes live the moment something does: re-read every skip on a property
when the engine learns to read it.

---

## Known blindness register: the ink/cluster route

**The cluster gate cannot see ink-only defects.** The cross-resolution gates'
hotspot gate needs a 20 x 20 window **more than 50 % red**. A squared corner is
~24 CSS px of arc; a font-weight change is a 1-2 px thickening along glyph
edges; a scaled chevron is a hairline. **None can reach half of 400 pixels at
any position.**

**Measured on the install's cluster gate (its `CONTEXT.md`, section "Known
blindness register: the ink/cluster route", carries the run): every ink-only
defect injected, each verified applied by reading the property back from
computed style, was INVISIBLE.**

The honest result is a **floor, not a threshold**: the largest stroke, corner
removal and font-weight step that produce no structural cluster at any width the
gate sweeps. A single detection that a bisect does not reproduce is not a
capability: a crop passed through a height-fitting resampler (one row fewer,
say) can shift a stroke onto a new row, so the **resampler manufactures the
cluster, not the defect**. **An unreproduced detection is NOT a capability of
this gate.**

**A floor is a more decision-grade answer than a threshold anyway**: a threshold
says what the gate rejects, while a floor says what it *cannot* see, which is the
number that tells you whether a re-tune is worth funding.

The gate is **well tuned for the defect it was built for** (a mis-scaled control
displacing a solid block, which an aggregate percentage dilutes to almost
nothing) and structurally cannot see this class.

> **Consequence: a layout-box route reporting `0 RAW-PX` and an ink route
> reporting `0 clusters` DO NOT COMPOSE into "the screen is clean". The ink
> surface is UNMEASURED, not cleared.**

**What a re-tune would take, and why it is not done under time pressure:**
lowering the window's red fraction with a larger minimum structure, or scanning
at 4 x 4 so a hairline can dominate a window. **Each needs its own negative
control against font-raster phase noise**, which is exactly what the 50 %
threshold was buying. A re-tune shipped without that control trades *stated*
blindness for *unstated* false findings, which is strictly worse.

**A figure that moved after a perturbation cycle and never returned, with its
candidate explanations eliminated and the residual unproven, is not quoted as a
number.** Say whether any verdict depended on it.

---

## Known blindness register: the layout-box / extent route

The register above is scoped to the ink/cluster route. This one is its sibling
for the **box** routes: section 3's extent comparison and the geometry audit
(`/figma-screen-reference`'s artifact toolchain, *The pixel kit*). Both measure
**a box, at rest**, and two whole classes sit outside that. Both entries below
were **measured**, not reasoned about; the install's `CONTEXT.md` carries the
measured instances, in the section each entry below names.

### 1. A right box over wrong internals

**Two different hugs can land on the same integer.** A synthetic example of the
shape: a design button hugs `12 + 80 + 12` around a 16 px label with radius 10,
and a shared component substituted for it hugs `14 + ~76 + 14` around a 15 px
label with radius 8. Such a substitute can render **exactly** the frame's box at
the design width, to the pixel, while it is wrong in **four** ways underneath
(the install's `CONTEXT.md`, section "1. A right box over wrong internals",
carries the measured instance):

| Property | Figma frame | substitute component |
|---|---|---|
| corner radius | 10 | 8 |
| label | **16** | **15** |
| horizontal padding | 12 + 12 | 14 + 14 |
| vertical padding | **11 + 11 reported, 10 effective** | none authored: height pinned, label centred |

**NOTHING ANYWHERE STORES THE WIDTH: both sides HUG, and that is what makes the
agreement so much worse than a coincidence.** Figma is
`layoutSizingHorizontal: HUG` and resolves `12 + 80 + 12`; the substitute has no
width and hugs `14 + ~76 + 14`. So this is not a hug matching a fixed value, it
is **two different hugs, over different paddings and different font sizes,
landing on the same integer**. Neither side holds a number anyone could have
compared. The height is the opposite: `layoutSizingVertical: FIXED`, pinned on
both sides.

**And the label's width is not authored either.** A label with
`textAutoResize: WIDTH_AND_HEIGHT` is a *measured glyph advance* for that exact
string in that exact face, not a value a designer typed, and not one that
survives a copy change. The whole box width rests on it. **The coincidence is
fragile as well as invisible**, which is the argument against ever hard-coding
the sum: a literal width would survive the comparison unchanged and break
silently on the next copy edit.

**Figma's reported padding can be a number the frame does not honour: a latent
transcription trap, not a rendering difference.** A frame pinned FIXED at 40 that
reports `paddingTop`/`paddingBottom` of 11 around a label whose line box is 20
would hug to **42**. Figma silently resolves the contradiction by centring,
putting the label at `y: 10`, so the **effective** vertical padding is 10 and the
reported 11 is a number the frame does not honour. An engineer transcribing a
uniform 11 px padding without also pinning the height gets **42, not 40**: same
disease, same invisibility to an extent gate. (A component that pins the height
and centres its label sidesteps it: the right answer by different reasoning,
which is why reading it back off the render would not tell you what the design
says.)

**Which gate can see which:** section 10 classifies `rel.x/y/w/h` and, for
text-bearing nodes, `font-size`. So the label-size difference **is** within the
correspondence kit's reach *when the label node itself pairs*. Radius and
`padding-*` are in section 10's *recorded, never classified* row, and the
ink/cluster route is measured blind to radius and glyph weight. What sees
**none** of the four is the route this register is about: an extent comparison
of the **button box**, where the only quantity classified is the sum the errors
cancel into, and the label is a `HUG` / size-to-content node carrying no verdict
of its own.

**A stale node id is the hazard such a finding is recorded against, and
re-derive rather than paste is the rule it earns.** A comparison table in a code
comment that labels a node INSIDE the frame as the frame (one node standing in
for the frame itself) is wrong with nothing going red. The frame's durable name
is its key in the frame registry (`paths.frame_registry`), which is the
AUTHORITY and the thing to cite; a raw node id written beside it is a copy. **A
partial migration reads as a finished one**: where some sites carry the registry
key and others still carry digits, say so rather than gloss it. **Corroboration
is not how this question is answered**: three copies of one transcription in
three files agree until a freeze re-issues the id and kills all three at once. A
config that RESOLVES the key rather than carrying digits makes that set smaller
by one; one table, read back by a test, beats any number of agreeing copies.

> **A `MATCH` on a hug-content control is a statement about its OUTER BOX and
> nothing else.** Settle the internals by reading the authored values
> (`SOURCE-READ`) or by isolating the label; never let `0,0,0,0` stand in for
> "the control is right". And when **both** sides hug, the outer box is not even
> a comparison: it is two independent sums that happen to agree.

### 2. Transients: a gate that samples at rest cannot see one

> **A gate that samples at rest cannot see a transient, and a self-correcting
> defect is indistinguishable from correct behaviour to every instrument that
> settles before it looks.**

Every instrument in this method settles the screen and *then* looks: the extent
gate, the geometry audit, the pixel routes, and every Playwright spec (they all
wait for a stable state before asserting, which is what makes them
deterministic). A defect that a later effect corrects is therefore already gone
when the first sample is taken, and the reading that comes back is the corrected
one.

**The shape of it**: a sheet that seeds its animated top in a layout effect
gated on a **measured** nav height. Delete that gate as a negative control and
the sheet seeds from an unmeasured nav: it becomes **visible a whole nav height
too low, and re-anchors on the next frame.** That is a real, visible, on-device
defect, of the kind a user notices immediately, and the geometry audit of that
build passes in full. The audit is not broken and its numbers are not wrong: it
measures the sheet **at rest**, and at rest the sheet is correct. The install's
`CONTEXT.md`, section "2. Transients: a gate that samples at rest cannot see
one", carries the measured instance.

**What to do instead: sample per PAINTED FRAME, not once at rest.** A
`requestAnimationFrame` loop installed via `addInitScript` **before any app code
runs**, recording `(opacity, getBoundingClientRect().top)` on a **cold** load,
under CPU throttling (`Emulation.setCPUThrottlingRate`, 8x): the throttle is
load-bearing, because it widens the window between mount and the nav's
`onLayout` enough for a paint to land inside it; without it the negative control
fires intermittently and its silence cannot be told apart from a fix. The verdict
is then `firstVisible.top` against the resting top: equal is clean, different is
`MISPLACED_ON_REVEAL`.

**Three outcomes, never two.** "It did not flash" and "it never ran" are the
same observation to a boolean check, and the second one manufactures the
comfortable answer. A frame sampler needs an explicit **`INCONCLUSIVE`** (subject
never reached, or never visible) and that state must **fail**, never pass. A
sampler that reports `FLASH_OBSERVED` and then `CLEAN` on two consecutive loads of
the *same broken build* is not repaired by a re-run: the repair is throttling, N
loads and the third outcome. **A gate that disagrees with itself is not noise to
re-run past.**

**Two grades of instrument.** Regression-grade, in the install's e2e harness: a
cold-load first-paint test, one throttled load, reporting `INCONCLUSIVE` **as a
failure** when it cannot establish that it saw the subject. Research-grade, where
the install keeps one: N cold loads, screencast frames retained on a finding, a
multi-way verdict, too slow to run as a gate and so kept as evidence rather than
committed as a tool. The install's `CONTEXT.md`, section "2. Transients: a gate
that samples at rest cannot see one", names what it has; reach for a kept probe
when a one-load assertion is not enough, rather than rebuilding it.

**Do not overstate this entry.** It is a limitation of **rest-sampling** geometry
gates, not a reason to distrust the geometry audit for what it does measure: its
resting-position numbers are correct on the broken builds too. **The consequence
is narrow and exact: a green box gate says nothing about the frames before rest,
and that surface is UNMEASURED unless a per-frame sampler measured it.**

---

## Known blindness register: the pixelmatch routes (text colour)

**Every pixelmatch-based check in the kit can pass a text label drawn in the
wrong colour, for two independent reasons.** The full-frame ratio, the hotspot
scan, the per-control isolation diff and the flat-blue gate all read one call,
the differ's `pixelmatch` at `includeAA: false` and threshold `0.1`; the
differ also computes the band the coverage
censuses print. Any other pixelmatch call in the install's tools carries the same
band at its own `0.1`, and a call at `threshold: 0` (one that compares the app
with itself, never with a frame) has none. Re-derive the list of calls by
grepping the kit's roots for `pixelmatch(`, never from a list in prose.

**1. Dilution: each pixel is detected, then averaged away.** The ratio criterion
is a SHARE of considered pixels, and a small label owns almost none of them. A
label in the wrong ink has its glyph cores flagged pixel by pixel (the per-pixel
delta is far above the cut-off), and the count is still a few hundredths of a
percent of the frame, a small fraction of what failing the bar needs. The busiest
20 x 20 window over a thin label stays well under half red, because thin glyph
interiors never fill half a window, so the hotspot scan is blind too. The same
label recoloured **pure red** in the capture can pass every full-frame check. The
ruled UI-only figure does not rescue it: the label is a similar sliver of the
UI-only denominator whatever colour it is drawn in. The blindness is to colour,
not to the area: the same label shifted a couple of CSS px exceeds the
displacement arm. A recolour experiment carries its control: the same recolour
to the app's own ink must reproduce the original count exactly, so the
recolouring adds nothing of its own. The install's `CONTEXT.md`, section "Known
blindness register: the pixelmatch routes (text colour)", carries the measured
instance.

**2. The band: two colours pixelmatch scores as one.** A pixel is counted only
when `0.5053*dY^2 + 0.299*dI^2 + 0.1957*dQ^2 > 35215*threshold^2`, with dY, dI,
dQ the RGB difference in pixelmatch's YIQ coefficients (`colorDelta` and
`maxDelta` in pixelmatch's source). For two neutral greys dI and dQ are 0 and dY
is the level difference, so they are one colour while `|dY| <= 264*threshold`:
**26.4 levels at 0.1.** At 0.1, against a `#333333` ink, every neutral grey ink
from `#191919` to `#4D4D4D` stays under the cut-off at every pixel, so it is
invisible to EVERY pixelmatch check, **the 0-pixel bars included** (per-control
isolation, flat-blue): a 0 there is 0 pixels outside the band, never an exact
colour. The same holds for any two colours that differ by the same number of
levels on every channel, which is a neutral shift: 21 levels apart on R, G and B
scores 0. For any other pair, evaluate `colorDelta` against `35215*threshold^2`.

**3. A state that does not score the element says nothing about it.** A label
that lies inside the status-bar row mask, or under an opaque rect later in paint
order, owns 0 scored pixels in that state. **Read which state actually draws and
scores an element before taking a pass as covering it.**

**What does see it:**

- **The geometry audit's colour row**: the frame fill against the element's
  computed `color`, exact per channel, with no band and no dilution. **Only on a
  BOUND node**: colour rows are made only for a node with a selector, so a label
  declared unbound (no test id, an unbound reason in the config) gets no colour
  row at all. A test id on the label's text element is what puts its colour under
  a check.
- **Glyph-core sampling**, which is not a kit tool: take the commonest colour
  among the capture's ink pixels farthest from the background and compare it with
  the frame's fill. It has no band and no dilution, and it works on native
  captures, where there is no DOM and the device arm reads no colour.
- **The 0-pixel bars, for a colour OUTSIDE the band**, since nothing dilutes
  them: check the count holds over small crop offsets, and falls to 0 once the
  reference is recoloured to the app's ink. Per-control isolation runs only where
  a per-control driver exists for the screen, the flat-blue gate only where the
  screen has a flat-blue config.
- **Not the device pixel arm**, which measures no colour at all (*The pixel
  kit*, the device pixel arm).

> **Consequence: no pixelmatch PASS, UI-only, full-frame, isolation or flat-blue,
> is evidence that a text colour is right. On a text node with no colour row, its
> colour is UNMEASURED, not cleared.**

**What would close the gap, and what would not:** a per-config count of UNBOUND
text nodes, printed by every geometry run beside the bar census, because each
unbound text node is a colour row nobody reads. **Lowering `threshold` is not the
remedy by default**: it narrows the band but moves every pixelmatch verdict in the
kit at once, so it needs its own negative control against font-raster noise, the
same debt as the ink register's re-tune, and it does nothing for dilution.

---

## Known blindness register: the paint-order owner (a non-opaque element over an excluded rect)

**Both pixel arms give a pixel, or a displacement patch, to ONE owner, by ONE
rule**: the differ's paint-order owner function, which the displacement arm
imports. Walk the rects from the top of the paint order down, and the first
EXCLUDED rect or OPAQUE include decides. A non-opaque include is only a fallback;
it never overrides an excluded rect beneath it. The geometry audit sets `opaque`
from the tree: any node whose `fill` is a solid hex at full opacity, with no
check on its type. A container with no fill, a vector group and a translucent chip
are not opaque. **A TEXT node is**: its `fill` is its glyph colour, so its whole
BOX overrides an excluded rect beneath it, including the photo pixels between its
glyphs.

**So a scored element that is NOT opaque, painted over an excluded rect, is
judged by neither pixel arm.** A wrapper with no fill, an icon box or a
translucent chip drawn on a photo or a backdrop is affected. The UI-only
percentage does not count its pixels, and the displacement arm labels its vectors
`EXCLUDED:<rect>`, which prints them but never scores them. An OPAQUE element over
the same rect owns its own pixels and patches, and is scored by both. The same
rule errs the other way for text: a text box over a photo puts the photo pixels
between its glyphs into the scored set of both arms.

**What does see it:** only the geometry audit's box (and its colour and type
rows), and only where the node is BOUND (it carries a selector) and neither it
nor an ancestor is `audit.skip` (the audit does not visit a skipped node's
children). An unbound non-opaque node over an excluded rect is UNMEASURED, not
cleared.

**Why the rule stays:** without the opaque guard, last-wins puts the photograph
under a transparent box back into the denominator, and a live camera feed under a
transparent wrapper can be a large share of the frame. And the two arms must not
disagree about an owner, so the displacement arm takes the same rule rather than
a looser one of its own.

## Known blindness register: the frame repeats itself

**A block matcher cannot tell two copies of one patch apart, and text is full of
them.** The same word on two lines of a paragraph is one patch of ink drawn twice;
two rasterisations of it differ by their sub-pixel phase, and a capture patch on
the second copy can SAD lower against the FIRST copy in the frame than against
its own place. The arm then reads the distance between the lines as the word's
move: a confident EXCEEDS of tens of CSS px from a few vectors on one repeated
word, with in place the local best a few px away. The install's `CONTEXT.md`,
section "Known blindness register: the frame repeats itself", carries the worked
instance.

**Such a vector is labelled `FRAME-REPEAT`**, printed with its SADs, counted in
the features line, drawn in the field, and kept out of the bands, pins and
medians. Both conditions are required:

1. **In place is a local minimum**: no offset within 2 px matches the capture
   patch better than (0,0). A real move slopes the SAD toward it, so a real
   0.5 CSS px move inside repeated content keeps every vote (the arm's selftest
   carries that case, red with this condition removed).
2. **The frame repeats itself at the match**: the frame patch at the match is
   closer to the frame patch in place than that patch is to itself moved by any
   offset within 2 px. This reads the FRAME alone, so a real move to the same
   offset over content the frame does not repeat votes (a case red with this
   condition removed).

The test runs BEFORE the coherence rule: a repeat-matched vector is not evidence
of a move, so it is never the agreeing neighbour that keeps another.

**What it still cannot see:** a real move of repeated content by exactly the
repeat's pitch is the same pixels as no move, inside the repeated region; only its
edges, where the content stops repeating, can show it. And a vector whose patch is
too flat for condition 2 to hold (the frame barely changes under a 1 px shift) is
not labelled: such a vector falls to the coherence rule only when its neighbours
were labelled.

## Known blindness register: a patch's owner is its centre, its match is its texture

**The displacement arm names a vector's owner from ONE pixel and measures it with
the whole patch.** The paint-order rule above runs at the patch CENTRE, while the
SAD compares the whole patch. A patch centred on flat SCORED
ground that also holds a few columns of an EXCLUDED rect has no scored texture
for the match to lock onto, so it locks onto the excluded rect's, and a verdict
that scored it read the excluded content's difference as the ground's move. The
shape: patches in one column, centred in a flat gap a few CSS px wide between two
excluded cards and each holding a sliver of a card's excluded scrim, put a state
at a displacement of several CSS px. The install's `CONTEXT.md`, section "Known
blindness register: a patch's owner is its centre, its match is its texture",
carries the worked instance.

**Such a vector is labelled `UNTEXTURED-SCORED:<owner>`**, printed with the
scored texture on both sides of its match and the excluded rects in its patch,
counted in the features line, and kept out of the bands, pins and medians the
verdict reads. A patch an excluded rect reaches into is labelled only when ALL
THREE hold:

1. **The capture's scored samples are flat.** "Texture" is the arm's one
   definition of a feature: the greyscale standard deviation over the SAD's
   sampling lattice, here over the samples whose paint-order owner is not
   excluded, held to the arm's variance floor, the floor every patch already
   meets to yield a vector at all.
2. **So are the frame's, at the match.** The rects are the FRAME's geometry and
   the capture is read through them, so a scored element that moved into an
   excluded rect's frame box looks excluded in the capture. Read on the reference
   patch the match chose, where the ownership is exact, its texture keeps the
   vote (the selftest's case: a caption moved into a photo's box).
3. **The boundary is the excluded rect's**: the centre's owner is not opaque, or
   an excluded rect in the patch is drawn above it. An opaque scored element
   drawn above every excluded rect in its patch owns its edge wherever it lands
   (a sheet grown 2 CSS px into the backdrop beneath it: a move the UI-only arm
   cannot see either, since those rows are inside the backdrop's box).

Only a patch an excluded rect reaches into is tested, so a run without rects is
unchanged.

**What it still cannot see**, both halves to be measured over every runner
`diff` state the install has (its `CONTEXT.md`, section "Known blindness
register: a patch's owner is its centre, its match is its texture", carries the
counts):

- **Texture touching the excluded edge VOTES.** A scored stroke drawn along an
  excluded rect's edge, and that rect's own anti-aliased edge bleeding one pixel
  into scored-owned pixels, are the same pixels to this rule. Eroding the scored
  set away from excluded pixels, even by 1 px, silences the stroke, which is the
  fix hiding a real move, so both vote, and the artefact survives wherever an
  excluded edge lands off the pixel grid. Count what an erosion would move before
  proposing one.
- **Faint real scored texture under the variance floor, on both sides of the
  match, beside an excluded rect drawn above it, loses its vote**: a wash's
  gradient, a hairline lighter than the floor. That is what a fully scored patch
  with the same texture already suffers, since it yields no vector at all. Check
  that no verdict on record rests on such vectors: with the floor lowered to
  where only FLAT scored pixels can lose their vote, every state must read the
  same displacement and verdict.

**What does see a move there:** the geometry audit's box, for a bound node. A
displacement WITHIN whose band lost its vectors to this label says nothing about
the scored element under them: UNMEASURED by this arm, not cleared.

## Known blindness register: a co-banded group outvotes a smaller one

**The verdict reads one median per BAND, and a band is a full-width strip of the
frame.** The displacement arm cuts the frame into full-width horizontal strips,
takes the median `dx` and `dy` of the scored vectors in each, and rules the
largest band median against the `<= 1.5 CSS px` arm. Two elements drawn side by
side in one strip share that median. When a smaller element moves and a larger
one beside it does not, the larger group sets the band median, and the smaller
element's displacement never reaches the verdict, even when every one of its own
vectors is exact. The printed lines carry each band's median and `n` only, so the
outvoted group is in no line of the output; only the field image (which draws
every kept vector) shows it.

**Measured** (the install's `CONTEXT.md`, section "Known blindness register: a
co-banded group outvotes a smaller one", carries the run): a small button moved by
whole CSS px, in a band dominated by a larger group that did not move, reads
WITHIN at every move, while its own vectors read the true move on most of its
patches. The matcher is not the cause: the whole band moved by the same amounts
reads them exactly. **The rest of the pixel criterion passes the same
captures**: the UI-only ratio stays under its bar and the hotspot scan reports
`none`.

**The same band rule lets ONE vector rule the verdict when it is alone in its
band** (a band with any scored vector at all yields a median). Whether a group
reaches the verdict depends on what else falls in its strip, not on its own size
or agreement.

**What does see it:** the geometry audit's box, only where the element is BOUND,
neither it nor an ancestor is `audit.skip` (which prunes the whole subtree), and
its per-property skip does not drop the coordinate the move is on (`x` or `y`).
An element outvoted in its band that the audit does not reach this way has no
instrument that measures its move: UNMEASURED, not cleared. A displacement WITHIN
is a statement about each band's median, never about every element in it.

## The pixel routes that still earn their place

### The acceptance criterion: it belongs to THIS gate, and to no other

> **UI-only non-AA mismatch < 0.5 % of considered pixels, AND the displacement
> arm shows no coherent displacement > 1.5 CSS px.**

Verify **both** arms. The runner's `diff` mode runs both and prints both, so the
normal route is one command; the differ and the displacement arm by hand are the
same two arms with argv in front of them. A screen shown only one arm has not met
the criterion. A true 0 against a Figma export is unattainable: browser and Figma
rasterize fonts differently, so **layout, geometry and colours must be exact and
font-AA noise is the only tolerated residue.**

**Scope, stated so it cannot spread:** this is the bar for the **full-frame pixel
diff** (the whole state's capture, as opposed to one control), per state, ruled on
its UI-only %, and **0.5 % never applies to anything else.** The other layers have
their own bars, in their own units; do not carry this number across:

| Layer | Its bar | Unit |
|---|---|---|
| Full-frame pixel diff (**this criterion**: the whole state's capture, ruled on its UI-only %) | UI-only `< 0.5 %` + displacement `<= 1.5 CSS px` | % of the UI-only considered pixels (the full-frame % is printed beside it, never ruled) |
| Per-control isolation diff | **0 non-AA mismatched pixels** | non-AA red pixels, with sub-pixel rasterization the one provable exception (step 5 below) |
| Flat-blue full-frame gate | **0 non-AA mismatched pixels** | same |
| Hotspot scan | **`none`** | clusters: each cluster is itself a 20 x 20 window >50 % red, so `none` is zero *clusters*, **never** zero red pixels |
| Extents (section 3) | **exactly `0,0,0,0`** | integer physical px |

**Every pixel bar in this table rests on one `pixelmatch` call at `threshold:
0.1`, so a 0 is 0 pixels OUTSIDE its colour band, never an exact colour**: a text
ink inside the band passes all of them (*Known blindness register: the pixelmatch
routes (text colour)*, above).

**The hotspot scan is a HARD RULE that runs alongside this criterion, not a third
arm of it.** "Verify both arms" means the ratio and the displacement arm. A state
whose hotspot scan does not report `none` is **not scoreable at all**: the
criterion does not get to be evaluated on it.

**THIS DOES NOT CONTRADICT SECTION 3 ("verdict on EXTENTS, not on a pixel
ratio"), AND THE REASON IS THE WHOLE POINT OF CARRYING BOTH INSTRUMENTS.** A
criterion whose boundary with the extent verdict is left blurred gets deleted as
a contradiction while other files go on citing it, so the division of labour is
written out rather than left to be re-derived:

| | **Extents**: section 3, the correspondence kit | **The pixel ratio**: this gate |
|---|---|---|
| Governs | **geometry**: position and size | everything geometry **structurally cannot see**: colour (with a measured blind region on text: *Known blindness register: the pixelmatch routes (text colour)*), shadow, ink, glyph weight, corner radius, gradients, assets: anything that changes rendering **without moving a box** |
| Tolerance | **zero**, integers in physical px | a **threshold**, because the quantity has no exact answer |
| Verdict shape | per element, labelled (`MATCH` / `DRIFT` / `HUG` / ...) | one ratio per state, plus the displacement arm's field |
| Why not the other instrument's shape | a ratio on fractional geometry sits at **99.x % for correct elements** and gives nothing to threshold on: worse than useless | there is no integer to compare: two rasterizers never agree pixel-for-pixel, so "exact" is not a reachable state and a zero-tolerance bar here would be permanently red |

**Two instruments, two jobs, two verdict shapes.** Neither number substitutes for
the other, and a screen shown to only one of them is **UNEXAMINED on the other's
property space**: the rule sections 0 and 10 apply to the layout-box and ink
routes, applied to this pair.

**Compare ALL states of the screen, not just the default frame.** Every canonical
state frame gets its own 2x reference export and its own diff: drive the app into
that state via accessibility-label clicks, screenshot at the UI evidence gate's
default resolution,
diff against that state's reference. **The criterion above applies per state.**
Where a design state is not exactly reachable, document the state delta and
exclude only those pixels from the verdict, never silently.

**INTERACTION WITH THE SANCTIONED EXCEPTION, AND IT IS UNCLOSED.** A screen
shipping an approved deliberate divergence carries expected residue that this arm
counts at full weight, and a single divergence large enough can exceed 0.5 % on
its own. The exception section below rules on **hotspot clusters** (each is
either fixed or is *the* documented deviation) and **does not rule on the
percentage arm**. That gap is real and is not closed here: **report the screen as
exceeding the arm with the approved deviation named and its magnitude quoted: do
not grant yourself a percentage exemption the skill nowhere authorises, and do not
add a region mask.**

**That rule stands on its arithmetic, not on a worked measurement.** A divergence
marker that states its deviation as an area and a mechanism (a pill's area, a
full-saturation colour delta, anti-aliasing at its radius) states no mismatch %
on this arm; whoever first measures one on this arm writes the number in beside
the marker. Re-derive the live markers by grepping the divergence marker, never
from a list in prose: a marker leaves for reasons nobody watches, including the
best one, **the design catching up** (*The marker is a PAIR*, below).

**WHETHER 0.5 % IS MIS-SET FOR TEXT-DENSE FRAMES IS AN OPEN QUESTION, AND
RESTATING THE NUMBER HERE DOES NOT ANSWER IT.** Passes on text-dense frames can
land well above this arm with **zero hotspot clusters**, which asks whether the
verdict should be threshold **plus** hotspot count rather than threshold alone.
**The threshold has not been changed, and this skill does not rule on it here.**
Do not close the question by quietly moving the number. The install's
`CONTEXT.md`, section "The acceptance criterion: it belongs to THIS gate, and to
no other", says where the question is filed and carries its measurements.

**Reading pixel-arm figures, over time and across screens:**

- **A figure measured on a different capture pipeline is a different quantity.**
  After a capture change that moves every pixel (greyscale text instead of the
  machine's subpixel anti-aliasing, a forced device scale factor), a
  re-measurement is a new row, never a re-run of an old one.
- **A figure measured against a different reference is not comparable** with one
  measured against the current reference, however close the two look: a
  re-export (a colour role unified, a frame re-frozen) makes a different file, and
  the witness's checksum says so.
- **This arm can fail to see a colour change that definitely landed**: a small step
  between neutral greys is deep inside the band, while the geometry audit's exact
  colour rows go FAIL -> PASS on the same code. Read that as a coverage fact, not a
  null result: two instruments, two property spaces, a worked instance of section
  0. **Do not compose "the pixel arm barely moved" with anything into "the change
  was cosmetic".**
- **Run a same-code control**: several runs of identical code, paired against
  each other with a same-code identity comparison (pixelmatch at `threshold: 0`),
  read 0 mismatched pixels on every pair, nothing excluded, with that
  comparison's own population, amplitude and detection controls passing on every
  pair, and with runs from each environment paired across environments too. Then
  the figures carry no run-to-run variance and every difference in them is real.
  **A same-code control run entirely inside one environment is green on a
  fixture that moves with that environment**: a fixture that draws a run-derived
  string (a run account's generated name) makes two runs in one environment agree
  while the VALUE depends on the environment. Pin the drawn string to the frame's
  own in the state's seed, so the number is reproducible with no environment
  variable at all.
- **Stability has a reason per screen, and a stable number is not a correct
  one.** A screen is stable because its config pins what it draws (an identity
  class), or because nothing it DRAWS is run-variant, which is not the same as "it
  has nothing to pin": run-variant data in a fixture (a timestamp derived from the
  clock) is inert only while nothing draws it. Content that moves with the wall
  clock is quoted with its time. A stability measurement is a statement about the
  images and the interval it covered, at rest, not about parity with the frame.
- **Never quote a range whose ends are different constructions**: a minimum of one
  construction (a figure with extra hand-typed masks) against a maximum of another
  (a headline figure) is not a range. A figure whose construction no longer exists
  is retired, not adjusted.
- **Quote the considered count beside every percentage**: a chain of figures over
  the SAME considered counts is what shows each move was a numerator move.

**The UI-only number is machine-computed**: the runner derives the rects from the
screen's own reference tree and passes them to the differ, so it is a gate output
rather than a hand-run one. **On a text-dense frame it comes out HIGHER than the
full-frame headline, not lower**, and the mechanism is arithmetic: the residue is
diffuse *across the drawn elements*, while the pixels the metric removes
(background, gaps, the photo) are the ones that were **matching**. Dropping them
shrinks the denominator and leaves the numerator alone, so **UI-only is the
STRICTER number on exactly the frames the open question is about.**

**THE DIRECTION IS NOT UNIVERSAL, AND READING IT AS UNIVERSAL THROWS AWAY WHAT THE
METRIC IS FOR.** Where the residue sits over image regions the rects do not name,
UI-only reads far BELOW the headline. Comparing the two numbers IS the finding:
UI-only **above** the headline says the residue is in the drawn UI; **below** it
says the residue is not. That is a statement a hand-run figure could only assert.
A historical UI-only figure from a hand-authored rect list, or from extra
hand-typed row masks, is a hand-run number: not comparable with a derived one, and
never a "before".

**A screen that cannot be measured on this arm at all is itself a finding.** It is
not scoreable when the hotspot hard rule fires first (a frame that carries no
background, clusters over image regions, an animation's held frame against a
designer illustration, which the rects can exclude as raster content while the
row-only hotspot scan, by design, cannot), and not measurable when the staged
references are a version the app does not ship yet or the screen has no
full-colour reference at all. **Count the scoreable states from the list, never
from a sentence**, and say how few they are: the population behind any threshold
argument is the scoreable states, nothing more. The install's `CONTEXT.md`,
section "The acceptance criterion: it belongs to THIS gate, and to no other",
carries the list and the per-cluster attribution.

### Per-control isolation diff (0 pixels off)

A full-screen diff drowns subtle control errors under photo noise. Every
**control** (button, badge, panel, icon chip, anything that is not the live photo
or dynamic-image area) is verified in isolation:

1. Export the control from Figma as its own PNG (`/figma-screen-reference` owns
   the export traps). If the node is instance-internal, export the smallest
   **placed** ancestor and crop.
2. Capture the same control from the app at dsf 2. Controls drawn over a live
   feed are captured over the **flat-blue feed**. **Crop TIGHT**: a clip bleeding
   into an adjacent control imports that neighbour's diff as huge false
   residue. If a stubborn residue's red bbox extends past the control, suspect
   crop contamination first.
3. The differ at the control's exact pixel size, no mask. An isolated control
   contains no photo -> **0 non-AA mismatched pixels**.
4. Any non-AA red pixel is a real error: **fix it; never attribute an
   isolated-control diff to "noise."** Cross-check fills against the Figma SVG's
   literal `fill="#..."` (rendered crops fool the eye; bbox-corner pixels poison
   naive colour sampling). A 0 does not do that cross-check for you: an ink inside
   pixelmatch's colour band scores 0 here (*Known blindness register: the
   pixelmatch routes (text colour)*).
5. **The ONLY tolerated residue is a proven sub-CSS-pixel rasterization offset:**
   sweep translateX/Y over {+-0.33, +-0.5, +-0.66} and re-diff. If some fractional
   nudge drives the diff to ~0 the residue was pure sub-pixel rounding (allowed),
   but **do NOT commit the fractional coordinate**; the nudge is a diagnostic,
   never a shipped value. If no nudge eliminates it, it is a real error (a
   wrong-weight digit has a shape delta no nudge can close) and **must be fixed**.
   On the flat-blue gate the sweep is its glyph sweep mode: per text node, cluster
   attribution, the nudges (X and Y together, over the 2-D grid of those offsets,
   so a label off on both axes can clear), the node's geometry rows and a
   planted-letter control, with "~0" measured rather than typed. A one-step weight
   change can draw 0 red px once aligned: only a `font-weight` row sees it. A
   NON-TEXT residue (an icon beside a label) is tolerated only where the screen's
   config declares the node and the nudge that clears it is the one PREDICTED from
   the frame's own numbers (the label's box width against its shaped advance),
   never one the grid found; its control is a removed stroke. A nudge does not
   prove the offset it was set to, so the prediction must also lie inside that
   node's own clearing interval, measured on the run in 1/64 px steps; an interval
   wider than one device px is NO VERDICT.

### The hotspot scan: HARD RULE on every diff map

Any 20 x 20 window >50 % mismatched -> extract the region from **both**
screenshots, investigate, and **fix it**. **NEVER write a hotspot off as "fuzzy
image error" or "photo noise"**: the scan catches what narrative review waves
through, such as a wrong fixture photo, a wrong-coloured icon, or
Chrome-versus-Figma space-advance drift. A state's diff is not scoreable until its
hotspot scan reports `none`. It does not see a wrong colour on small text: thin
glyph strokes do not fill half a window (*Known blindness register: the
pixelmatch routes (text colour)*).

**A hotspot on text in a kit capture is not colour fringing.** Every kit capture
draws greyscale text, as a Figma export does (the capture module's rule 5), so
what is left on a glyph is its position, advance, weight or the two rasterizers'
hinting, and the first three are differences to chase. A kit capture whose glyph
edges are red and blue came from a browser launched without those options; the
capture module's census reds a tracked kit file that does so, by name. Do not read
such a cluster as the screen.

### The flat-blue full-screen gate (binary backstop)

Neutralize the photo so the full-frame diff has nothing to hide behind: replace
**every** photographic or dynamic-image fill with the SAME flat colour on **both**
sides, then run the differ full-frame (OS-chrome row masks only). The colour is
`#0000FF` **unless a scrim sits above the surface**, in which case both the Figma
flatten and the app composite the scrim over the blue and the value that lands is
the BLEND: measured, a full-bleed `#00000080` takes it to `(0,0,127)` in Figma AND
in Chrome, both flooring. A check keyed on `#0000FF` alone reports ZERO flat
coverage there, which reads as a broken capture rather than as a scrim, so each
neutralized region carries its own colour (see below). The photo is
byte-identical blue on both sides -> the diff can only show real UI -> **100 %, 0
non-AA mismatched pixels**. Any red is a genuine bug.

- **App side:** a test switch makes the app's live-media sources (a camera feed,
  a photo stand-in) return a solid-blue stand-in. A switch inlined into the
  bundle at build time must be set when the bundle is built, not on the gate's
  invocation. `/figma-implement-screen`'s `stack.flat_feed_env` names the
  switch.
- **Figma side:** the flat-blue reference exports from `/figma-screen-reference`.
- **THE CORNER MASK IS WIRED HERE, AND THE WIRING IS A MANDATORY CONFIG KEY
  (`cornerRadius`) RATHER THAN A DEFAULT.** Every phone frame's root carries a
  corner radius with clipped content, so the flat-blue reference exports with
  rounded corners while the capture is a hard rectangle: four regions of
  guaranteed mismatch against a bar of ZERO non-AA pixels, on a difference no
  code change can close. The gate drives the differ as a CHILD PROCESS and passes
  the config's radius on every state; a flat-blue config DERIVES that value from
  its own tree (with the geometry audit's one-radius function, which REFUSES when
  the states disagree, since one runner applies one mask to all of them) and
  never types it. **A config that omits the key is REFUSED, and a square-rooted
  screen declares `"0 0 0 0"`**: a DECLARED zero, byte-identical in every number
  to having no corner mask, and distinguishable in the census from nobody having
  wired it. Those two states produce identical percentages, so the census is the
  only thing that separates them. **The wiring is re-checked on every state at
  run time**, not assumed: the gate reads the child's corner census back and
  raises INCONCLUSIVE if the differ reports NOT WIRED, or masked at a radius the
  config did not declare, so a dropped flag stops the run instead of quietly
  scoring the corners. **Do not close a corner red by painting the corners in the
  CAPTURE**: that is making a gate green by editing its subject, the same act as
  re-freezing a drifted truth.
- **Run per state, and each state in its own browser context.** A context shared
  across states carries the anonymous identity, its server documents, storage and
  any `page.route` forward, so a state's reading depends on which states ran
  before it: a state can draw a document an earlier state submitted, and read
  differently in a full run than alone. An ordering guard is not a substitute: it
  is a property of a list nobody knows they are editing. The capture module owns
  the rule and the gate applies it to every screen it runs; a gate that bypasses
  the runner opens one context per capture and applies the next rule itself.
- **No screenshot over a pending image.** Every in-viewport `<img>`, CSS
  `background-image` and SVG `<image>` must have loaded (React Native Web draws an
  RN `<Image>` as a background plus a hidden `<img>`, and sets the background
  while still LOADING, so "the style is set" is not "the picture is painted"),
  then two animation frames; and no image may have failed during the state, which
  is recorded at the network level AND in the page, because React Native Web
  removes a failed image from the DOM and a 200 that is not an image (a dev
  server's SPA-fallback HTML) passes the network record. A pending image at the
  deadline or a failed one is INCONCLUSIVE, exit 3, never a capture. An image
  mounted AFTER the `load` event is the case that matters: Playwright's
  `page.screenshot` waits on a document still loading, so a fixture served in the
  initial HTML never exhibits the race at all. The same rule holds on every
  capture path of the kit, not only this gate, through the capture module's one
  settled-screenshot call (where a LOCATOR or `clip` shot waits only on what it
  paints), and on the correspondence kit's reference shot and every painted-box
  shot: `measure` exits 3 on a refusal and writes no measurement. A state whose
  subject IS a broken image declares it.
- **A frozen state can still paint differently per load.** A state held at a
  fixed point of an animation through a capture seam can be byte-stable inside one
  load, yet take one of several rasters across loads; its config opts into the
  capture module's re-raster at rest (rule 3), which the flat-blue config
  inherits, and it then reads one number.
- **The runner is generalized over screens, with a per-screen flat-blue config.**
  Run its selftest first: it needs no stack, and it is the population control that
  separates "the screen is all red" from "the harness is broken". **ZERO STATES IS
  EXIT 3, NEVER `ALL STATES CLEAN`.** The run loop and the closing verdict are both
  computed over the filtered state list, so with that list empty every check in
  between (the missing-reference preflight, the byte witness, the per-state
  verdicts, the INCONCLUSIVE sweep) is a filter over nothing and none of them can
  fire: a mistyped state filter would print `0 states, 0 considered px` and then
  a clean verdict, exit 0. Its corner cases run **on that screen's real
  references**: a declared-zero radius must reproduce the unwired numbers byte for
  byte while printing a DIFFERENT census, a defect inside the mask must not be
  counted (with the mask-off regime control beside it, or the zero only proves the
  defect never landed), and one JUST INSIDE the rounded edge must STILL be
  counted. That last one is what stops the mask being widened until a stubborn red
  goes away.
- **Every other 0-pixel gate is wired the same way**, through its own producer
  call where it does not drive the differ's CLI: it builds the corner mask from its
  reference tree's state root, applies it through the mask module's pair function
  (the one pair-blanking function the differ also uses), hands it to its
  per-region scorer so a region overlapping a corner is scored over what was
  actually compared, and prints the census beside its global number. A flat region
  that reaches into a corner quadrant and owes a LITERAL 0 is why it needs it.

Read the blindness registers above: a 100 % flat-blue diff clears the classes the
cluster gate can see. It does not clear corner radius, glyph weight, SVG geometry,
sub-pixel colour, or a text colour inside pixelmatch's band (*Known blindness
register: the pixelmatch routes (text colour)*).

**AND A CONFIG MAY DECLARE NEUTRALIZED REGIONS (`neutralizeRegions`), WHICH ADD
ONE MORE BLINDNESS CLASS, BIGGER THAN THE OTHERS PUT TOGETHER.** Where a region's
two sides are different pictures BY DESIGN (an animation's held frame against a
designer's illustration), the runner paints a tree-derived rect the same flat
colour on **both** the capture and a working copy of the reference. That is what
makes the rest of the frame scoreable at all, and the price is that **everything
inside the rect is unmeasured, including the rect's own edge and corner radius**,
which lie inside the box. It is a NEUTRALIZATION rather than the region mask this
skill forbids only because it is symmetric, pre-verified on both sides (a region
that is not ALREADY flat is INCONCLUSIVE, never painted over) and post-verified by
a photo-interior check at 0 of N. **Every region carries a `blindness` string
naming what it costs and which instrument still covers it, and the run prints
them: read those before composing a flat-blue result with anything.**

**A REGION ALSO CARRIES ITS OWN `colour` (default `#0000FF`), AND THAT FIELD CAN
ONLY MAKE A GATE REFUSE, NEVER PASS.** The gate writes the declared value into BOTH
images over ONE rect list, so the region interior is byte-identical afterwards
whatever the colour is; the value is load-bearing only in the two pre-paint
checks, and both of those are `INCONCLUSIVE`. So a config that declares the wrong
colour refuses on both sides rather than scoring.

**Its selftest case is per STATE and per REGION, because every coarser cut is
GREEN over a real defect.** Running the case on the first region-declaring state
misses a non-default colour that lives in a later state. Running it once per
DISTINCT colour is worse than it looks: a state declaring the WRONG colour is then
grouped with one declaring the right colour and only the right one is measured,
so the grouping key is the thing under test. And asserting the AGGREGATE flat
fraction across a state's regions is an aggregate that passes when any member
does: with three equal-area rects, one declared at a colour the reference never
draws still reads 66.7 %. The form that holds is **per state, per region, at the
gate's own minimum flat fraction**, never a second literal threshold, which can be
LOOSER than the bar it was meant to pre-empt.

**AND SAY ONLY WHAT THAT CASE ESTABLISHES.** It reads the declared colour back off
the UNTOUCHED reference, which catches a config that has drifted from the
reference it is scored against. It is **not** independent corroboration that the
colour is right: on a screen whose reference was composited from the same
derivation the config declares, a common-mode error in that walk paints the
reference and declares the config at the same wrong value, and the case reads
100 %. The independent readings are the two renderers' own output, and at runtime
only the capture-side pre-check is one.

**AN EMPTY OS-CHROME ROW MASK IS A DECLARED CONDITION, NEVER AN INFERRED ONE.** The
geometry audit derives the mask BY NAME from the tree, so `""` cannot distinguish
*this screen's frames draw no phone chrome* from *this screen's EXTRACTION lost
it*, and the second is real: a screen whose frames draw the status bar and the
home indicator, with a tree that records neither, has its gate score rows every
other screen blanks. Both runners therefore require the config to say WHICH, in a
`noChromeMask` string they print verbatim, and refuse (exit 3) on an empty mask
with no declaration: the per-screen runner's `diff` refuses that STATE (declared
per state, or config-wide), and the flat-blue gate its selftest's mask case. One
function owns the rule, and it also refuses a declaration beside a NON-empty mask,
so a re-extraction that records the chrome retires the declaration instead of
leaving it printed beside a mask that contradicts it. A runner that invents the
comfortable reason states a fact about a SCREEN that it has no way to know. The
audit's selftest proves the rule, and proves that both runners apply it.

---

## The one sanctioned exception: a Figma error the screen deliberately ships fixed

The **design itself** can be wrong. Under the replicate-then-fix rule (`/ui-design`
section 5, the one sanctioned divergence) such a screen ships code that
*intentionally* disagrees with the reference, so **its deviating element is red
in every layer, permanently**. What makes that legitimate is evidence, not
assertion:

- the gates all went green on a faithful **replica** of the error first (that run
  is the proof the deviation is the ONLY difference), and
- the deviation is reported, approved by whoever holds product authority for the
  screen (the install's `CONTEXT.md`, section "Who approves what", names them; a
  skill states HOW, never WHO), and carries the install's **divergence marker**
  at the code site: a fixed literal that code and configs are grepped for, whose
  greppable text is `/figma-implement-screen`'s `exemplars.anchor` (that skill's
  install `CONTEXT.md` gives the full literal), and whose live exemplar is its
  `exemplars.divergence_code_site` and `exemplars.divergence_config_site`. The
  code half states what the frame draws, what the
  app ships and why. Its paired note sits beside the check, in the screen's
  config (a per-property skip under a block of ratified deviations, say),
  carrying the expected delta (its area, the kind of colour delta, the
  anti-aliasing at its edge, and that nothing else on the screen moves) and
  naming what the gate will report. A config half need not repeat the marker's
  literal: grep its key, or follow the code half, which names it.

  **The marker is a PAIR, and both halves must exist.** A pair is lost to DELETED
  FILES, which at least a path grep can see; to a control RETIRED by a redesign,
  which leaves both halves gone from files that still exist; or to **the design
  catching up**: the frame is read and found to draw what the code already ships,
  so the divergence ceases to exist, the marker is correctly deleted, and every
  citation of it is left asserting a false premise, arriving as good news, which
  is why nobody is watching. Nothing detects any of this: no typecheck, no spec,
  no e2e. If you re-point an exemplar, grep the marker AND the values of
  `/figma-implement-screen`'s `exemplars.divergence_code_site` and
  `exemplars.divergence_config_site` across the skills first, never the file
  path alone.

**An unexplained red element is NEVER this exception.** No marker, no replica run,
no approval -> it's your bug; fix it. Never grant yourself the exception to close
out a stubborn element: that is the failure mode this whole skill exists to
prevent.

Mechanically: the hotspot scan **will not report `none`, and must not be made
to.** The hotspot scanner masks rows only: there is deliberately no region mask,
and you must not add one to hide a deviation. Every cluster is either fixed or is
*the* documented deviation, matched by location to its marker. One extra cluster
anywhere else and the state is unscoreable.

---

## Known web-vs-Figma artifacts (reuse, don't rediscover)

- Headless Chromium takes its text anti-aliasing from the machine's fontconfig,
  and on a subpixel machine draws every glyph edge in colour fringes no Figma
  export has -> every browser the kit launches draws greyscale text (the capture
  module's rule 5, `--disable-lcd-text`). Some composited text (a
  `will-change: transform` box; a `translateZ(0)` box with nothing opaque under
  its text) is greyscale with or without the flag. The install's `CONTEXT.md`,
  section "Known web-vs-Figma artifacts (reuse, don't rediscover)", records what
  the capture machine's fontconfig asks for.
- Chrome can draw a face's glyphs higher in the line box than Figma does. The
  correction is a web-only paint nudge, and a nudge moves the box the geometry
  audit reads by the same amount (*The named residue classes*, above), so where
  the install's web build applies a global text-rendering rule (next bullet) and
  a larger nudge would be needed, the typography opts out of that rule instead,
  with the numbers recorded at the site. The install's `CONTEXT.md`, section
  "Known web-vs-Figma artifacts (reuse, don't rediscover)", names its nudge and
  the styles that opt out.
- Chrome's advance for a face differs from Figma's, and **the sign is ramp-,
  screen- and string-dependent** (measured 2026-09-09 and 2026-11-29, on one
  typeface): there is no one-directional narrowing and no percentage rule. Where
  the install's web build draws its text runs and inputs with `text-rendering:
  geometricPrecision` (its `CONTEXT.md`, section "Known web-vs-Figma artifacts
  (reuse, don't rediscover)", says whether it does), that changes the
  QUANTISATION against Blink's default rather than removing a bias: per glyph it
  moves the advance in both directions, by different amounts along the ramp, and
  the sign can flip between two strings at the SAME size and weight, so one
  specimen string does not speak for every string at its step. A word-spacing
  nudge of a fixed amount per space is a constant, not a correction. **So reach
  for an opt-out or a nudge only with a measurement on THAT node at THAT size,
  and record the measurement at the call site.** What a DEVICE draws is not this
  bullet's question, and a web capture cannot answer it: the device's advance is
  measured by the device pixel arm against the frame at the device's scale, so a
  web-only advance residue is read beside that measurement, never argued from.
  The install's `CONTEXT.md`, section "Known web-vs-Figma artifacts (reuse,
  don't rediscover)", names the document that owns its per-ramp and per-screen
  advance tables and the call-site precedent.
- Web safe-area insets are 0, so a web build used for verification must supply
  them (through the app's safe-area context, with defaults for the harness's
  device). **A frame drawn on
  ANOTHER device is measured on that device**: its config declares the device (a
  frozen tree state of a frame drawn on it), the kit reads the two insets off that
  state (the status bar's height, and the device's home-indicator band: identified
  by the component its name names, full width and flush with the frame's bottom
  edge, never a tab bar's item row and never the bar's own home-indicator glyph,
  which can end flush with the edge too; a frame with no such band refuses), opens
  every route with the two insets as query parameters, and refuses a state whose
  page did not apply them. Without it an inset-anchored row measures the harness's
  device against the frame's, and a top-anchored layout fitted to the harness's
  status bar reads green on a frame drawn at another.
- A live-media stand-in (an e2e camera feed showing the frame's own fixture
  photo) scales by `cover`: the small position delta against the design's own
  crop is accepted, **reported** photo-region noise.
- `du(1)` is **not** a reliable probe: where the scale function clamps small
  values away from zero, that clamp and device-pixel snapping dominate a
  sub-pixel separation at a narrow width.
- The comparator's real sensitivity is **+-1 physical px** at dsf 2, for two
  bounded and real reasons: a **vertically centred** text node grows both ways (a
  +1 CSS px height change reports `0,-1,0,2`), and adding a pure **x-transform**
  changes subpixel snapping (`2,-1,0,0` rather than `2,0,0,0`).

### `strokeAlign: INSIDE` vs CSS `borderWidth`: a NAMED CLASS, not a one-off

**Figma's `strokeAlign: INSIDE` consumes NO layout space. A CSS / React Native
`borderWidth` ADDS to the box.** So transcribing a stroked frame's padding
literally is off by the stroke width on every stroked side, every time.

It is worth naming because of **how it presents**: not as one obvious error but as
*several unrelated-looking 1px defects* scattered across a screen, each
individually below the threshold at which anyone investigates, and easily
triaged as separate findings. A synthetic pair of the shape:

| symptom | arithmetic | design |
|---|---|---|
| disclosure row 33 tall | `border 1 + paddingTop 12 + content 20` | 32 |
| icon button 1px right (25 vs 24) | `boxX 20 + border 1 + paddingLeft 4` | 24 |

Both are one cause. The fix is to subtract the border from the padding on the
stroked side (`paddingTop: du(12) - du(1)`, `paddingLeft: du(4) - du(1)`) **and
to say so in a comment at the site**, because the "wrong" literal form is the one
that matches the design values on their face, so a future reader tidying
`du(12) - du(1)` back to `du(12)` will believe they are correcting it.

**Only padding-driven axes are affected.** An axis with an EXPLICIT `height` or
`width` needs no correction: an explicit dimension already includes the border on
both platforms. An input box with an explicit height shows both at once: its
height measures exact while both of its horizontal paddings are off by 1.

**Where to look first:** any Figma node with `strokeTopWeight`/`strokeWeight` and
`strokeAlign: "INSIDE"` whose app counterpart sets `border*Width` *and* relies on
padding rather than a fixed size. The truth JSON records `strokeAlign`, so this is
greppable rather than guessable.

### Figma rounds TEXT-FRAME heights to whole pixels; Chrome quantizes to 1/64

A `HUG`-height text node's Figma height is the **rounded integer** of its line
box, while the browser keeps the fraction. Unhandled, this yields a permanent
sub-pixel `dy`/`dh` on the node and on **everything below it**.

Measured both directions in the same frame, which is what proves it is
round-to-nearest and not a floor:

| node | style | true line box | Figma reports | Chrome reports |
|---|---|---|---|---|
| field label | 14px @ 160% | 22.4 | **22** (down) | 22.40625 |
| input text | 16px @ 160% | 25.6 | **26** (up) | 25.59375 |

`22.4 x 64 = 1433.6 -> 1434 -> 22.40625` is Chrome's LayoutUnit; Figma's 22 is its
own rounding.

**Close the line-height half at ONE place in the app; do not label and carry it,
and do not hardcode a line height either.** Author `lineHeight` through one helper
that takes the font size and the design system's ratio and returns
`du(round(fontSize x ratio))`: the percentage ramp stays at the call site and the
rounding happens once, in the helper. That answers the objection to pinning a
line height (it "forces you to hand-round every other line box to stay
consistent"): nothing is hand-rounded, so the consistency is structural. The
rounding is done at the design width and THEN scaled, because Figma lays out at
the design width. A design that specifies a PIXEL line box rather than a
percentage is still written as that pixel value. The install's `CONTEXT.md`,
section "Figma rounds TEXT-FRAME heights to whole pixels; Chrome quantizes to
1/64", names its helper and the document that owns the authoring rule and its
exceptions.

**What that does NOT close, and is still labelled and carried:** a text frame
whose height comes from something other than its line boxes, and glyph ADVANCE,
which is a separate axis with its own sign per ramp step (*Known web-vs-Figma
artifacts*, above). A sub-pixel `dh` on a text node is therefore a claim that
wants checking rather than a known artifact to wave through.

**Do not confuse it with a `du()` artifact.** At the design width the scale factor
is exactly 1.0, so `du()` is the identity on integers and contributes nothing. A
sub-pixel residue measured at the design width is never `du()` rounding.

---

## Install

**Asks for:** the design file's key and the ids of its current, incoming and
scratchpad pages (the values `/figma-screen-reference`'s config holds, copied
from it); the landing branch; four paths relative to the install root: the
directory holding each screen's committed oracle, map and rationale, the
directory holding the per-screen correspondence configs, the directory whose
`node_modules` supplies the kits' browser and image libraries, and the frame
registry file (a new install creates it holding `{"screens": {}, "nodes": {}}`
and commits it); which screens the method applies to; who approves a
deliberate divergence from the design; any retired scratchpad coordinate that
must be recognised as dead; the repository's ignore rules that cover the
configs and the oracle directory; and where the install's correspondence kit,
pixel kit and UI evidence gate live and how each is invoked, or that the
install has none.

**Writes:** `config.json` and `CONTEXT.md`. `CONTEXT.md` carries the human
layer, each part under a section headed exactly as named here, because this
file cites it by that heading:

- which screens the method applies to ("The project");
- who approves a deliberate divergence from the design ("Who approves what");
- the page names a person finds in the Figma UI and any retired scratchpad
  target ("Figma coordinates");
- the repository's ignore rules ("Repository paths");
- the kit's tools by role, its working output directory, the cross-resolution
  core and the switches, documents and styles its contract names ("The kit:
  this install's tools by role");
- the measured widths (a section whose heading begins "Width guidance");
- the worked instance ("The worked instance");
- each measured instance the method cites, under a section headed exactly as
  the section of this file that cites it: "What a gate needs in order to
  remain auditable", "The pixel kit", "Why the previous gate was blind: the
  pattern not to repeat", "The geometry audit's acceptance bar: TWO CLASSES,
  and why it is not one number", "The named residue classes, and the largest
  one is an INSTRUMENT artifact", "Known blindness register: the ink/cluster
  route", "1. A right box over wrong internals", "2. Transients: a gate that
  samples at rest cannot see one", "Known blindness register: the pixelmatch
  routes (text colour)", "Known blindness register: the frame repeats itself",
  "Known blindness register: a patch's owner is its centre, its match is its
  texture", "Known blindness register: a co-banded group outvotes a smaller
  one", "The acceptance criterion: it belongs to THIS gate, and to no other",
  "Known web-vs-Figma artifacts (reuse, don't rediscover)" and "Figma rounds
  TEXT-FRAME heights to whole pixels; Chrome quantizes to 1/64". A section the
  install has no measured instance for yet is left out, and its absence means
  "none yet".

The artifact toolchain this file reads (the truth-baseline witness, the cache
tool, the geometry audit) is located in `/figma-screen-reference`'s install
`CONTEXT.md`, not here.

**Steps:** none beyond writing the files above.
