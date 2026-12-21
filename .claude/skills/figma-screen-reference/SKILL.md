---
name: figma-screen-reference
version: 1
description: >
  Extract a screen's design truth from a Figma design file into persisted
  artifacts - component tree JSON, verbatim SVG asset exports, 2x reference
  PNGs (incl. flat-blue variants), wireframe render, and a generic-components
  map - and own the intake of a design into the build: the two-phase FREEZE.
  For an install whose screens are built from a Figma file through the hosted
  MCP connector (figma-workspace) and staged by ui-design. Load BEFORE
  implementing, reskinning, or auditing any screen against Figma, and when a
  designer updates a frame (re-extract + tree-diff). ALSO load before
  exporting or RE-exporting a SINGLE node as an asset, even when no screen
  extraction is involved - the export traps live here (download_assets
  contaminates and can never produce transparency; the transparent-export
  recipe is silently WRONG for a clipped node; a node whose render bounds are
  null draws nowhere and exports as a successful-looking 149-byte 1x1; a
  rescale that did not take ships a 1x PNG under a 2x filename; and a chrome
  layer not excluded by its DO_NOT_EXPORT marker bakes into the artwork), and
  each looks perfect in review. Every one of them is a SUCCESS THAT IS NOT A
  SUCCESS, so each carries an assert the caller runs rather than a warning the
  caller reads - including the image-fill gate, where upload_assets reports
  success whether or not it bound anything, placedOnNodeId is the only
  receipt, and a clean run is NOT evidence the trap is gone, and the text-edit
  gate, where a write needs the design font to resolve in Figma's hosted
  sandbox. ALSO load before ENUMERATING a frame's nodes to decide what a
  design does or does not contain - "does this frame have the label / the icon
  / the node": on a page loaded with loadAsync alone, the findAll family
  reports only the subtrees already resolved, with no error and no marker
  (measured 2026-09-16: 0 TEXT nodes where a recursive children walk in the
  SAME call found 11), so a plausible SUBSET reads as a finding about the DESIGN rather
  than as a broken instrument; the assert is to count both ways in one call,
  findAll first, and act on the walk. Owns the FREEZE, inside ONE file, from
  the incoming page (where new designs land) into the current page (the mirror
  of what is shipped on the landing branch), performed when implementation
  STARTS and every blocker is resolved, so the design cannot move mid-build:
  mark the superseded frames, copy the new ones in at the foot of each
  screen's column wearing the in-build mark until the work lands, rebind their
  instances to masters on the current page, record their new ids, report the
  mapping and STOP; delete only on the design-file owner's confirmation, then
  implement only on the code-change authorizer's, and always BUILD from the
  current page. Before any frame already on the current page is deprecated or
  deleted, the whole page is cloned to a dated backup page and moved into the
  backups document; a later same-day backup replaces the earlier one only when
  no frame the earlier one holds is gone from it. The predicate deciding WHICH
  copy phase 2 deletes must test a property THIS task's edit introduced, never
  the mark and never one borrowed from an earlier task. A screen the new
  design DROPS is marked the same way and reported separately - as a ROUTE
  DELETION when it has a live route. Also owns the rule that editing a shared
  component master is a change to the current page itself; the page
  coordinates, held as config keys and resolved BY ID, NEVER BY NAME; the
  Figma link template for naming a node to a person; the caveat that a frame
  on the current page the landing branch has never implemented is DRIFT to
  report; the bug-versus-feature test; the harness traps (the MCP tools
  missing from a session, a team that cannot write, stray frames from
  upload_assets and clone()); and the screen-number to node-id resolution
  recipe, including the disambiguation rule for a number carrying MORE THAN
  ONE frame, where picking the wrong one produces no error. The practice it
  binds - the three stages, the freeze, screen numbers, ids versus names as
  links - is ui-design's; load it with this skill, which outranks it.
requires_install: false
---

# Figma screen reference extraction

Produces the **truth artifact set** for one screen. Consumers: `/figma-implement-screen` (writes code from it), `/verify-screen-vs-figma` (audits against it). This skill only READS the codebase (for the components map); it never writes app code.

**Scope.** This skill is for a project whose screens are built from a Figma
design file, with an agent reaching Figma through the hosted MCP connector
(`/figma-workspace`, its section 2) and staging the work through `/ui-design`.
It describes Figma and its plugin API; it does not generalise to other design
tools.

The design practice these procedures implement - the three stages, the freeze,
screen numbers, ids for machines and names as links for people - is
`/ui-design`; load it with this skill. Where the two differ, this skill outranks
it. Who holds each role this file names - the design approver, the design-file
owner, the code-change authorizer - is the design map's (`/ui-design`'s install
`CONTEXT.md`, the table under "Design map"); what each may ask of an agent is
still the agent's charter.

**Values live in `config.json`; the local human layer lives in `CONTEXT.md`.**
This file names no page name, node id, file key, person or absolute path. Where
it needs a concrete coordinate it names the config key, so that an adopter
replaces two files and never edits this one. `CONTEXT.md` sections are cited
here by their heading; an install may number them. The two marks a frozen or
retired frame wears are the design map's `In-build mark` and `Superseded mark`
rows, called here the **in-build mark** and the **superseded mark**; the
examples below write them `IN BUILD - ` and `MARKED FOR DELETION - `, and every
procedure uses the design map's text, character for character, trailing space
included.

**Two tools this skill describes are the install's own, and optional.** The
**page-move harness** moves a page between two Figma files by driving the
editor's own copy and paste; the **artifact toolchain** (`artifacts.tools_dir`)
validates, witnesses and renders the extracted artifacts. This file states
what each must do, as a contract: inputs, modes, exits and controls. The
install's `CONTEXT.md` names where each lives and how it is invoked ("The file
and its pages" for the harness, "The artifact toolchain in this repo" for the
rest). An install without one does the same steps by hand, with the same
checks.

## Figma coordinates (single source of truth)

**THERE IS ONE FIGMA FILE (`figma.file_key`), and the freeze happens INSIDE
it**: from one page to another.

The three stages, the freeze between the two live pages and the reverse
direction are `/ui-design` sections 1 and 2; this section binds them to this
file's pages: drafts `figma.pages.drafts`, approved `figma.pages.incoming`,
implemented `figma.pages.current`.

**The two live pages, and what each one MEANS.** Both are referred to here by
their config key and their role, because the id is the identifier and the name
is only a label:

- **The INCOMING page (`figma.pages.incoming`) - where new designs LAND**
  (`/ui-design`'s approved page).
- **The CURRENT page (`figma.pages.current`) - the current version on the
  landing branch (the branch work lands on, which the install's `workspace`
  convention names: `fleet settings conventions.workspace`; this skill holds no
  copy)** (`/ui-design`'s implemented page). Changing that branch changes what
  "drift" means for this page.

**A third page sits UPSTREAM of both: the DRAFTS page (`figma.pages.drafts`) -
where an AGENT'S designs are authored.** A design approver
(the design map names who holds the role; `CONTEXT.md`, "The people", says whom
an agent asks) approves a draft there, and only then does the agent MOVE the approved frame to
the incoming page - moved, not copied: `appendChild` reparents a node across
pages, so the frame keeps its node id and every reference to it stays live. A
draft that is superseded or rejected is deleted by the agent on the design-file
owner's word, never on the agent's own judgement, and a draft no design approver
has ruled on stays where it is.

| Movement | Mover | On whose word |
|---|---|---|
| drafts -> incoming (move, same node ids) | the agent | a design approver's approval of that draft |
| delete a draft | the agent | the design-file owner's word - never the agent's own |

A designer may also place a design on the incoming page directly, skipping the
drafts page.

### A PAGE IS IDENTIFIED AND RESOLVED BY ID, NEVER BY NAME

The rule and its reason are `/ui-design` section 4 ("Resolve a page, section or
frame by id, never by name"); below is how this skill binds it.

**This is why the config keys are `incoming`, `current`, `drafts` and
`scratchpad` and not `page_a`/`page_b`:** a reader must be able to tell which board is which from the
key alone, precisely because the name cannot be trusted to tell them.

**Re-derive the page id <-> page name map at the start of every engagement**, by
iterating `figma.root.children` in a read-only `use_figma` script; **never** from
`get_metadata` with no `nodeId`, which under-reports the page list silently (the
enumeration warning below owns that). `CONTEXT.md` ("The file and its pages")
records the install's page names, each with its link, and how often they move -
read it before you hand a name to a person, and never in place of resolving by
id.

### The counterpart: node ids are for RESOLUTION. Names and links are for HUMANS.

Naming a node to a person is `/ui-design` section 4. Below is the link
template.

**Link template**: the URL uses a **DASH**, not a colon, in `node-id`:

```
https://www.figma.com/design/<figma.file_key>/<figma.file_url_slug>?node-id=<id-with-dash>
```

So a page whose id is `<a>:<b>` is written to a person as the page's **name**,
hyperlinked to that URL with `node-id=<a>-<b>`, never as `<a>:<b>`. The
colon-to-dash substitution is the whole trap: the id resolves fine everywhere
else, so a link built with the colon simply fails to select anything and looks
like a bad id rather than a bad URL.

**Where ids still belong, unchanged:** agent-to-agent artifacts and machine
inputs - work orders, `reference-tree.json`, truth baselines, components maps,
memory files, script constants, and `config.json` itself. Those are read by tools
and agents, resolution must be exact, and a name is the thing that silently
moves. **This rule changes what an agent WRITES TO A PERSON, not what it resolves
against.**

**It applies to every human-facing surface:** chat messages, PR and commit
bodies, design-finding docs, screenshot annotations, and any report handed to
anyone on the team.

### Telling the two boards apart: by PAGE ID, and NEVER by content

Both live pages carry a section with the same canonical name
(`figma.sections.canonical_name`), and their contents overlap heavily, so the
tempting shortcut is a **content discriminator**: "the board with the new
screens on it is the incoming one", "the board that still has the dropped
screens is the current one". **Do not write one down, and do not act on one.** A content
discriminator is a statement about the *difference* between the two boards, and
the freeze procedure below exists precisely to **erase** that difference, one
batch at a time. It goes stale the moment a freeze runs, and - like every other
trap on this file - it goes stale **silently**: it keeps returning an answer, and
the answer becomes the wrong board.

Both halves of such a discriminator - *"these screens exist only on the
incoming page"* and *"the current page uniquely retains those"* - can be true in
the morning and false by the evening, from one ordinary freeze that copies the
first set in and deletes the second. Each reading is correct when taken, which
is why none is written down as a roster. This is one instance of the general rule stated below - **"do not
hardcode a roster of a board that renumbers"** - which owns the reasoning; a
discriminator is just the most seductive form of it, because it looks like a
technique rather than a cached number.

**The durable form: resolve the page by ID** - `figma.pages.current` is the
current version on the landing branch, `figma.pages.incoming` is where new
designs land - **then take that page's canonical section, never a document-wide
lookup for a section by that name.** Ids are the stable half of every coordinate
on a Figma file. Names move, and rosters get frozen away.

### The canonical section, and why a name lookup for it is ambiguous

**Extract only from the canonical section (`figma.sections.canonical_name`) on
the current page (`figma.sections.current_final`).** Two independent traps sit on
that name:

- **BOTH live pages have a section with that exact name.** A document-level or
  file-level lookup for it is therefore **ambiguous and silently wrong**: it
  returns *a* match, with no error and no marker saying which board. **Scope by
  PAGE ID first, then take that page's section** - never the other way round.
  This is the sharpest single reason every page reference is written id-first.
- **It is NOT the file's only section, and other pages carry sections whose
  names read as canonical** - including, on a file whose canonical section was
  renamed, the name it used to have. A document-wide search by section name will
  happily return a **superseded** board and every pixel gate will pass against
  the wrong design. `CONTEXT.md` ("The file and its pages") lists the ones the
  file carries.

**Section ids get re-aliased by renames**, so do not trust a recorded
section id by name: **re-derive the section->name map from `get_metadata` on the
page at the start of every extraction**
(`grep -oE '<section id="[^"]+" name="[^"]+"'`), and treat any node outside the
current canonical section as out of scope unless the user explicitly says
otherwise.

**A document-wide name sweep is NOT a uniqueness check.** On a file that has
been migrated or that keeps scratch pages, a legacy-numbered screen carries
several copies as normal background, while a number created after the migration
returns exactly one - so "exactly one node named X" proves uniqueness *only* for
a post-migration number and proves nothing for a legacy one. **Compare against
another number from the same era, not against zero**, or the control is vacuous
by construction. The count is higher again for any screen that exists on both
live boards: a frozen screen legitimately has a copy on the incoming page AND on
the current page. Never read that pair as a duplicate to reconcile. `CONTEXT.md`
("The file and its pages") carries the file's measured baseline.

### The current page is meant to mirror the landing branch: measured drift on it is a FINDING, not the model

The only legitimate gap between the current page and the shipped code is a
**freeze in flight**: frames copied in from the incoming page at the start of an
implementation that has not landed yet - and that gap closes when the work
merges.

**Anything else on the page that the landing branch has never implemented is
DRIFT, and drift is reported, not absorbed.** Frames get authored or copied in
ahead of the code. **Do not assume a recorded measurement of drift still holds
and do not assume it has been cleaned up** - re-derive live, and when you find a
frame on this page with no counterpart on the landing branch and no freeze behind
it, **report it to the code-change authorizer**; do not silently treat it as owed
work and do not delete it. (`CONTEXT.md`, "Measured drift on the current
page", records the last measurement, dated.)

Two consequences follow and both bite:

1. **Read a page<->app difference as a QUESTION, not as a verdict.** It is one of
   three things: work this task just froze and has yet to build, work someone
   else froze and has yet to land, or drift. Only the first two are owed, and
   both wear the in-build mark. There is no second board to cross-check against -
   the cross-check is the running app plus the freeze record.
2. **It bounds the per-task parity gate.** The Figma parity gate of the
   install's `definition_of_done` convention (`fleet settings
   conventions.definition_of_done`), where it has one, proves *the screens and
   states in its scope* - the tester's step sheet plus the screens the task
   froze or moved - against what shipped. It **cannot** be widened into "the whole page matches
   the app", because other tasks' freezes are in flight on the same page and
   pre-existing drift is not this task's to answer for. A task owns its scope; a
   full-page audit would hand it everybody else's. This is the mechanical reason
   the gate is scoped per task, not a scheduling convenience.

### The tooling scratchpad: THREE classes of write, ONE target

**The scratchpad page (`figma.pages.scratchpad`) is where agents generate
per-element exports for comparison purposes.** That is its primary purpose. It is
*also* the single sanctioned target for every other Figma write the install's
tooling makes
- there are three classes and only three, and they are enumerated here so nobody
has to infer the boundary from a recipe:

1. **Per-element comparison exports**: *the primary purpose*. A single element
   exported on its own so the app's rendering of it can be diffed against the
   design's (`/verify-screen-vs-figma`'s per-control isolation work).
2. **Flat-blue frame duplicates**: a screen duplicated with every image fill set
   to `#0000FF` and exported at 2x, feeding the verify skill's flat-blue 100%
   gate (artifact 3 below).
3. **Clone-then-rescale of a single node**: the only route to a **transparent**
   export above 1x, together with its clipped-node variant that rebuilds the clip
   in a frame you construct (artifact 2 below).

**Why one page rather than a convenient scratch page per recipe:** one sanctioned
write target means the question *"is there anything on a design page that should
not be there"* has a **single answer**, and a stray is findable in one place.
(The drafts page (`figma.pages.drafts`) is not a second tooling target: it takes
DESIGN frames an agent authors, never a tooling export, and a tooling write there
is a stray exactly as it is on any other design page.)
Scattered scratch pages turn every stray into a search, and a stray that lands on
a design page is indistinguishable, to the next person who opens the board, from
a deliberate addition. Both stray traps documented further down this file
(`upload_assets`, `node.clone()`) drop their node on the session's current page,
which by default is the CURRENT page - the board engineers transcribe
pixel-perfect.

**Clean up your own nodes; never the page.** It is shared with every other
verification run in flight, so deleting the page takes their scratch with it.
Filter each page's children for your own session's node-id prefix and expect zero
on the design pages - that check needs no baseline (see the stray-sweep note
below). **A prefix hit is a candidate, not proof of ownership** - prefixes are
allocated file-wide, so confirm by name and content before deleting anything.

### "Retired" is a POLICY status, not an access one

A design file the install has moved away from is listed in
`figma.retired_file_keys`. **Some of those are still READABLE and WRITABLE.**
That is the whole reason this note exists: an agent carrying a stale coordinate
can still open such a file, still write to it, and still get a clean success
back, and will conclude it accomplished something. Nothing about the failure
looks like a failure.

**If you find yourself pointed at a retired file key by any document, memory or
work order, that document is stale** - re-point it at `figma.file_key` rather
than following it.

### A file migration re-issues EVERY node id

When a design file is copied to a new file rather than moved, **every node in the
new file gets a fresh id prefix**, so every node id written down anywhere - in
the repo, in agent memory, in an old transcript - is dead. Pages can be the
exception and keep their ids, which is exactly what makes the failure confusing:
some coordinates keep working.

**A node id whose prefix predates the last migration is historical provenance,
never a live pointer**: re-resolve it against the current file before using it.
`CONTEXT.md` ("Retired files") records the install's migration, the dead
prefixes, and the coordinates that were re-measured after it.

**THE REGISTRY IS THE ONE PLACE A STATE FRAME'S ID IS WRITTEN, AND THAT IS
WHAT BOUNDS THIS BLAST RADIUS.** Without it, "every node id written down
anywhere" is literally the exposure: a migration - or an ordinary freeze, which
re-issues an id per copied frame - invalidates hand-transcribed pointers across
configs, baselines, oracles, code comments and skill prose, and nothing reads
any of them back. The frame registry (`paths.frame_registry`, owned by
`/verify-screen-vs-figma`; `CONTEXT.md`, "The artifact toolchain in this repo",
carries the install's path) holds one row per `<screen>/<state>` and everything
else cites the **key**. So a migration is an edit to ONE table, and the
citations that must change are the ones a probe can enumerate rather than the
ones somebody remembers.

Two rules follow, and they are the whole convention:

- **A LIVE pointer cites the key in backticks** - frame
  `` `<screen>/<state>` `` - never the digits. (Naming a frame to a PERSON is
  still name-as-link, unchanged: the key is what an agent and a tool cite.)
- **A HISTORICAL citation keeps its digits and carries the literal marker
  `FIGMA-HISTORICAL` on the same line.** Do not rewrite evidence: a measurement
  is anchored to the node it was taken at, and stripping the id destroys the
  record while the sentence goes on claiming one. The marker is per LINE and
  UNSCOPED - it pardons every id on that line, forever - so put it on a line
  whose ids are ALL historical, and never on one that also carries a live
  pointer.

Both are read back by the install's registry probe, where it has one (the
install's tooling index names it): an unmarked citation of an id the registry
records as DEAD is a finding with file:line, and everything not yet migrated is
counted and pinned, so the backlog can only move deliberately. With no probe,
nothing reads the two rules back, and a dead id is found only when something
resolves it.

### Enumerating PAGES: `get_metadata` with no `nodeId` under-reports, silently

Measured on the hosted MCP connector (2026-08-10, 2026-08-18 and 2026-08-19):
`get_metadata` called with **no `nodeId`** returned a **2-page** list for a file
holding an order of magnitude more, and presented it as complete - no
truncation marker, no error. It has also returned a **single** page.
(`CONTEXT.md`, "The file and its pages", carries the install's dated readings;
the count of pages the file happens to hold is deliberately not recorded
anywhere.)
**A page's absence from that result is therefore NOT evidence the page is
absent**, which is the same failure shape as
`getNodeByIdAsync` returning `null` for an unloaded node and being read as
"already gone". Read as complete, it puts a **node id that never existed** into
a coordinate table, where a plausible prefix lets it survive review.

**To enumerate pages, iterate `figma.root.children` in a read-only `use_figma`
script** and print `id` + `name` for every child. The screen-resolution recipe
below is **unaffected**: it calls `get_metadata` **with** the page `nodeId`,
which is the reliable form; only the no-`nodeId` call is broken.

### Enumerating a FRAME'S NODES: the `findAll` family reports only what is already resolved

The section above is about enumerating PAGES. One level down, the same shape
bites harder, and `page.loadAsync()` does not prevent it.

**Measured 2026-09-16 on the hosted MCP connector**, on a frame on a page that is not
`figma.currentPage`, after `await page.loadAsync()` and nothing else:

| call, in one script, in this order | TEXT nodes |
|---|---|
| `frame.findAllWithCriteria({types:['TEXT']})` | **0** |
| a recursive `children` walk on the SAME node | **11** |
| `frame.findAllWithCriteria({types:['TEXT']})` again, unchanged | **11** |

All 11 were instance-internal (`I`-prefixed). Nothing errored, nothing marked the
first result short, and the only thing that happened between the two identical
calls was the walk - **accessing `.children` resolves the subtree, and the same
call then sees it.** A separate run against the same frame returned **4 of the
11** rather than none, dropping the seven inside one auto-layout stack, which is
the same behaviour at a different point of partial resolution.

**THE SUBSET IS THE DANGEROUS SHAPE, AND IT IS WHY THIS IS NOT JUST "RUN IT
TWICE".** An empty result reads as a broken instrument: nobody believes a screen
frame has no text, so it gets re-run. **A plausible 4-string subset reads as a
FINDING ABOUT THE DESIGN** - *this frame has no such label* - and that is the
direction that ships. The caller does not re-run it; the caller acts on it, and
everything downstream agrees, because every downstream artifact measures against
the reference the short read chose. Same family as the wrong-frame and wrong-page
traps above: the instrument does not fail, it answers a question you did not ask.
Acted on, it kills a write whose precondition was in fact satisfied.

**What the measurement establishes, and what it does not.** That the result
tracks resolution state is measured, in one script, both directions. **Why those
subtrees are unresolved is NOT established** - nobody has read Figma's plugin-API
source, and the vendor documentation describes no such behaviour: for
`"documentAccess": "dynamic-page"` it states that `loadAsync` is what a plugin
"must first call ... to access this function" on a `PageNode`, and gives no
condition under which the call returns fewer nodes than match the criteria. Two
narrower explanations are **excluded** by a control run in the same session: on
`figma.currentPage`, an untouched frame's `findAllWithCriteria` agreed with the
walk exactly and included an `I`-prefixed node with no prior descent - so this is
neither "the call is blind to instance internals" nor "the call is simply
broken". Anything beyond that is a hypothesis; do not write one down as a cause.

**THE ASSERT: count the frame BOTH ways in ONE call, `findAll` FIRST, and refuse
to act on a disagreement.**

```js
const frame = await figma.getNodeByIdAsync('<frame id>');
if (!frame) return JSON.stringify({ verdict: 'NO VERDICT - frame did not resolve' });
let p = frame; while (p && p.type !== 'PAGE') p = p.parent;
await p.loadAsync();
// ORDER IS LOAD-BEARING: the walk resolves subtrees, so running it first
// repairs the very call you are trying to measure and the check passes vacuously.
const found = frame.findAllWithCriteria({ types: ['TEXT'] });
const deep = (n, acc = []) => { if ('children' in n) for (const c of n.children) {
  if (c.type === 'TEXT') acc.push(c); deep(c, acc); } return acc; };
const walk = deep(frame);
const ids  = new Set(found.map(n => n.id));
return JSON.stringify({ found: found.length, walk: walk.length,
  verdict: walk.length === 0 ? 'NO VERDICT - nothing reached'
         : found.length === walk.length ? 'agree' : 'findAll IS SHORT - use the walk',
  missing: walk.filter(n => !ids.has(n.id)).map(n => `${n.name}: ${n.characters}`) }, null, 2);
```

**A `findAll IS SHORT` verdict means the WALK is the answer** -
never the reverse, never the smaller number. **Both numbers are FLOORS, so
an `agree` verdict is not a completeness proof**: `figma.skipInvisibleInstanceChildren`
is `true` on the connector's `use_figma` (measured 2026-09-16) and a node
hidden by an instance override is absent from `children`, from `findAll` and
from `query` alike, so no read route there counts it.
Agreement buys only that your two instruments have not diverged. **And two
ZEROS are not a pass, which is why the snippet emits `NO VERDICT` rather than
`agree` for them** - `0 === 0` is what a mistyped id, a frame resolved on the
wrong board or an unreachable node produces, so it reports that the harness ran
and nothing about the subject. A boolean cannot say *I do not know*, so do not
return one. When the walk itself comes back empty, run the positive control from "A
NAME IS NEVER AN IDENTIFIER" below - an instrument that has never returned
anything has not been tested. When you are looking for a SPECIFIC string, assert
that node is present by name or `characters` rather than trusting any count.

**Do not "simplify" this to the single `findAll` call, and do not reorder it.**
Deleting the walk leaves a check that still runs, still passes, and can no longer
fail: it degrades to `found.length === found.length`, which is true on exactly the
reads this assert exists to catch. Moving the walk above the `findAll` does the
same thing more quietly - the second measurement then reports a subtree the first
measurement resolved, so the two agree by construction.

**The remedy is the recursive `children` walk. `setCurrentPageAsync` is a second
thing that has been observed to restore a full result, and it is NOT the
recommendation** - use it where the page must be current anyway (a write), not to
repair a traversal. Three reasons, in order of weight:

1. **The walk is a read; `setCurrentPageAsync` is a write to session state.** It
   moves the file's current page, and `figma.currentPage` is where an unqualified
   `clone()` and every `upload_assets` call drops its node - defaulting to the
   page that mirrors the landing branch. A traversal that repairs itself by moving
   the current page arms the stray-frame trap for whatever runs next.
2. **The walk carries its own evidence.** It hands back the node list that proves
   the `findAll` was short. `setCurrentPageAsync` hands back another `findAll`
   result, which you have to trust for the same reason you could not trust the
   first one.
3. **The walk is measured against the shape that ships.** It returned the full 11
   on the frame that read as 0, in the same call. `setCurrentPageAsync` is
   measured against the empty read only, and a subset is precisely the case where
   nobody would know to reach for a remedy.

### A Figma COUNT committed to a repo is stale the moment a renumber happens

**Every Figma measurement written down carries the date it was taken and the
instrument that took it** - and a count older than the last known renumber is not
evidence of anything.

This is not a tidiness rule. An undated roster, stale by two renumbers, compared
against a live measurement of another board reads as **the two boards
diverging**, and sends agents to stop and escalate over a divergence that a
read-only re-measure of both shows is not there: it is manufactured entirely by
**stale repo record vs. live board**.

So: **do not hardcode a roster of a board that renumbers.** Record counts with a
date and an instrument, or record nothing and re-derive live. A number in a doc
with no date reads as current forever. That is why the dated measurements are in
`CONTEXT.md` and not here: this file is the mechanism, and the mechanism does not
expire.

### Every phone screen frame carries `cornerRadius 40` and clips its content

**A phone screen frame (`figma.screen_width_px` wide) on either design page
carries the device's corner radius - `cornerRadius 40` unless the install's
`CONTEXT.md` ("The file and its pages") gives another - with clip-content on its
ROOT frame, and nothing else about it changes; a screen created from scratch is
created that way.** Components, sections and the agent
drafts page are exempt - the rule is about the artboard that stands for a
device, and a device is what has rounded corners.

**The gate consequence, and it is why the radius must be on the ROOT and must be
the frame's real value:** the reference export of such a frame has transparent
corners while an app screenshot is a hard rectangle, so the pixel arms exclude
the four regions outside the rounded rect - **at the frame's own radius, read
from the extracted tree's root `radius`**, never at a constant (the install's
pixel kit derives the corner mask; `CONTEXT.md`, "The artifact toolchain in this
repo", names where). A frame whose root radius the extraction does not record
is scored against a rectangle the app cannot draw, and nothing else in the kit
can tell that the frame was rounded. A radius on any node that is NOT the root stays an ordinary
app-drawn corner and is still asserted as one.

## Layout on every design page

**One layout, on the drafts, incoming and current pages alike**, so a person
reading any of them finds a screen in the same place:

- **Screens are grouped by feature.**
- **A flow reads left to right, in the order of the user's journey.**
- **The variants and states of one screen stack in a column beneath it, the
  default on top.** One column per screen.
- **On the current page, every screen stays a direct child of the canonical
  section, and nothing overlaps.** The resolution recipe below takes the screen
  to be a direct child of that section, and an overlapping frame is
  indistinguishable, to the next reader of the board, from a design that
  genuinely nests.

A frozen copy lands at the foot of its screen's column (phase 1 step 2 below
owns the placement), so for the length of a build the column's order is not yet
the layout's order; it is put back when the mark comes off (phase 2 step 3).

## The two-phase FREEZE, from the incoming page into the current page

The freeze as practice - when it runs (first, once every blocker is resolved),
its two phases and their gates - is `/ui-design` section 2. This section is the
Figma procedure for it; it binds any agent taking a Figma reference for
engineering work, and the design map names who holds each role.

**"Every blocker" includes the design read.** Before approval, an agent that
did not draw the design has read every note against its frames and the past
rulings and listed the contradictions plus everything the design removes from
today's app, and a design approver (never the agent that drew the design) has
ruled on that list - the design map names who holds the role, and `CONTEXT.md`
("The people") whom an agent asks; the evidence goes in the feature's checklist
(the install's `feature_checklist` convention, where it has one). Freezing
before that freezes a picture nobody has reconciled. **A ruling after approval
lands on its frame and its note, and the set is re-frozen (the same-task
re-freeze under "The in-build mark") before more code is written against it**;
the checklist records each one with the commit that implements it.

Editing the current page to match a feature already on the landing branch is a
**mirror correction** (`/ui-design` section 2, the reverse direction): no freeze.

### Back the current page up before a frame is deprecated or deleted

**Before any write that deprecates or deletes a frame already on the current
page, the whole page is copied to a backup page.** Those are exactly two writes:
the rename that adds the superseded mark, and a `remove()`. An
edit to a live frame - a text change, a transform, a property or variant change,
a fill or icon swap - takes no backup, and neither does adding a frame: an edit
is reversible from the file's own version history, while a deletion is what the
backup exists to survive, and each backup and move costs real time and a page
in the backups document. In the freeze, the first such write is phase 1 step 1
(or step 4) - the deletion marker renames the frame being retired - so the
backup is taken before it, and again before phase 2 step 1's delete. A freeze
that only adds frames (phase 1 step 3 alone) takes none. Every other procedure
follows the same test: a same-task re-freeze or an undone freeze that marks or
removes a frame takes the backup, and a mirror correction or a shared-master
edit that only edits frames takes none. Removing the in-build mark at
landing is a rename, not a deprecation, and takes none.

**Backups live in the backups document, a second Figma file (`CONTEXT.md`, "The
file and its pages", names it), not in the design file.** The plugin API writes
inside one file only - one file per script, and a full-page export/import
refuses or loses content (measured 2026-10-02) - so a backup is two steps, both
the agent's: it clones the page inside the design file, then moves the clone
into the backups document by driving the Figma editor's own copy and paste,
with the install's page-move harness where it has one (step 2 below).

**A backup is dated by the UTC day** (`date -u +%F`). **A later backup on the
same day replaces the earlier one in the backups document ONLY when no frame in
the earlier page's canonical section is gone from the later page's canonical
section; otherwise both stay.** The earlier page is then the only surviving copy
of the frames removed between the two backups, and the release procedure (the
install's `release` convention) uses that pre-delete backup as the shipped
reference when a release snapshot postdates the delete.
Backups from earlier days always stay.

**"Gone" is decided on frame names with the status marks stripped, and
COUNTED.** The status marks are the two name prefixes this skill puts on a
frame, the in-build mark and the superseded mark, stripped repeatedly from the
front so a stacked `MARKED FOR DELETION - IN BUILD - <N>` reduces too. A frame
is gone when, for its stripped name, the later section holds fewer frames than
the earlier one. Both halves are load-bearing:

- **Stripping** stops a status change reading as a removal. A frame whose
  in-build mark came off at landing, or that gained the superseded mark when it
  was deprecated, is the same frame still on the page; compared by raw
  name it reads as missing and keeps a redundant page.
- **Counting** stops the stripping from hiding a real removal. Phase 1 leaves a
  screen's retired frame and its successor side by side,
  `MARKED FOR DELETION - <N>` and `IN BUILD - <N>`, which strip to the same
  name, and phase 2's `remove()` of the retired one leaves one `<N>` where there
  were two. Compared as a set of stripped names, that delete reads as nothing
  gone and discards the only copy of the retired frame - the frame the release
  procedure needs as the shipped reference.
- **What it cannot see**: a name is not an identity, so a frame removed and a
  frame with the same stripped name added between the same two backups cancel
  out. When you know a frame was removed since the earlier backup, keep the
  earlier page whatever the comparison says.

Run it with `use_figma` in the file that holds both pages, resolving each as
the step running it says. Only a verdict of `redundant` licenses deleting the
earlier page; `NO VERDICT` deletes nothing, because an earlier canonical
section that did not resolve or reads empty has no names to miss and would
otherwise pass as `redundant`. The three constants at the top are the install's
values, pasted in: the two marks from the design map, character for character
with their trailing spaces, and the canonical section's name:

```js
// earlier, later: the two backup PAGE nodes, resolved as the calling step says
const IN_BUILD = 'IN BUILD - ';            // the design map's In-build mark
const SUPERSEDED = 'MARKED FOR DELETION - '; // the design map's Superseded mark
const CANONICAL = '<figma.sections.canonical_name>';
const esc = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const STATUS = new RegExp(`^(?:${esc(IN_BUILD)}|${esc(SUPERSEDED)})+`);
const finalOf = async (pg) => { await pg.loadAsync();
  const s = pg.children.filter(n => n.type === 'SECTION' && n.name === CANONICAL);
  return s.length === 1 ? s[0] : null; };
const tally = (sec) => { const m = new Map();
  for (const n of sec.children) { const k = n.name.replace(STATUS, ''); m.set(k, (m.get(k) || 0) + 1); }
  return m; };
const a = await finalOf(earlier), b = await finalOf(later);
if (!a || !b || a.children.length === 0 || b.children.length === 0)
    return JSON.stringify({ verdict: 'NO VERDICT - a canonical section did not resolve or is empty; delete nothing' });
const have = tally(b);
const gone = [...tally(a)].filter(([k, c]) => (have.get(k) || 0) < c)
  .map(([k, c]) => ({ name: k, missing: c - (have.get(k) || 0) }));
return JSON.stringify({ verdict: gone.length ? 'keep the earlier page' : 'redundant', gone }, null, 2);
```

**Step 1, the agent's, in ONE script:**

1. Resolve the current page by id (`figma.pages.current`) and
   `await page.loadAsync()`.
2. `page.clone()`, and name the clone from the backup page template in
   `CONTEXT.md` ("The file and its pages") with that date.
3. Prove it: the clone is in `figma.root.children`, and its canonical section
   holds the same number of direct children, with the same names, as the
   source's.
4. Cut the copy loose from every master that lives anywhere else in the
   design file: `detachInstance()` on every INSTANCE in the copy whose main
   component is on the current page, on any other page of the file (the
   incoming page, a feature page), or on no page at all, outermost first, then
   sweep the copy again and require that count to be **0**, reported beside the
   number of instances the sweep visited. **Two kinds stay bound**: an instance
   of the design-system library (its main component reports `remote: true`),
   and an instance of a master inside the copy itself (a `COMPONENT_SET` clones
   as a new set, and the instances of its variants resolve to the copy's set).
   Classify each main component in this order: `remote: true` keeps it bound;
   otherwise walk its parent chain to its `PAGE` - the copy keeps it bound, any
   other page detaches it, and a chain that reaches no page is a deleted master,
   which detaches too: Figma keeps a deleted master addressable for the
   instances that still point at it, so neither `remote: false` nor a
   successful `getNodeByIdAsync` means "on a page" (measured 2026-10-20;
   `CONTEXT.md`, "Shared component masters on this file", records the case).
   **Why every page and not only the current one**: an instance moves silently
   whenever its master is edited, wherever that master lives, so an instance
   left bound to a master on another page changes the copy the next time
   someone edits that page, and the copy stops being a record.
   `page.clone()` also turns the current page's standalone components into
   instances of the originals and leaves every instance of them bound there.
   A hit nested inside an instance that stays bound (a local icon swapped into
   a library bar) is detached directly, and its bound ancestors detach with it:
   the copy holding still outranks the library binding. Sweep by a recursive
   `children` walk, never `findAll`, which can return a short list (see
   "Enumerating a FRAME'S NODES" above).
5. Only then handle any earlier backup page of the same day still in the design
   file - every page whose name EXACTLY equals the new one and whose id is not
   the new clone's - by the same-day test above, with that page as `earlier`
   and the new clone as `later`: delete it on `redundant`, and otherwise rename
   it to the `(pre-delete, keep)` name below, whose move to the backups document
   is then owed like any backup page's. A failed clone leaves the earlier one
   standing.

**Step 2, the agent's: move the clone into the backups document.** The plugin
API cannot do it (one file per script), so the move drives the Figma editor's
own copy and paste. Where the install has a page-move harness, it does this in
a headless browser on a signed-in profile; `CONTEXT.md` ("The file and its
pages") names the harness, its invocation, the two file keys and the profile.
Where it has none, a person does the same acts in the editor, and the same
checks apply. The harness's contract, which the steps below rely on:

```
<page-move harness> move --from <design file> --page "<backup page>" --to <backups document> --dry-run --replace
<page-move harness> move --from <design file> --page "<backup page>" --to <backups document> --execute --i-have-read-the-dry-run --replace
```

1. **Dry-run first, with the live run's flags, and read its JSON.** It copies,
   opens the backups document and evaluates the name clash exactly as the live
   run will, without writing; `--i-have-read-the-dry-run` is the statement that
   you did. Every refusal (no mode, both modes, `--execute` alone, a missing
   argument, no profile) exits before any browser starts. So does a copy of the
   harness that the landing branch has superseded, where the harness checks
   its own copy: exit 2, `harness_copy.state: "stale"`, and the error names the
   pull that fixes it. An unpulled checkout otherwise re-runs bugs that are
   already fixed; `CONTEXT.md` says which checkout to run it from.
2. **The live run** adds a page of the same name, pastes once, verifies the
   top-level layer count and names, waits until Figma reports nothing unsaved,
   and only then re-counts after a reload. The wait is polled on Figma's own
   unsaved-changes verdict, never a fixed sleep: a large page's paste can take
   minutes to save on a loaded host, and a reload before then throws the
   unsaved part away. Its ceiling scales with the copied payload (600 s plus
   60 s per million characters) and `--sync-wait <seconds>` overrides it; at the
   ceiling the run exits 5 WITHOUT reloading, and the backups document may then
   hold a partial page (step 3). The live run can therefore outlast a
   foreground shell command's limit: start it with its output redirected to a
   file and wait on the process, never on a fixed timeout. `--replace` renames
   that day's earlier page in the backups document aside to
   `<name> (replaced HH:MMZ)` rather than pasting into it. Once the run exits
   0, run the same-day test above in the backups document, with the
   `(replaced HH:MMZ)` page as `earlier` and the new page as `later`. The
   harness compares nothing; this step is the agent's.
   - **`redundant`**: delete the `(replaced HH:MMZ)` page.
   - **`keep the earlier page`** (a frame removed from the current page between
     the two backups), **or `NO VERDICT`**: keep it, and rename it to the
     backup page's name with ` (pre-delete, keep)` appended. Procedures match a
     backup page by its EXACT name, so a later `--replace` never picks the
     suffixed page up, and it stays as the only pre-delete copy of those
     frames. When that name is already taken that day, keep the time as well:
     ` (pre-delete HH:MMZ, keep)`.
3. **Delete the backup page from the design file yourself, and only after the
   harness exits 0.** The harness never deletes anything - every live summary
   says `deleted_source: false` - so the source is removed by a separate
   `use_figma` script: resolve the page by its EXACT name, then `page.remove()`.
   Any other exit leaves the source standing. Exit 5 means the backups document
   carries a partial result: read `destination_writes` before anything else. A
   run that created the page and stopped before the paste is finished with
   `--reuse-page "<backup page>"`, which pastes into that existing empty page
   instead of adding a second one. A run that stopped at its persistence check
   (`verify_persisted`, `reloaded: false`: the save never read finished, or the
   signal never read unsaved) HAS pasted: wait a few minutes, then read the page
   in the backups document with `use_figma`, which reads the server's copy, and
   compare its top-level children (count and names) with the run's
   `summary.source`. Equal: the move is done, delete the source as after exit 0.
   Not equal: delete that partial page from the backups document with
   `use_figma` - the source still holds everything - and run the move again.
4. **Unpublished variables.** A page using variables from an unpublished
   library pastes with Figma's "Pasted with unpublished variables" toast. The
   harness clicks its "Copy variables into this file" button when it appears
   within 5 s of the first pasted layer, and logs the outcome either way;
   `summary.variables_copied: false` on such a page means its layers reference
   variables the backups document does not hold. Say so in the report.

**The browser profile is a credential**: a person's signed-in Figma session -
whose, and where, `CONTEXT.md` ("The file and its pages") gives - in the
organization secrets store. Every command that launches a browser holds an
exclusive lock on `<profile>/.lock` for its whole run; a second agent waits up
to `--lock-wait` seconds (default 900) and then exits 11 without launching
anything. Exit 10 means the profile is signed out: `login` re-signs it and
needs a person in the loop, so report that as a blocker naming the profile's
owner.

**Until step 2 has exited 0 and the source page is deleted, the move is OWED**,
and the report carries it as an open checklist line naming the backup page as a
link and the harness's exit -
`[ ] move <backup page> to the backups document, then delete it from the design file` -
so the design file never keeps a leftover copy.

A backup page is never built from, extracted from or edited. It is not a build
source (`CONTEXT.md`, "The file and its pages", lists the one that is).

**The release snapshot is a different page made by the same clone** (step 1's
items 1 to 4, under the snapshot page template in `CONTEXT.md`, "The file and
its pages"). It records what a release shipped and is owned by the release
procedure (the install's `release` convention): when it is cut, renamed and
superseded. It is not a backup, and the same-day replacement never touches it.
**During the release window it also takes single frames from the current
page** (the release procedure says which and when), each the same way:
`clone()` the frame after its in-build mark has come off; put the copy in the
snapshot's canonical section in the place of the frame it supersedes (the one
with the same name once the status marks are stripped) and `remove()` that one,
or, with nothing to supersede, at its place in its screen's column (the layout
above); then run item 4 over the copied frame, the snapshot page counting as
the copy, its sweep at 0. This writes nothing to the current page, so it takes
no backup. The design file holds only the CURRENT release's snapshot: when a
newer one is cut, the older one is moved to the backups document by the same
page move, owed and reported the same way.

### Phase 1: mark and copy (agent, at implementation start, after every blocker is resolved, before ANY extraction or code)

If any in-scope screen marks a frame (step 1 or step 4), take the backup above
first. Then, for each in-scope screen:

1. **If a counterpart already exists in the current page's canonical section,
   mark the OLD frame for deletion.** Two markers, both required - one machine-
   legible, one visible at a glance on the board.
      - **Rename it** with the superseded mark in front of its original name:
     `MARKED FOR DELETION - <original name>`. **The mark is a LITERAL,
     character for character, its trailing space included**: it is what an
     operator types into Figma and what other documents match on exactly, so
     do not tidy the spacing, the casing or the dash. Worked examples, note how
     the suffix survives:
     `<N>` -> `MARKED FOR DELETION - <N>`; `<N> - one completed state` ->
     `MARKED FOR DELETION - <N> - one completed state`; `<N> - full view` ->
     `MARKED FOR DELETION - <N> - full view`.
   - **Draw a red stripe across its top.** The spec is fixed so every agent
     produces the identical marker and a human can scan the board for them: a
     `RECTANGLE` appended as the frame's **LAST child** (top of z-order),
     `x = 0`, `y = 0`, `width` = the frame's width, **height 24**, fill solid
          **`#FF0000`**, opacity 1, named exactly the stripe name `CONTEXT.md`
     ("Literals that other files in this repo grep for") gives - in these
     examples **`MARKED FOR DELETION [DO_NOT_EXPORT]`** - which phase 2's
     deletion check matches byte for byte.
     **The `DO_NOT_EXPORT` substring is load-bearing, not decoration**:
     without it the stripe composites into any export taken from that frame,
     because every export path this file documents behaves as a region
     screenshot rather than a node export (see the EXPORT-EXCLUSION GATE below).
     Anyone "tidying" the name to just `MARKED FOR DELETION` re-arms that bug
     silently.
2. **Copy the new frame from the incoming page into the current page's canonical
   section, at the FOOT of its screen's column** (the layout above) - the same x
   as the column, below its lowest frame, the gap following the section's
   prevailing vertical gutter. **If the space there is occupied, keep moving
   further down until the target rect is clear of every existing node's bounding
   box.** Overlap is not cosmetic here: an overlapping frozen frame is
   indistinguishable, to the next reader of the board, from a design that
   genuinely nests. **Then put the in-build mark on the copy** - rename it
   `IN BUILD - <name it has on the incoming page>`, the mark being the design
   map's text (the next subsection owns the mark).
3. **A screen with no existing counterpart** (a genuinely new number) is copied
   the same way - a new column of its own, placed by the layout above - wears the
   same in-build mark, and nothing is marked for deletion.

3a. **WRITE THE FRAME REGISTRY, IN THE SAME COMMIT AS THE FREEZE.** For every
      frozen state frame, in the registry named by `paths.frame_registry`
   (`/verify-screen-vs-figma`; `CONTEXT.md`, "The artifact toolchain in this
   repo", carries the install's path):

   - write the NEW id under the `<screen>/<state>` key, with the frame's name
          WITHOUT the in-build mark as the row's `name` label (the mark is a
     status, not part of the name; the in-build subsection below says why),
   - **append the OLD id to that row's `supersedes`** - the ledger is
     append-only, and appending is what makes every unmarked citation of the id
     you just killed go red, in every class at once, with file:line,
   - stamp `frozen` with the date.

   **When the freeze lands before its build** (the landing branch's code and
   truth baselines still cite the old frames), **this same-commit write takes the
   registry's provisional form, which its own header describes**,
   and the build commit carries out each row's EXIT clause.

   **Resolution is unchanged: the freeze resolves live, by page id and section.
   The registry RECORDS what it found** - it is never a second source to resolve
   from, and never filled by a by-name lookup.

      **This is not bookkeeping.** Where the install's tools RESOLVE these ids
   rather than carrying copies of them - a pixel gate's config binds the
   registry key, and the correspondence kit refuses to run a screen whose oracle
   disagrees with the registry - a missed row does not degrade gracefully: it
   silently points the flat-blue gate at the pre-freeze frame, and it takes the
   correspondence run down with "the oracle is STALE". **And the reverse binds
   too**: a state added to the registry that no gate binds has no gate at all,
   and nothing else would say so; where the install's registry probe checks
   that every registered state is bound, the addition reds it (`CONTEXT.md`,
   "The artifact toolchain in this repo", names the binding each gate needs).

   **A frame whose id did NOT change needs no row change**, and a frame with
      no `<screen>/<state>` key (a child node, a screen with no truth baseline) gets
   no state row: the registry's own header owns what earns one, and where an
   ASSET's provenance is recorded instead.

3b. **REBIND EVERY COPIED INSTANCE TO A BUILD-PAGE-LOCAL MASTER, IN THE SAME
   PASS AS THE FREEZE. THE COPY IN STEP 2 LEFT EVERY INSTANCE INSIDE THE FROZEN
   FRAMES POINTING AT THE MASTER ON THE INCOMING PAGE** - `node.clone()` copies an
   instance as an instance of the SAME main component: a master copied by a
   separate `clone()` call, even in the same script, is a new, separate
   component nothing instances (measured 2026-10-11). Only one `clone()` of an
   ancestor that holds both the master and its instances binds the copies to
   the copied master (measured 2026-11-02), and a frame-by-frame freeze copy is
   not that. The copy renders correctly and nothing reports the binding, so the
   dependency is invisible until the reference has already moved under the
   build.

   In one script, over the set of frames step 2 and step 3 copied: clone every
   master the set uses - including masters nested inside copied frames and masters
   that live elsewhere on the incoming page - into a dedicated, clearly-labeled
   region on the current page, SEPARATE from the canonical screen sections, so the
   copy is self-contained AND stray COMPONENT nodes never sit among the screen
   columns the correspondence kit enumerates; record original-master-id -> copy-id
   by walking source and copy in parallel by child index (a clone preserves child
   order); `swapComponent` each
   OUTERMOST instance whose main is a key of that map onto its copy, and sweep until
   a pass collects nothing. Prove it in the same script, throwing on any difference
   so the whole pass rolls back: no instance anywhere in the copied set still
   resolves to a master on the incoming (source) page - the final sweep count is
   **0** - and a fingerprint of the rendered tree (type, name, visible, characters,
      size, position, fills) is identical before and after. The proof must allow
   for three behaviours of the plugin API (measured 2026-10-11 to 2026-10-13):
   - **the fingerprint does not descend into invisible nodes** - a hidden
     instance in a fresh clone has an unresolved subtree (`children.length`
     reads 0) that the swap resolves, so counting hidden subtrees reports
     "new" nodes that do not render;
   - **a nested instance's NAME override can be dropped while its variant and
     overrides survive** - restore the name from the before-fingerprint
     (setting `name` on an instance sublayer persists) and require exact
     equality afterwards; any other field difference is a failed swap;
   - **rebinding a nested instance INSIDE a master orphans the overrides the
     master's existing instances hold on that nested instance's sublayers**,
     because such an override is keyed to node ids the rebind re-issues - so
     fingerprint every instance of a rebound master against its source, not
     only the master, and re-apply a lost override on the instance by its name
     path.

   `CONTEXT.md` ("The artifact toolchain in this repo") names where the install
   keeps the full recipe.

      **Two copy procedures in this skill sever a copy from off-page masters, in
   two different ways.** The backup clone DETACHES (its "cut the copy loose"
   step above `detachInstance()`s every off-page master) because it is a dead
   record; the freeze REBINDS to local masters because the current page is the
   live reference the correspondence kit and the pixel gate's configs extract
   and resolve against, and a detach would flatten the instance tree they read.
   A freeze copy without this step inherits the incoming-page binding.
4. **A screen on the current page with NO counterpart on the incoming page - the
   new design DROPS it - is marked exactly like a replacement.**
   The same two markers: the red stripe and the `MARKED FOR DELETION - <original
   name>` rename. Nothing is copied in. It is deleted in phase 2 on the
   design-file owner's confirmation, like any other marked frame.
   **The board deliberately shows ONE marker for both cases.** A marked frame
   means "slated for deletion"; the canvas does not need to encode *why*, and a
   second marker style would be one more thing to keep consistent for no gain.
   **The distinction lives in the report instead** (next step) - because a
   replacement and a removal are two different decisions, and they are confirmed
   together in one pass.
5. **Report the mapping to the design-file owner and STOP.** Phase 1 ends here -
   **do not delete, do not extract, do not write code.**

   **The report has TWO sections, precisely because the board does not
   distinguish them:**

   - **Screens REPLACED by a new version.** Per screen: the **source frame** on
     the incoming page, the **frozen copy** on the current page, and the **old
     frame marked for deletion** (or that there was none, for a genuinely new
     number).
   - **Screens REMOVED ENTIRELY - no counterpart in the new design.** Per screen:
     the **frame marked for deletion**, and what it was. Nothing was frozen for
     these, and that absence is the finding, not an omission in the report.

   **A removal that corresponds to a live route is a ROUTE DELETION, not a
   restyle - and the report must say so in those words**, naming the route file
   and the constant or table entry that names its route. This is **app-scope
   work arriving inside what looks like a design freeze**, and it is exactly
   what the phase-1 stop exists to put in front of a human. Deleting a route
   takes its platform variants, its gate configs, its e2e specs and every
   navigation call site with it, and **none of that is visible from the design
   board**: so a row reading "screen 15 - removed" inside a mapping table hides
   the largest decision in the batch. `CONTEXT.md` ("Numbering: the registry,
   and the numbers already burned") carries the install's live example, listing
   every file one such removal reaches.

   **A removed screen's number is retired, never reused** (`/ui-design`
   section 3): a freeze feels like a renumbering opportunity, which is when that
   rule gets quietly waived.

   Worked example of the report - first the replaced screens, with `<link>`
   standing for the link template above, filled in:

   | Screen | Source (incoming page's NAME) | Frozen into (current page's NAME) | Marked for deletion |
   |---|---|---|---|
   | 7 - Settings | [7 - full view](<link>) | [IN BUILD - 7 - full view](<link>) | [MARKED FOR DELETION - 7 - full view](<link>) |
   | 9 - Profile | [9](<link>) | [IN BUILD - 9](<link>) | - none (new number) |

   then, under its own heading, the screens the new design removes entirely:

   | Screen | Marked for deletion | What it was | App scope |
   |---|---|---|---|
   | 15 - Inbox | [MARKED FOR DELETION - 15](<link>) | the list of incoming messages | **ROUTE DELETION** - the route file, its route constant, its platform variants, its gate config, its e2e spec |
   | 16 - Inbox badge state | [MARKED FOR DELETION - 16](<link>) | a state variant, no route of its own | none - design-only |

   *(Every screen and frame in both examples is ILLUSTRATIVE: resolve them live;
   this skill never caches a number->node map.)* The columns are the whole
   report's precision: because the source and its frozen copy carry the *same
   name* on different boards (the copy adds only the mark), the link is what
   distinguishes them, and the column header
   is what says which board each is on. The **App scope** column is what turns a
   mapping table into a decision the reader can actually make - and it is also
   the tell for when a row is more than Figma housekeeping: a ROUTE DELETION is
   app-scope work and still needs the code-change authorizer, per the callout
   below.

   **Call out in that report anything that moved more than the task's scope -
   screen quantity or numeric ids especially.** The stop is what makes the whole
   arrangement safe: it puts an unreviewed wholesale redesign in front of a human
   *before* anything is deleted or built, rather than after.

**Freeze only the frames in scope.** Not the whole page, not "everything that
changed". The scope of the freeze is the scope of the task.

**FREEZE-DONE CROSS-CHECK GATE - a freeze is not "done", and no build starts
off it, until the frozen set has been cross-checked against the approval
record.** The frozen frames matching the board is not the same claim as the
frozen frames matching what was actually approved - the right version of each,
every later ruling the frames or their notes must show, the deletion marks, the
numbers issued - and building off the first when the second is what was decided
is a build on the wrong design. **The cross-check is the job of the agent that
tracked the approvals** - the design-record holder, which for an approval run
with the deciders in chat is the agent that ran it and holds the record, not
the builder working from its own read of the board. The builder and that
agent then report ONCE, jointly: one message that the freeze is complete AND
cross-checked, never two agents each asserting half of it ahead of the other.
**If nobody tracked the approvals, the builder says so and names the source it
froze from** - which page and which frames - so the reader can see the freeze
rests on the builder's own read and not on a confirmed decision.

### Phase 2: on the design-file owner's confirmation (delete), then the code-change authorizer's (implement)

1. **Delete the frames in scope that wear the superseded mark
   (`MARKED FOR DELETION - *`), on the design-file owner's confirmation.** Figma operational judgment - not a code change.
   Take the backup above before the first delete.
   **The deleted frames' ids must already be in the registry's `supersedes`
   ledgers from phase 1 step 3a.** Deleting a frame whose id was never ledgered
      leaves every citation of it un-reddable: a registry probe polices ids the
   registry records as dead, and an id nobody recorded is not one of them. If phase 1
   missed a row, write it BEFORE deleting, while the old id is still resolvable.
   For a freeze that landed before its build, the build commit writes that
   ledger (step 3a), so the delete waits until that commit is on the landing
   branch.

   **THE PREDICATE THAT PICKS WHICH COPY TO DELETE MUST TEST A PROPERTY *THIS
   TASK'S* EDIT INTRODUCED. NEVER THE MARKER, AND NEVER A DISCRIMINATOR BORROWED
   FROM AN EARLIER TASK.** The marker cannot do it: phase 1 puts the rename and
   the stripe on the frame being retired, so matching on them finds "a frame
   somebody marked", which is true of every pending phase 2 on the page including
   other agents'. A borrowed discriminator is worse, because it *keeps returning
   an answer*. **A repeat promotion of the same screens puts task N's content
   change on BOTH sides** - the frame you are deleting already carries it, because
   it was the new frame last time - so the test that separated old from new one
   round ago now separates nothing, **and it degrades silently: no error, no empty
   result, just a confident pick that is 50/50.** That is a deletion, on the page
   engineers build from, chosen by a coin.

   **The sound form is a conjunction, and the third clause is the only one that
   survives a repeat promotion:**

      1. the name is the superseded mark followed by the name of a frame in YOUR
      scope (`MARKED FOR DELETION - <a frame in YOUR scope>`),
   2. the red stripe, by its exact stripe name, is the frame's last child,
   3. the frame **lacks this task's own content change**.

   (1) and (2) together mean *mine, and marked*; only (3) means *old*. **Assert
   exclusivity in both directions** before deleting anything: no frame you are
   keeping carries a stripe, and no marked frame in your scope is one you did not
   mark. Then **state the predicate, its margin and its known weakness in the
   report** - a predicate nobody wrote down cannot be re-checked by the person
   confirming the deletion, which is the one review this step gets.
2. **THEN do the implementation work, on the code-change authorizer's
   authorization**: this half is a code change and stays under the unchanged
   code-change rule. Screens are built from the current page, **not** from the
   incoming page - that is what stops a design moving mid-flight.
3. **When the implementation lands on the landing branch, parity is proven - as a
   per-task gate at definition of done.** The screens *this task* froze must
   match what shipped (the gate's scope also takes in every state on the
      tester's step sheet), **no frame in scope wearing the superseded mark may
   remain** on the page, and **the in-build mark comes off every frame the task
   froze** - once the work has landed on the landing branch, never before -
   with each frame then moved to its place in its column (the default on top,
   nothing overlapping). Inside a release window, a landing on the release
      candidate that takes the mark off also copies those frames into the release
   snapshot (the release procedure says when). A leftover marked frame leaves
   the mirror permanently wrong, next to a deletion nobody will dare make later.
   **The gate, the evidence it takes, and (equally load-bearing) what it does
   NOT cover are stated once by the install's `definition_of_done` convention**
   (its Figma parity gate over every screen and state on the tester's step
   sheet, plus every screen the task froze or moved), and deliberately not
   restated here. An install with no such convention has no per-task parity
   gate: say so in the report rather than inventing one.

### The in-build mark: a frozen frame is not yet a statement about the landing branch

The practice - the mark is a status, and it comes off when the work has landed -
is `/ui-design` section 2; below is how it is carried in Figma and read by
everything that reads a frame name.



**Every frame a freeze copies into the current page is renamed with the
in-build mark in front of its name, `IN BUILD - <name>`, and keeps that name until the work implementing it has been
tested and has landed on the landing branch.** Then the prefix comes off (phase 2
step 3) and nothing else about the frame changes. **The mark is a LITERAL,
character for character, its trailing space included**, under the same
discipline as the superseded mark:
`<N>` -> `IN BUILD - <N>`; `<N> - full view` -> `IN BUILD - <N> - full view`.

**Why a name prefix and nothing else.** The name is what a person reads in the
layers panel and in the frame's label on the canvas, so the mark is visible to
both the agent and the human (the principle the deletion markers follow). It
adds no layer: a child layer would sit inside the frame, composite into every
export and pixel gate taken from it (the reason the deletion stripe needs
`DO_NOT_EXPORT`), and appear as one more node in every extraction.

**The mark is a STATUS, not part of the name, and everything that reads a frame
name treats it that way:**

- **Screen-number parsing strips a leading in-build mark first.** Adding or
  removing the mark is not a rename (`/ui-design` section 3) and burns nothing.
- **The resolution recipe below matches the prefix as optional**, because for
  the length of a build the frame the engineer builds from IS the marked one.
  It is a candidate only for the task that froze it; for every other purpose -
  the bug-versus-feature test, another task's parity gate, any question about
  what ships - a marked frame is in-flight work.
- **Every frame name the install's repository WRITES is the name without the
  prefix**: the frame registry's `name` label (step 3a), a reference tree's
  frame name (a witnessed truth field, so a prefix written there would bake a status into
  the baseline and differ from every extraction after the mark comes off), and
  the canonical name a report pairs with a link. The registry is keyed by id and
  never resolved by name, so nothing in it changes when the mark comes off.
- **A node re-resolved by NAME and BOX** (`/verify-screen-vs-figma`) compares a
  frame's name with the prefix stripped.

**The edge cases, each inside the rule above:**

1. **A frame frozen twice.** After the first build has landed, the earlier copy
   has lost its mark and is the shipped version: the second freeze marks it for
   deletion and copies the new frame in wearing the mark - an ordinary freeze.
   While another task's build is still in flight, its marked frame is that
   task's build reference and the concurrency rule below forbids touching it, so
   the second freeze waits for that build to land or be abandoned: it is an
   unresolved blocker. When the SAME task re-freezes a design that moved
      mid-build, its own marked copy is superseded like any frame - renamed with
   the superseded mark in front of its name without the in-build mark
   (`MARKED FOR DELETION - <name>`), its id appended to
   `supersedes` - and the new copy wears the mark. **The deletion marker
   replaces the in-build mark; no frame ever wears both prefixes.**
2. **A build abandoned.** Undoing the freeze (next paragraph) deletes the copied
   frame, so the mark and the frame go out together and nothing is left to
   un-mark.
3. **A freeze spanning several screens.** Every copied frame wears the mark, and
   it comes off a frame when the work implementing that frame lands - for a task
   that lands whole, all of them in one pass. A frame whose work is cut from the
   task's scope is a partly abandoned freeze, undone for that frame.
4. **A frame wearing the superseded mark beside its in-build successor.** Until the
   successor lands, the marked frame - not the successor - is what the landing
   branch ships for that screen. Phase 2 deletes it before the build lands
   (deletion precedes implementation), and from then until the landing the
   current page carries no frame for that screen's shipped version: the gap
   every freeze opens, which the mark labels.

**Abandoned or rejected work: undo the freeze - whoever abandons the task owns
the cleanup.** Delete the copied frame and restore the old frame's name and
z-order (drop the stripe). A dropped task that leaves both frames in place leaves
the current page claiming to mirror a landing branch that will never contain
those screens, next to a deletion marker nobody will ever action. It is the step
most likely to be skipped, because abandoning a task feels like an ending rather
than a cleanup.

**Concurrency: more than one agent may be working at once, and they share this
write target.** An agent freezes **only its own scoped frames** and **never
reconciles, tidies, or "fixes" frames belonging to someone else's task** - a frame
you did not freeze is somebody else's in-flight build reference, and normalizing
it moves the design under them, which is the exact failure the freeze exists to
prevent. In particular, **a frame wearing the superseded mark that you did not
mark is not yours to delete**; it is another agent's pending phase 2, and **a
frame wearing the in-build mark that you did not freeze is another agent's
build reference**. A shared design page is a shared write target exactly as a
shared git index is, and an agent that sweeps up what it did not write swallows
another agent's work the same way.

### Editing a shared component master IS a write to the current page

**Frames on the current page are not self-contained.** They are assembled from
instances of shared component masters. **Editing one of those masters
retroactively changes every frame on the current page that instances it** - after
those frames were confirmed, with no freeze, no red stripe, and nothing in any
report. It breaks the page in both directions at once: it moves a frozen build
reference under whoever is implementing it, and it desyncs the mirror from the
landing branch for every screen that was already shipped. That is the single
thing the two-phase freeze exists to prevent, arriving through the one door the
freeze does not watch.

**Propagation stays - that is what a design system is for.** When something
that SHIPS needs an instance's internals changed, changing the **master** is
the correct route and detaching is not (see the instance-resize refusal in
artifact 1's truth-value rules below). A master edit carries a reporting
obligation, because it is a write to the current page wearing the costume of a
component tweak.

- **Never edit a shared component master without an explicit instruction to do
  so.** Not as a tidy-up, not as the convenient way to fix one instance, not
  because the master is plainly wrong. Propose it and surface it instead. (This
  narrows the "change the master, don't detach" guidance without reversing it:
  that route is still the correct one, and it is *asked for*.)
- **When you DO edit a master, report which screens on the current page that
  edit moves.** The edit is an edit, not a deprecation, so it takes no backup
    ("Back the current page up before a frame is deprecated or deleted" above);
  the file's version history is what reverses it. Enumerate the instances, name
  the screens, and hand it over the same way a freeze mapping is handed over - by NAME as a Figma link, in that same
  report shape. The parity check at definition of done then re-verifies **those**
  screens, not only the ones the task set out to touch.
- **A screen on the current page that no longer matches a previous extraction,
  with no freeze in between, is a MASTER CHANGE - not a bug.** Report it as **page
  drift**: which screen, which extraction it disagrees with, and that no freeze
  sits between the two. Do not "fix" the app to the new rendering, and do not
  silently re-extract over the old truth - the truth baseline (artifact 1) exists
  precisely so this is legible rather than arguable.

**"Changing the master is the correct route" is not a licence - read it with
who owns the master.** Where the masters are **remote**, published from a
design-system library file (`figma.design_system_file_key`) maintained outside
the install's repository, notes that say *"the master is theirs, reported not
fixed"* or *"do not resolve it by editing the DS masters, which are remote and
reach every consuming file"* look like they contradict the paragraph above. **They do not;
they are this same rule seen from the no-instruction side.** The route is correct
*for a change somebody asked for*; absent that instruction the answer is to
report, not to edit.

**The other residual, stated honestly: because those masters are REMOTE**, an
edit made in the library file produces **no event the install's repository or
its tooling can observe** - the same property that makes the `DO_NOT_EXPORT` markers decay
silently (see the marker-decay note further down). So "notice" above means
*noticed during work that happened to touch the screen*, never *detected*.
**This rule narrows the hole; it does not close it.** Do not read it, and do not
rewrite it, as detection.

### Freeze mechanics: proving the write landed

Each of these fails silently, with a clean tool result. Keep the reasons
attached to them.

- **`node.clone()` lands the copy on `figma.currentPage`, NOT in the source's
  parent.** `await figma.setCurrentPageAsync(...)` first, then `appendChild`
  explicitly. **`figma.currentPage` defaults to the CURRENT page** (measured
  2026-08-10): the page that mirrors the landing branch - so a stray from an
  unqualified `clone()` or `upload_assets` lands *on the board engineers
  transcribe pixel-perfect*. And a `setCurrentPageAsync` issued by an earlier
  call **does not hold across subsequent `upload_assets` calls**. Both are
  documented further down this file.
- **`appendChild` RESETS the node's `x`/`y`.** Position **after** appending, never
  before. Positioning first and appending second silently discards the position.
- **Re-read the result (`absoluteBoundingBox`) to prove placement.** A
  successful-looking call proves nothing about what the server did - the same
  shape as `upload_assets` returning `success: true` with no `placedOnNodeId`.
- **Do the write and its verification in ONE script** (`/ui-design` section 6):
  split across two calls, a partially applied freeze hides on the page engineers
  build from.
- **A null `getNodeByIdAsync` on an UNLOADED page means "not loaded", not
  "deleted".** `await page.loadAsync()` first, always, before concluding that a
  write landed, that an undo removed something, or that a page is empty: the
  misreading returns a confident wrong conclusion, never an error.

### The bug-versus-feature test

**The same comparison decides whether a reported "bug" is a bug**, and it runs
FIRST on any Figma-referenced bug report - ahead of whatever test the agent's
charter applies before it fixes a bug without the code-change authorizer (its
bug-fix exception), because it is cheaper and disposes of the whole class before
the other tests are needed. It is a **single-file** test, against the current page. Stated in the two
pages' terms:

- app **differs from** the current page -> that page mirrors the landing branch,
  so the app is not where the page says it is -> either a genuine regression or a
  freeze whose implementation has not landed -> a real, actionable gap, and only
  then can any bug-fix exception apply at all. (Check the freeze record first: if
  this task or another froze those frames and the work is still in flight - the
  frames wear the in-build mark - the gap is the in-flight work, not a bug.)
- app **matches** the current page but differs from the incoming page -> the design
  moved on the board where new designs land and **was never frozen across** ->
  nobody started it and nobody accepted it -> **not a bug.** That is new work and
  goes to the code-change authorizer, however it was described. The app matching
  the current page is the app being correct, because the current page is what is
  on the landing branch.

Without it the exception is trivially bypassable: change the design, report the
mismatch as broken, and a new feature ships under a rule written for typos. **The
usual case is entirely innocent** - a design moves, the app no longer matches,
someone reports it in good faith - so this guards against the situation, not the
person, and it tests the **description, not the describer**: anything labelled
"bug" gets the comparison, whoever sent it.

**Run the comparison against the page you resolved by ID.** The by-name route
is actively wrong for this test: page names move, and the name a reader would
reach for ("current version", "ready to build") can sit on the INCOMING page, so
an agent that fetches "the current version" by name compares the app against
*the design that moved* and declares the exact class of new work this test
exists to catch a bug.

## Install

**Asks for:** the design file's key and the slug Figma puts after it in a URL;
four pages of that file by id (the drafts page, the incoming page where
approved designs land, the current page that mirrors the landing branch, and
the tooling scratchpad); the canonical section's name and its id on each of the
two live pages; the design-system library's file key, or none; the design
font; the width of a screen frame; any design files the install has retired;
the hosted MCP endpoint and the path template of the running session's OAuth
credential file, for the fallback path; the repository's screens directory;
where extraction artifacts go and the toolchain that reads them (the artifact
and tools directories, the tree schema, the truth-baseline suffix, the tamper
test command, and the machine-local cache root); and the system that holds the
screen-number registry. For `CONTEXT.md`: whom an agent asks for each design
role, each page's name and link, the backups document and the backup and
release-snapshot page name templates, the page-move harness if the install has
one (where it lives, how it is invoked, whose signed-in browser profile it
uses and who re-signs it), the stripe layer name, the phone frame corner
radius when it is not 40, the install's dated measurements and retired-file
history, the artifact toolchain, and the literals other files match exactly.

**Writes:** `config.json` and `CONTEXT.md`: the coordinates and toolchain
paths, and the local human layer named above.

**Steps:** none beyond writing the files above.
