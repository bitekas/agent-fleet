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
the classes a browser draws differently from a phone.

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

**The instruments are the install's own.** This skill describes two of them by
their contract: the **correspondence kit**, the install's CLI that measures,
compares and couples (its modes, exits and controls are under *The kit*), and
the **pixel kit**, the install's capture-and-diff harness. Both are optional: an
install without them applies the method by hand, and every rule below still
holds. Where they live, how they are invoked, and the install's UI evidence
gate are named in the install's `CONTEXT.md`, section "The tools this skill
names by role".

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
| `paths.frame_registry` | path, relative to the install root, of the ONE table a FREEZE writes, mapping `<screen>/<state>` to the node id of the frame currently truth for it. An oracle names its row in its own `frameKey`, and the kit's loader REFUSES a config whose oracle disagrees - a freeze re-issues every copied frame's id, and nothing else in this kit can see an oracle still describing a frame that is gone, because every number it compares comes out of that oracle |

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

**This is enforced in code, not in this paragraph.** The correspondence kit's
output root defaults under `/tmp`, and its output guard **refuses** any `--out`
resolving inside **any git working tree**, with no override flag, because this
failure mode only needs the door open once. A second line of defence sits in
the repository's ignore rules, for artifacts moved by hand. *A skill whose prose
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

**The kit's selftest probes all three, and its fixtures are built to FAIL.** A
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
| `<paths.oracle_dir>/<screen>/correspondence.json`: **the resolved map** | **Identity, not numbers.** It records how each Figma node was resolved to an app element (testID, aria-label, tag, full DOM path, resolving rule and confidence), so the binding can be re-executed and re-reviewed without re-deriving it. A code change moves the numbers in `comparison.json` and leaves this file alone, which is what makes a diff of the map meaningful. Re-admitted by name in the repository's ignore rules beside the oracle, and hand-checked before it is committed |

**The guard and this exception are not in conflict, and the mechanism has to be
stated or the exception is unusable.** The output guard refuses a repository
`--out`, so a run always writes `correspondence.json` under `/tmp`; the committed
copy is placed there **by hand, after a human has read it**, which is exactly
the review step the exception exists for. The guard blocks a *script* from
writing into the repository: it was never meant to block a person from
committing a reviewed file, and the ignore rules re-admit this one path by name
so that copy is not silently ignored on arrival.

The first two are not written by the scripts at all. `correspondence.json`
**is** script-written, and is the one generated file whose committed copy is
reviewed rather than regenerated, so when a run overwrites it, **read the diff,
do not commit it blind.**

**Working output goes to `/tmp/figma-correspondence-<screen>/`**: renders,
captures, diffs, `app-measure-*.json`, `du-ratio-*.json`, the element images.
Naming the convention matters: a reader who does not know where a run's
artifacts land invents a location, and the location people invent is inside the
repository.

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
anyone can re-execute at any later date.

**NEVER commit a frozen perturbation proof**: a stored run under `--perturb=`
whose numbers stand as the evidence that the instrument can go red. Not for any
screen. A committed proof file is a *photograph of the instrument working once*:
it cannot fail, it goes stale with no signal the moment the instrument changes,
and it keeps reading as authoritative while it does. It is the same defect as an
oracle that cannot be re-run (the thing this whole skill exists to prevent),
merely pointed at the control instead of the gate. **Satisfy this rule with a
re-runnable control, never with a stored artifact:** the kit's `selftest` proves
the red capability on demand, today, against the code as it actually is.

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
the verification work, and it still leaves pairs that cannot be resolved. **So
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
  four-number delta; with it, the position-resolved pairs fall sharply. Do not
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

Regenerate and read them locally; the renderer writes under `/tmp` and refuses a
repo path outright.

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
width (`/figma-implement-screen`'s `design.frame_width`), so
**`factor(W0) === 1.0` and therefore `du(n) === n` at the design width.** The
install's own definition is named in its `CONTEXT.md`, section "The tools this
skill names by role".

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
width below the cap. Verify it for the install's `W0` at each width used, over
the range of authored values, before relying on it. The math lives in ONE
module, the install's cross-resolution core, which the cross-resolution gates
share (the install's `CONTEXT.md` names it and them). **Require it; never copy
it.** An inline copy can sit twice inside a single file, where no cross-file
search finds it.

**Gate on CLUSTER SIZE, not aggregate percentage.** A single missed literal moves
a whole-window average by hundredths of a percent; only the cluster arm catches
it.

### Width guidance

**Separation** is the instrument's discriminating power: how far apart the two
hypotheses' predictions sit. A `du` extent scales by `factor(W)`, a raw-px
literal scales by exactly 1.0, so separation = `|1 - factor(W)|`. It is the
quantity that makes *"bigger separation is not automatically a better
instrument"* a measurable claim rather than a slogan. Measure the per-width
census (`PURE-DU` / `MIXED` / `SVG-INHERITED` / `N/A`, balancing to the joined
elements times four extents) at each candidate width, and say which width a
result was taken at; take any coverage claim from a run's own census. The
install's measured widths are in its `CONTEXT.md`, under its width-guidance
heading.

- **The primary width sits below `W0`, inside the regime the install's
  cross-resolution gates already sweep, and needs no product change**, so the
  cap is *provably inert* rather than newly disabled. **Prefer the measurement
  with fewer failure modes over the one with the bigger number.**
- **A width near a cap discontinuity is NOT a safe middle.** A container that
  freezes at a capped width (a content column held at `du(W0)` times the cap,
  `/figma-implement-screen`'s `design.content_column_cap_pt`) puts a
  discontinuity in the sweep, and a width within a CSS px of it produces far
  more **false MIXED rows** at high du-share than the primary does, for all its
  larger separation. Bigger separation is not automatically a better instrument.
- **A width beyond the cap (3 x `W0`, say) is a TIEBREAKER FOR SMALL VALUES
  ONLY**: it resolves extents the primary cannot, and that is the whole of its
  warrant; it is not a better primary. It needs the cap removed from the scale
  function. That is an **experiment in a worktree, NEVER committed**, and it must
  be **proven reverted by the running bundle**: an in-page `factor` assertion
  going **red -> green -> red** across the experiment, reading exactly `W / W0`
  during it and failing at the cap after the revert, which is what makes the
  middle number mean anything. An md5, a clean `git status`, and even *"the path
  is absent from every commit on this branch"* are necessary and **not
  sufficient**: every one of them is a claim about **disk**, and none of them
  says what the bundler actually served.

### Two traps, each producing a confident screen-wide FALSE FAILURE

1. **A structural selector under the cap.** A container clamped at its cap
   width **centres** at any larger width, inserting a margin a structural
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
work from. That means neither the current page (`figma.pages.current`, which
mirrors what is shipped on the landing branch (`repo.landing_branch`), and is
the page this kit VERIFIES AGAINST) nor the incoming page
(`figma.pages.incoming`, where new designs land). Delete your own nodes when
done; leave the page itself, which every verification run shares.

That page exists for **per-element comparison exports** (this kit's primary use
of it) and takes the other two classes of tooling write too (flat-blue frame
duplicates, clone-then-rescale of a single node). All three on one page, so a
stray has exactly one place to be found: `/figma-screen-reference`, "The tooling
scratchpad: THREE classes of write, ONE target". And after any node-creating
operation, sweep **both** design pages for strays of your own, not just the page
you think you are on.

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
  care**: on the connector's Plugin-API endpoint `getNodeByIdAsync` returns null
  for a node on an UNLOADED page, which is indistinguishable from deletion, and
  `loadAllPagesAsync` is unavailable, so load every page by hand and run the
  walk with a positive control that resolves and a negative control that does
  not (measured 2026-09-12). The rule ends at the frame registry
  (`paths.frame_registry`), not at a transcription. Layer names repeat within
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
straight from the field to the next control, is the common case.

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
convenience. Whole-vector grouping collapses almost nothing: rows that share
one `dy` each carry a different `dx`/`dw`/`dh`.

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
leaves its target's rect unchanged.

**For a product-edit experiment: red -> green -> red.** The runtime reading is
what makes the middle number mean anything.

**Never let one instrument audit its own work.** An anchor rationale describing
one state inside a harness for another, and a replacement constant that is the
wrong quantity, are each invisible to the party that made it and plain to the
other. **Neither error is findable by the party that made it.**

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
scale. Launched with `--force-device-scale-factor` at the context's dsf, a raw
2.5px border computes 2.5px at dsf 2 and 2.33333px at dsf 3; under Playwright's
emulated `deviceScaleFactor` alone, which lays out and snaps at 1x, it computes
2px at both (a 1.5px border: 1.5px / 1.33333px forced, 1px emulated; measured
2026-12-01). Where the scale function rounds a stroke to the device pixel before
Chromium sees it (`du(2.5)` is then 8/3 at dsf 3), a forced capture at a
phone's own dsf would draw it as the phone does - but a parity canvas at dsf 2
is not that capture. And Chromium draws a typeface at its own advance, which
need not be the phone's. So for those two the instrument is the pixel kit's
DEVICE arm (*The kit*; the install's `CONTEXT.md` names it). It covers those two
and one more cut, a GRAPHIC's ink edges (a vector the app draws at one uniform
scale: each ink run's outer edges, read through the *never recorded* SVG
geometry row as extents, never as its path, its fill or its colour), and
nothing else in this table.

**And the table above is a property space, not a coverage claim: it says nothing
about WHEN the properties are sampled.** Everything here is measured at rest, so
a transient defect is outside the whole table, and a `MATCH` on a hug-content
control covers its outer box only. Both are worked in *Known blindness register:
the layout-box / extent route*, below.

**The runner PRINTS its coverage census and blind-region list on every
invocation.** That is deliberate and it is the section most likely to be deleted
as noise. **Nothing this kit generates is committed** (see the rule at the top),
so there is no standing report to carry the caveat: **the only place it can
reliably reach a reader is the run itself.** Printing it beside the number is
what makes it travel. **And the census must balance**: an extent that appears in
no printed bucket is a defect of the census even when the extent itself is
benign, because **uncounted is not clean**, and a census that does not add up is
the shape of defect this kit exists to remove.

---

## Install

**Asks for:** the design file's key and the ids of its current, incoming and
scratchpad pages (the values `/figma-screen-reference`'s config holds, copied
from it); the landing branch; four paths relative to the install root: the
directory holding each screen's committed oracle, map and rationale, the
directory holding the per-screen correspondence configs, the directory whose
`node_modules` supplies the kits' browser and image libraries, and the frame
registry file (a new install creates it holding `{"screens": {}}` and commits
it); and where the install's correspondence kit, pixel kit and UI evidence gate
live and how each is invoked, or that the install has none.

**Writes:** `config.json` and `CONTEXT.md`. `CONTEXT.md` carries the human
layer: which screens the method applies to, who approves a deliberate divergence
from the design, the page names a person finds in the Figma UI and any retired
scratchpad target, the repository's ignore rules that keep the configs and the
oracle tracked, the tools this skill names by role, and the worked instance.

**Steps:** none beyond writing the files above.
