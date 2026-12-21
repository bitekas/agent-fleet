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

## The install's own tools, and an install without one

**Two tools this skill describes are the install's own, and optional.** The
**page-move harness** moves a page between two Figma files by driving the
editor's own copy and paste; the **artifact toolchain** (`artifacts.tools_dir`)
validates, witnesses, audits, renders and caches the extracted artifacts, in
five roles - the tree validator, the truth-baseline witness, the geometry
audit, the wireframe renderer and the cache tool ("Output artifacts" below
states each). This file states what each must do, as a contract: inputs,
modes, exits and controls. An install's own tool implements that interface, or
the install's `CONTEXT.md` maps each flag, exit and summary field named here to
its own; either way `CONTEXT.md` names where each tool lives and how it is
invoked ("The file and its pages" for the harness, "The artifact toolchain in
this repo" for the rest).

**Where the install has no such tool, do the step by hand, with the same
checks. A check only a tool can perform - the truth-baseline witness's verdict,
a check against the tree schema - is reported NOT RUN, never passed:** "nothing
checked it" is not "it checked clean", and a report that reads it as a pass
hides exactly the drift the tool exists to catch. NOT RUN means there was no
tool to run; it is a different state from a tool that ran and could not issue
a verdict (exit 3, which a tool may print as INCONCLUSIVE or NO VERDICT: one
state under two names). Neither is a pass.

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
  copy, and `/verify-screen-vs-figma` carries the same value as its own
  `repo.landing_branch`)** (`/ui-design`'s implemented page). Changing that branch changes what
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
is why none is written down as a roster. This is one instance of the general
rule stated below - **"do not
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
(`upload_assets`, `node.clone()`) drop their node on the session's
`figma.currentPage`, which can be the CURRENT page - the board engineers
transcribe pixel-perfect - and was, in the one file measured (2026-08-10).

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
   `clone()` and every `upload_assets` call drops its node, which can be the
   page that mirrors the landing branch (it was, in the one file measured,
   2026-08-10). A traversal that repairs itself by moving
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

### Every phone screen frame carries its corner radius and clips its content

**A phone screen frame (`figma.screen_width_px` wide) on either design page
carries the install's phone frame corner radius, which `CONTEXT.md` ("The file
and its pages") gives (for example `cornerRadius 40`), with clip-content on its
ROOT frame, and nothing else about it changes; a screen created from scratch is
created that way.** Components, sections and the agent drafts page are exempt -
the rule is about the artboard that stands for a device, and a device is what
has rounded corners.

**The gate consequence, and it is why the radius must be on the ROOT and must be
the frame's real value:** the reference export of such a frame has transparent
corners while an app screenshot is a hard rectangle, so the pixel arms exclude
the four regions outside the rounded rect - **at the frame's own radius, read
from the extracted tree's root `radius`**, never at a constant (the install's
pixel kit derives the corner mask; `CONTEXT.md`, "The artifact toolchain in this
repo", names where). A frame whose root radius the extraction does not record
is scored against a rectangle the app cannot draw, and nothing else in the kit
can tell that the frame was rounded. A radius on any node that is NOT the root
stays an ordinary app-drawn corner and is still asserted as one.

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
(or step 4) - the superseded mark renames the frame being retired - so the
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
const IN_BUILD = '<In-build mark>';     // the design map's row, e.g. 'IN BUILD - '
const SUPERSEDED = '<Superseded mark>'; // the design map's row, e.g. 'MARKED FOR DELETION - '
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
checks apply. The harness's contract, which the steps below rely on (an
install's own harness implements it or maps it, "The install's own tools, and
an install without one" above):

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
   library pastes with Figma's "Pasted with unpublished variables" toast
   (Figma's editor, measured 2026-10-05). The harness clicks its "Copy
   variables into this file" button when it appears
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
2. **Copy the new frame from the incoming page's canonical section
   (`figma.sections.incoming_final`) into the current page's canonical section
   (`figma.sections.current_final`), both re-derived live (section ids
   re-alias on renames, as the canonical-section trap says), at the FOOT of
   its screen's column** (the layout above) - the same x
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
   registry's provisional form**: a row written before the build exists, which
   the build commit replaces (`CONTEXT.md`, "The artifact toolchain in this
   repo", gives this install's literal form).

   **Resolution is unchanged: the freeze resolves live, by page id and section.
   The registry RECORDS what it found** - it is never a second source to resolve
   from, and never filled by a by-name lookup.

   **This is not bookkeeping.** Where the install's tools RESOLVE these ids
   rather than carrying copies of them - a pixel gate's config binds the
   registry key, and the correspondence kit refuses to run a screen whose oracle
   disagrees with the registry - a missed row does not degrade gracefully: it
   silently points the flat-blue gate at the pre-freeze frame, and the
   correspondence kit refuses the run. **And the reverse binds
   too**: a state added to the registry that no gate binds has no gate at all,
   and nothing else would say so; where the install's registry probe checks
   that every registered state is bound, the addition reds it (`CONTEXT.md`,
   "The artifact toolchain in this repo", names the binding each gate needs).

   **A frame whose id did NOT change needs no row change**, and a frame with
   no `<screen>/<state>` key (a child node, a screen with no truth baseline) gets
   no state row. An ASSET's provenance is recorded instead as a node row in the
   same registry (`/verify-screen-vs-figma` defines both row kinds;
   `/figma-implement-screen` "Assets" says how it is keyed); the literal form
   of each row is the install's registry convention (`CONTEXT.md`, "The
   artifact toolchain in this repo").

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
   The same two markers: the red stripe and the rename that puts the superseded
   mark in front of the original name. Nothing is copied in. It is deleted in phase 2 on the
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
   (`MARKED FOR DELETION - *`), on the design-file owner's confirmation.** Figma
   operational judgment - not a code change.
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
   TASK'S* EDIT INTRODUCED. NEVER THE TWO DELETION MARKERS, AND NEVER A
   DISCRIMINATOR BORROWED FROM AN EARLIER TASK.** The markers (the superseded
   mark and the stripe) cannot do it: phase 1 puts the rename and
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
in-build mark in front of its name (`<in-build mark><name>`; `IN BUILD - <name>`
in the examples), and keeps that name until the work implementing it has been
tested and has landed on the landing branch.** Then the prefix comes off (phase
2 step 3) and nothing else about the frame changes. **The mark is a LITERAL,
character for character, its trailing space included**, under the same
discipline as the superseded mark:
`<N>` -> `IN BUILD - <N>`; `<N> - full view` -> `IN BUILD - <N> - full view`.

**Why a name prefix and nothing else.** The name is what a person reads in the
layers panel and in the frame's label on the canvas, so the mark is visible to
both the agent and the human (the principle the two deletion markers, the
rename and the stripe, follow). It
adds no layer: a child layer would sit inside the frame, composite into every
export and pixel gate taken from it (the reason the deletion stripe needs
`DO_NOT_EXPORT`), and appear as one more node in every extraction.

**The mark is a STATUS, not part of the name, and everything that reads a frame
name treats it that way:**

- **Screen-number parsing strips a leading in-build mark first.** Adding or
  removing the mark is not a rename (the mark is a status, `/ui-design` section
  2), so it burns no number.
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
   `supersedes` - and the new copy wears the mark. **The superseded mark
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
those screens, next to two deletion markers (the rename and the stripe)
nobody will ever action. It is the step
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
  that route is still the correct one, and it must be *asked for*.)
- **When you DO edit a master, report which screens on the current page that
  edit moves.** The edit is an edit, not a deprecation, so it takes no backup
  ("Back the current page up before a frame is deprecated or deleted" above);
  the file's version history is what reverses it. Enumerate the instances, name
  the screens, and hand it over the same way a freeze mapping is handed over -
  by NAME as a Figma link, in that same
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
  explicitly. **`figma.currentPage` can be the CURRENT page**, the page that
  mirrors the landing branch, and was in the one file measured (2026-08-10) -
  so a stray from an unqualified `clone()` or `upload_assets` can land *on the
  board engineers transcribe pixel-perfect*. And a `setCurrentPageAsync` issued by an earlier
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
the other tests are needed. It is a **single-file** test, against the current
page. Stated in the two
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

## Access and harness traps

### An account can hold TWO Figma teams, and only one of them can write

Seats, plans and the `whoami` diagnostic are `/figma-workspace` sections 1 and 2:
run `whoami` before concluding the tooling is broken. What this skill adds is the
shape that misleads: one account can carry a **Full** seat on one team and a
**View** seat on another, so **a file in the view-only team is read-only to the
agent**, and the write tools (`use_figma`, `upload_assets`, `create_new_file`)
fail there on **permissions**, which reads at a glance like a connectivity or
auth failure and sends you debugging the wrong layer. Check which team the file
you are writing to belongs to. `CONTEXT.md` ("The two Figma teams") records this
install's teams and seats.

### If the Figma MCP tools are missing entirely, that is a harness fault, not a dead end

When `ToolSearch` for "figma" returns **nothing** (and for other MCP servers too,
i.e. the whole MCP layer absent rather than one server), the run still completes
by talking to `mcp.endpoint` directly over JSON-RPC with the OAuth token at
`mcp.credentials_path`, pulling the mandatory skill from the server's own
`skill://figma/figma-use/SKILL.md` resource. One trap in that path: **the server
returns no `Mcp-Session-Id` header** (recorded 2026-08-12), so a client that
requires one dies on `initialize`.

**`mcp.credentials_path` is a template, `${CLAUDE_CONFIG_DIR}/.credentials.json`,
and it resolves to the RUNNING session's own file**: expand it with the session's
environment (a subagent inherits its parent's), so every agent uses the Figma
sign-in its own home holds. When `CLAUDE_CONFIG_DIR` is unset or empty, stop: no
file is this session's, and substituting `~/.claude` or another agent's home
borrows somebody else's identity. The sign-in is the agent's own, not an
organization secret, which is why the path is built on the session's config
directory rather than on the install's secrets directory. A host whose Claude
Code keeps its sign-ins somewhere other than that file (a system keychain, say)
has no such file: the check below then prints `file exists: False`, and this
fallback is not available there.

**That file also holds the session's Claude login tokens. Never print, `cat`,
`grep`, `jq` or log it, or any value from it** - a worker checks only that the
keys the handshake needs EXIST, and its client reads the token inside its own
process, never interpolating it into a command line or an output. The check
prints booleans, a timestamp and the name each matching server is registered
under, and nothing else. It reads this skill's `config.json` from the install
context (`fleet where`), and matches every registered server whose name
contains `figma`, so a connector registered under another name is found too.
The match is deliberately NOT `/figma-workspace`'s `mcp.connector_name`: that
key names a connector in the MCP client's own connection record, while this
file keys each sign-in by the name of a server configured in the session, a
different namespace. Measured 2026-12-21: a connector the connection record
listed under its connector name had no entry under that name in this file,
and a server configured by hand had one under its own server name. Matching on
the connector name would report a sign-in that works as absent, and this
fallback can only use a sign-in this file holds:

```bash
CFG="$(fleet where figma-screen-reference config.json)" python3 -I - <<'EOF'
import json, os, sys, time
if not os.environ.get("CLAUDE_CONFIG_DIR"):
    sys.exit("CLAUDE_CONFIG_DIR unset: no credentials file is this session's - stop")
cfg = json.load(open(os.environ["CFG"]))
path = os.path.expandvars(cfg["mcp"]["credentials_path"])
if os.path.dirname(path) != os.environ["CLAUDE_CONFIG_DIR"].rstrip("/"):
    sys.exit("mcp.credentials_path does not resolve into this session's CLAUDE_CONFIG_DIR - stop")
print("file exists:", os.path.isfile(path))
oauth = json.load(open(path)).get("mcpOAuth", {}) if os.path.isfile(path) else {}
figma = [(k.split("|")[0], v) for k, v in oauth.items() if "figma" in k.split("|")[0].lower()]
print("figma entry:", bool(figma))
for name, e in figma:
    print("server:", name, "| accessToken:", bool(e.get("accessToken")), "| refreshToken:", bool(e.get("refreshToken")))
    exp = e.get("expiresAt")
    if isinstance(exp, (int, float)):
        print("expiresAt:", time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(exp / 1000)),
              "| expired:", exp / 1000 < time.time())
EOF
```

**A missing entry, an expired token or a `401` on `initialize` means THIS
session's Figma sign-in is absent or stale.** Report it to the agent that owns the
session; it reconnects with `/mcp`. Never fall back to another agent's file.

The repair is reconnecting the servers (`/mcp`). **Verify a fix like this from a
subagent, not from the main session**: the main session seeing the tools does not
prove a subagent does, and the subagent is where the work happens.

## Resolving a screen number -> frame node id

**A screen number does NOT imply a frame named exactly that number, and the
wrong pick is SILENT.** The canonical section carries **suffixed** screen names,
and one screen number can have **more than one** frame - commonly a full page, a
viewport crop, and an empty state, named `<N> - full view`, `<N> - short` and
`<N> - empty`, with **not one of them named plain `<N>`**. `CONTEXT.md` ("The
live instance of the screen-number disambiguation trap") records this install's
live instance, with the ids it was measured at.

**THE IDS ARE THE PERISHABLE PART; THE LESSON IS NOT.** Any id recorded for
such a frame is corroboration, not a cache: **resolve at request time** with the
recipe below.

The same shape is the **rename trap**: a name-keyed diff of the canonical
section reads a renamed frame as deleted - same id, same geometry. Resolve the
id before reporting a frame deleted (`/ui-design` section 4). Two frames sharing
one screen number, where the wrong pick is silent, is a permanent property of a
design file of this kind.

Since none is named plain `<N>`, an exact-name match does not find the screen -
and it does not *fail*, it lands on a plausible neighbour. An agent that extracts
the viewport crop builds the screen to a crop hundreds of pixels shorter than the
page and never sees what it truncated, while every downstream artifact (tree,
PNGs, per-control isolation diffs, `/verify-screen-vs-figma`'s flat-blue gate) reads perfectly
valid, because they all measure against the reference it chose. **Nothing
downstream can catch a wrong reference. This step is the only place it can be
caught.**

**The disambiguation rule:**
1. Match the number as a **name prefix**, not the whole name - `name=\"<N>\"` *or*
   `name=\"<N> - ...\"`, each optionally preceded by the in-build mark (the
   design map's `In-build mark` row; the freeze section owns what that mark
   means, and whom a marked candidate is for). Enumerate every candidate before
   choosing.
2. **A frame wearing the superseded mark (the design map's `Superseded mark`
   row) is superseded: never extract it**, whatever its position or id.
   Extracting one implements a superseded design **backwards**: with no error
   and no downstream symptom. Step 1's prefix match already leaves a marked
   frame out, because the mark sits in front of the number; this step says
   why it must stay out. **A separate heuristic covers an UNMARKED frame:** a name
   containing `OLD`, `REMOVED` or `DEPRECATED` reads as a retired design that
   nobody marked: never extract it either.
3. Otherwise prefer the candidate whose name marks it current (an unqualified
   number, or a qualifier naming the current design or revision such as
   `full view` or `updated`).
4. **If two live candidates survive that, STOP and ask which one.** Do not pick
   the likelier-looking one: there is no error and no visible symptom to correct
   you afterwards.

**Weak corroboration, deliberately not a rule:** a **higher node-id prefix
indicates a more recently created frame**. Use it only to confirm a choice the
names already made. It must **not** become a decision rule on its own:
duplicating a stale frame mints a fresh id for stale content, so "newest id" and
"current design" are different things.

If the user gave a Figma selection link, use its node id directly (and skip the
recipe below). Otherwise:

Screen node names are the screen's number, optionally followed by a qualifier:
see the disambiguation rule above before matching. The canonical section's size
and gap roster are **not recorded here**: derive them live. How a state of a
screen is numbered is `/ui-design` section 3. **"Do screen `<N>`" means the node whose
name STARTS with `<N>` - not a node named exactly `<N>`, which for some screens
does not exist at all.** Resolve at request time - **never cache the number-to-node
map** - frames are renumbered, reordered and re-sectioned, and a file migration
re-issues every node id:

1. `get_metadata` on the page node (`figma.pages.current`). The result is large;
   Claude Code saves a result that size to a `tool-results/*.txt` file.
2. Grep that file for the name **as a prefix**, so suffixed frames are not missed:
   `grep -oE '<[a-z-]+ id=\"[0-9]+:[0-9]+\" name=\"(<in-build mark>)?<N>( [^\"]*)?\"'`,
   with the in-build mark's literal text, regex-escaped, in place of
   `<in-build mark>` (names are
   JSON-escaped as `name=\"<N>\"`). An exact `name=\"<N>\"` match silently skips
   `<N> - full view`-style names: apply the disambiguation rule at the top of this
   section to whatever it returns. **Do NOT filter on `<frame`**: in every batch
   some screens are `<symbol>` (component masters) or `<instance>` nodes, not
   frames - re-check per extraction rather than assuming a type.
3. **Expect multiple hits and disambiguate**: by the rule at the top of this
   section, and then by subtree. The same integer also matches nested instance
   copies inside composite frames (a low integer can match many nested nodes
   inside the canonical section alone: carousel or list internals, not
   screens). The screen is the hit that is a **direct child of the canonical
   section** (real screens are `figma.screen_width_px` wide). Verify the winning
   id sits inside the canonical section's subtree before extracting, then proceed
   with `get_design_context` / `download_assets` on it.
4. **WRITE THE RESULT INTO THE FRAME REGISTRY** (`paths.frame_registry`, owned by
   `/verify-screen-vs-figma`; `CONTEXT.md` ("The artifact toolchain in this repo")
   carries this install's path), under the
   `<screen>/<state>` key, with the frame's name - without the in-build mark -
   as the `name` label. This step is
   what stops the recipe above from being run again: the next reader cites the
   **key**, and the disambiguation - which of several same-numbered candidates is
   the screen - is recorded instead of re-derived, one reader at a time, with a
   silent wrong pick each time. It does NOT make the registry a resolution source:
   resolution is live, by page id and section; the registry records what the live
   walk found.
   **If the key already exists and holds a DIFFERENT id, that is a FINDING,
   not a number to overwrite.** Either a freeze ran and did not write its row -
   in which case the old id belongs in `supersedes` and the freeze owes the edit -
   or this resolution picked the wrong candidate, which is the silent failure the
   whole section is about. Overwriting the row makes both indistinguishable and
   retires the ability of the install's registry probe, where it has one, to red
   the citations of the id you just replaced. Neither applies when the id you
   resolved already rides a provisional row - a row the freeze writes before
   the build exists, which the build commit replaces (`CONTEXT.md` ("The
   artifact toolchain in this repo") gives this install's literal form): that
   is a freeze that landed before its build, and its build commit owes the edit
   (freeze step 3a).

## TEXT-EDIT GATE: the design font must resolve in Figma's cloud sandbox (probe before every text write)

Every text node in the design uses one typeface (`figma.design_font`).
The MCP server executes Plugin API code in **Figma's hosted cloud sandbox**;
there is **no desktop app and no local machine anywhere in the loop**. The
sandbox's font catalog is the Google Fonts set **plus fonts uploaded to the
authenticated Figma account** ("Your uploaded fonts", built for exactly the
MCP and agent case; measured 2026-07-17). **A font absent from both** makes every text node report
`hasMissingFont: true`, makes `loadFontAsync` throw *"the font family '...' does
not exist"*, and makes **setting `node.characters` throw and mutate nothing**:
the refusal is atomic, so attempting it is safe, but it can never succeed.

The current state on this install, and the re-upload remedy, are in `CONTEXT.md`
("Font state") with the date they were measured. Whatever that says:

- **Probe before every text-edit task anyway:** check `hasMissingFont` +
  `loadFontAsync` on the target node FIRST, and report a failed load as a blocker
  instead of improvising. Where the design font is not in the sandbox's Google
  Fonts set, working text writes rest entirely on an account-level upload
  staying in place, and nothing announces its removal.
- **A correct-looking screenshot is NOT evidence the font is loadable.**
  `get_screenshot` renders with Figma's full production catalog, so the design
  screenshots perfectly even when the sandbox cannot load the font. **Only
  `hasMissingFont` / `loadFontAsync` tell the truth**: never infer font health
  from a render.
- **NEVER force a text edit through.** The only "workarounds" Figma offers are
  **substituting the typeface** or detaching/restructuring: both **silently
  corrupt a live design file that engineers transcribe pixel-perfect**, and both
  still screenshot perfectly.

This is extraction-critical and lives here (in the skill every extraction loads)
rather than in any one agent's private memory. That distinction is not cosmetic:
a fix kept where only its author reads it is rediscovered, at full cost, by
every other agent.

## IMAGE-FILL GATE: `upload_assets` reports success whether or not it bound anything

**`upload_assets(nodeId)` returns `success: true` even when it did not place the
image.** Measured 2026-08-10: **one call in seven** returned a perfectly healthy
response carrying an image hash, with **no `placedOnNodeId`** - and left the
node's previous fill untouched. The panel rendered with the OLD artwork, and
nothing in the tool result said so.

**`placedOnNodeId` is the receipt. `success` is not.** Read it back on every
call; treat its absence as a failed bind, not as a formatting quirk.

**A CLEAN RUN IS NOT EVIDENCE THE TRAP IS GONE, AND THIS SENTENCE IS HERE TO
STOP THE NEXT PERSON CONCLUDING IT WAS FIXED.** The miss rate is roughly one in
seven, so a 2-for-2 or a 3-for-3 batch binding perfectly is the ORDINARY outcome
of a surface that still drops calls: it is what the trap looks like most of the
time. **Read the receipt on every call, every time, including the call after
a batch that just worked** - and never let "I ran it and it was fine" retire the
check. **A repeat call over nodes already carrying the intended image is
indistinguishable from a silent no-op**, so a re-run is not a way to confirm a
bind either; the receipt is.

**The reliable route** is to bind through `use_figma` instead, replacing **only
`imageHash` on the existing IMAGE paint** and leaving `scaleMode`,
`imageTransform` and `opacity` as they are - then verify the paint before and
after. Rebuilding the whole paint object is how a correct image arrives at the
wrong crop or scale, which reads as a design error rather than a tooling one.

**Verify by looking at the rendered pixels**, never by re-reading the coordinates
you just wrote. A defect of this class is legible at a glance in a render already
on disk, and invisible to anyone reading the numbers back.

### `upload_assets` leaves STRAY FRAMES, and it drops them on the CURRENT page

Every upload creates a frame named after the source file, in addition to binding
the paint. **They land on whatever Figma considers the current page - and a
`setCurrentPageAsync` issued by an earlier `use_figma` call DOES NOT HOLD across
subsequent uploads.**

**`figma.currentPage` is not the page you are working on: it can be the CURRENT
page** (`figma.pages.current`, the page built from), **and was in the one file
measured (2026-08-10)**: the page that mirrors the landing branch and that
engineers transcribe pixel-perfect - so the destination for a stray can be the
worst possible one.

Measured 2026-08-10: a batch of uploads dropped **six stray frames onto the
current page** while the agent was working on a scratch page entirely, and
nothing in the tool result mentioned them.

**So: after any batch of uploads, sweep for strays named after your own upload
files, and check every design page specifically** - drafts
(`figma.pages.drafts`), incoming and current - **not just the page you think
you are on.** The current page was the destination in the one file measured, so
it is the likelier one; the incoming page is never built from, and an agent
writes to it only by moving an approved draft onto it (the drafts rule under
"Figma coordinates (single source of truth)"), so a stray there is a write it
was never allowed to make. A stray frame on any design page is worse than a
wasted node: it is indistinguishable, to the next person opening that page,
from a deliberate addition.

### It is NOT only uploads. `node.clone()` strays the same way.

Measured 2026-08-11: **`node.clone()` does not clone into the source node's
parent - the copy lands on `figma.currentPage`.** Two frames created as children
of a section on a scratch page arrived on **the current page**, from a job that
uploaded nothing at all, and again nothing in the tool result said so.

So the sweep is owed after **any** node-creating operation, not just after
`upload_assets`.

### A stray-sweep baseline taken WITHOUT `loadAsync` is worse than no baseline

`figma.root.children[i].children` is **partial** until you `await
page.loadAsync()` on that page. An unloaded pre-write baseline reads pages at a
small fraction of their true child counts, and a later loaded read makes a page
appear to grow many times over - which reads exactly like *"my writes just
damaged this page"*.

That is the trap: the unloaded baseline does not merely under-report, it
**manufactures a phantom diff** that sends you hunting damage you did not do,
and it would equally hide a real one.

**Prefer a check that needs no baseline at all**: every node you create in a
session shares an id prefix, so filter each page's children for your own prefix
and expect zero at page level. That answers "did I leave anything behind" with
no dependence on a count taken before you started.

### The prefix finds CANDIDATES. It does not prove OWNERSHIP.

**Figma allocates node-id prefixes FILE-WIDE, not per session.** Another writer
working in the same file at the same time gets ids in the same band as yours.

So the sweep is **sound in the direction it is used for and unsound in the
reverse**:

- **No false negatives.** Your own nodes really do carry your band, so
  filtering by prefix will always surface a stray you left. As a "did I leave
  anything behind" check it is correct.
- **It cannot attribute.** *"This node is in my band, therefore it is mine"*
  is false. Measured 2026-09-03: a stray sweep flagged three frames on a
  scratch page that the session had never created - another writer's nodes had
  simply fallen in the same band.

**The dangerous form is the inverse of the same error**, and it is the one
that reaches a person: *"these new nodes are NOT in my band, therefore someone
else made them"* is the reading an agent reaches for when it tells a designer
which mid-build edits are theirs. It can be right; nothing guarantees it, and a
wrong answer there means either claiming someone's work or deleting it.

**The fix is one clause, and it costs nothing: sweep by prefix to find
candidates, then confirm by NAME and CONTENT before claiming or disclaiming
any of them.** You are already reading those nodes to decide what to do with
them; read the name too.

## Frame discovery gates

- Frame naming does **not** necessarily mirror route names - a file can name
  frames descriptively (`profile - editing - photo`, `profile - delete -
  confirm`, `profile - saved`), often with several state-variants of one screen,
  plus decorative label frames that are **not** screens (real screens are
  `figma.screen_width_px` wide).
- **Gate: when the route-to-frame mapping or the set of canonical state variants
  isn't obvious, list the candidate frames and ask the user which one(s) are
  canonical, in plain message text, before extracting.**

### On a board built by cloning, fix the defect's SHAPE, not the instance you were named

A brief says "fix the avatar on `profile - detail`". You fix that node, and the
same defect is still on every frame the block was cloned into since.

Sweeping instead for the defect's *shape* - a layer-name pattern, a fill, a
missing stroke - finds every copy, across every frame, including the ones made
after the defect was first noticed.

**This is a property of how such boards are made.** Where frames are produced
by `clone()` from a sibling, a flaw present at clone time is reproduced exactly
and silently, and the copies do not announce themselves. **The instance someone
noticed is evidence of a class, not the extent of it.**

**How to apply:** when you are told to fix a specific node, spend one query
first turning the instruction into a predicate - the layer name pattern, the
fill, the missing stroke, the wrong hex - and run it across the page. Fix every
hit, and report the count. If the count is one, you have lost nothing; if it is
six, you have saved five follow-ups and a board that stays half-fixed.

The same logic runs backwards for **cleanup**: before deleting something you
believe is yours, check whether the shape you are matching also describes a
sibling somebody else cloned. See "The prefix finds CANDIDATES" above.

### A NAME IS NEVER AN IDENTIFIER - not a page's, not a frame's, not a node's

The by-id rule at the top of this skill is stated for pages. **It holds just as
hard one level down**, and a name-based lookup does not fail loudly - it returns
a confident wrong answer.

Three shapes it takes:

- **"This screen does not exist in the file."** A sweep for frames named after
  the screen, across every page, returns zero when every copy of the screen is
  named the bare word **`Frame`** - and the zero gets reported as a fact about
  the file. What follows is a design rebuilt from an outlined SVG export instead
  of cloned from the live frame, and such an export clamps corner radii to h/2
  and reports stroke boxes as component sizes, so wrong geometry values get
  baked into every screen that uses the component, as literals.
- **"Reorder the nav tabs by layer name."** Several nodes in one frame can carry
  a tab's layer name, legitimately - design-system instance internals inherit
  the name from their remote master - so matching on it corrupts nodes that are
  not the tab. The correct key is the tab label's own `characters`.
- **"That page is gone."** A page resolves fine early in a job and later
  enumerates as absent, because the reference was carried by name across a
  rename.

**So: a zero result from a name search means your search could not see it. It
never means the thing is absent.**

**Find a screen by GEOMETRY, not by name.** Enumerate every page's frames and
filter on size - a real screen is `figma.screen_width_px` wide - then look at
thumbnails. Names are for reading back to a person (the counterpart rule above),
never for deciding what exists.

**Three controls, all cheap, each of which catches a false negative a name
search hands you:**

1. **`await page.loadAsync()` before concluding anything is absent.**
   `figma.root.children[i].children` is partial until then, and **a `null` on an
   unloaded page is indistinguishable from a deletion.** Same root cause as the
   phantom-diff trap above. **It is necessary and NOT sufficient**: on a page
   loaded with `loadAsync` alone, `findAll`/`findAllWithCriteria` have been
   measured returning a short list of a frame's nodes with no marker - so an
   absence read off one of those calls needs the two-way count in "Enumerating a
   FRAME'S NODES" above, not just the load.
2. **Descend into sections.** A board whose single top-level child is one section
   returns "no frames" to a children-only enumeration.
3. **Run a positive control before you trust a negative.** Point the same query
   at a page you know is populated and confirm it returns hits. That one step is
   what converts "it isn't there" into "my instrument cannot see it", and it is
   the difference between reporting a finding and reporting an artifact of your
   own method.

## Design-consistency gate (surface likely Figma bugs, don't transcribe them)

The truth-value rules below demand transcribing Figma's numbers **verbatim** - but a designer's file can itself contain mistakes, and blindly encoding a mistake bakes it into both the implementation and the audit. While extracting, watch for values that look like **bugs in the design**, not intent:

- Inconsistent padding/margin/gap for the **same component** across its instances or against how that component is spaced on other screens.
- An odd position, size, font size/weight, color, or radius that diverges from the same component in code or on sibling screens with no apparent reason.
- Anything else that reads as a slip (a control nudged a few px off a grid everything else snaps to, one label a different size than its identical siblings, a stray opacity).
- **Homoglyphs in text: check CODEPOINTS, not glyphs.** A label whose first letter is **CYRILLIC CAPITAL LETTER ES (U+0421)** where a Latin C belongs is **invisible in any screenshot** and survives every pixel gate, because it renders identically: only dumping `characters` codepoints catches it. Transcribed "verbatim", it ships a Cyrillic letter into product copy, breaking search, `getByText` selectors, and screen readers. `CONTEXT.md` ("Shared component masters on this file") records this install's worked instance and where it was written up. **Dump the codepoints of any text you transcribe** rather than reading the glyphs; treat a non-ASCII codepoint in English copy as a design bug and surface it.

**Gate: when you spot such a discrepancy, do NOT silently normalize it and do NOT silently transcribe it - surface it to the user, in plain message text, with both readings (the Figma value vs. the established code/other-screen value) and let them decide** whether it's intentional or a design bug to fix. **Name the element and the frame it sits on**, each as a name link. Record the decision in the tree node's `styleNotes`. Only genuine ambiguities go to the user. Obvious pixel-level rounding is not a discrepancy.

## EXPORT-EXCLUSION GATE: `DO_NOT_EXPORT` in a layer name

**A layer whose name contains `DO_NOT_EXPORT` never reaches an asset - not as
the export's subject, and not as ink inside somebody else's export.**

**The marker lives in the LAYER NAME**, because Figma gives a node no metadata
field an agent can read. Anything is legal around it - `Chrome / Status bar
[DO_NOT_EXPORT]` - the check is a substring match on `node.name`, case
sensitive, and it is inherited: **a node is excluded if it or any ANCESTOR
carries the marker.**

**Why this is a gate and not a preference: what it costs when it fires.** An
asset exported with the mock's chrome in it ships that chrome **painted into its
pixels** - a white sheet from the mock, the status-bar icons (signal bars, wifi,
battery) - and in the app those pixels land near where the real chrome draws, so
they read as a rendering bug rather than as artwork. **Cropping the asset fixes
a symptom**: whatever sits near an edge the crop did not take survives it. And an
asset repaired by hand **must never be re-exported** from its frame, because the
re-export re-bakes what the repair removed; record that beside the asset.
(`CONTEXT.md` ("Export-exclusion: the marker inventory") names this install's
incidents, the asset and the probe.)

**A probe for baked chrome must be two-sided.** **iOS draws status-bar
chrome in the LIGHT style over a dark background**, and a full-bleed coloured
screen can be a dark background, so a probe that looks only for *dark* ink passes
plainly visible white glyphs at exit 0. A one-sided check on a two-sided problem
reads as coverage while catching nothing. Look for both, keep the one-sided
version as a negative control, and state the residual in the probe's header
rather than papering over it: luminance is hue-blind, so mid-grey chrome still
passes.

The common cause is structural, so it will keep happening without a rule: **a
Figma screen frame contains phone chrome so the mock looks like a phone**, and
every export path this file documents behaves as a **region screenshot** rather
than a node export (see the `download_assets` and `get_screenshot` warnings in
artifact 2). A region takes whatever is in the region. The app draws its own
status bar and home indicator, so baked chrome is always wrong and always
invisible in review, because the export *looks* correct.

**How to apply, in order:**

1. **Before exporting anything, read the names of the subject node and its
   descendants.** If the SUBJECT carries the marker, do not export it at all and
   say so in the report.
2. **If a DESCENDANT (or an overlapping sibling inside the export region)
   carries it, hide it before the export and restore it after** - set
   `visible = false` via a `use_figma` script, take the export, set it back.
   Hiding is the only reliable exclusion, precisely because these tools composite
   a region. **Restore in the same script**, so an error between the two calls
   cannot leave the design file with chrome switched off.
3. **Verify the export, not the call.** Re-read the asset and confirm the
   excluded ink is gone. `ok: true` says nothing about what is in the pixels;
   an export carrying chrome returns success exactly like a clean one.
4. **This governs ASSET exports (artifact 2), not the 2x reference PNGs
   (artifact 3).** A reference screenshot is a picture of the mock and is
   *meant* to include the chrome. An asset is ink the app will paint, and the
   app paints its own chrome.
5. **A marker you did not expect is a finding, not an obstacle.** Report which
   layers were excluded, rather than quietly working around one.

**The markers DECAY, and silently.** Where the chrome masters are **remote**,
the master-rename route does not exist from the design file and every marker is a
**per-instance name override**. Two consequences:

- A designer using **"Reset all changes"** on an instance restores the library
  name and **wipes that instance's marker**, with no other visible effect.
- Any chrome instance **added after a marker sweep arrives unmarked**, carrying
  the library name.

So **coverage is a claim with a date on it, not a standing property.** Re-sweep
before trusting it, rather than assuming a recorded count still holds
(`CONTEXT.md` ("Export-exclusion: the marker inventory") carries the last one).
The durable fix is renaming the chrome
masters in the **library** file, which propagates and cannot be reset away; until
that happens, treat an unmarked status bar or home indicator as a decayed marker
rather than as a design decision. Watch for **two different remote masters
shipping the same element**: one concept then needs two passes.

### Chrome can be NESTED inside another instance, and a walk that prunes at the ancestor LOSES it

A screen frame usually carries the status bar and the home indicator as **direct
children**. Not always: a frame cloned from another flow can arrive carrying that
flow's **nav instance**, with the status bar as a child of the NAV rather than of
the frame.

**An extraction walk that prunes at the nav therefore records the nav and
never sees the status bar** - and every downstream consumer that recognises OS
chrome **by node name** then finds none. The tree is not wrong about anything it
contains; it is silently INCOMPLETE, which no schema, no validator and no truth
witness can detect, because there is nothing there to be wrong.

**The symptom is a state whose numbers are quietly incomparable with its
siblings', not a red.** One state's OS-chrome row mask lacks the status-bar
rows its sibling states have, so the status bar the app never draws enters BOTH
that state's percentages *and* its denominator, and its hotspot scan carries a
cluster that is the battery glyph. Every number is internally consistent and
none of them can be put beside the sibling states'.

**So: prune at the chrome node ITSELF, never at an ancestor that may contain
one.** **The node you recover this way is instance-internal** - its id has the
`I<a>:<b>;<c>:<d>` shape - **so `get_metadata` and `download_assets` cannot
address it at all**, and the geometry has to come from `node.absoluteBoundingBox`
in a read-only `use_figma` script. That route, and why it is the only one for
these ids, is in artifact 1's truth-value rules below; a walk that recovers the
node and then reaches for `get_metadata` gets nothing and reads it as the node
being absent again. Pruning at the status bar and the home indicator keeps their internals
(signal bars, battery, wifi) out of the tree, which is all the prune is for; a
nav's own children are ordinary design content and belong in the tree anyway.

**The cheap check, and it needs no baseline:** derive each state's chrome mask
from the finished tree and compare the states against each other. Two states of
the same frame height that mask different rows is either a real design difference
or a walk that missed something - and it is a question worth asking every time,
because the tree cannot answer it from the inside. (Where the install's geometry
audit makes that comparison mechanically, a reader of its chrome-asymmetry
warning should suspect the extraction before suspecting the design.)

**Marking is a design-file responsibility.** The markers are added in Figma to
system UI elements (status bar, home indicator, and anything else that exists
only to make a mock read as a phone). An unmarked chrome layer is a gap in the
design file, not a licence to export it - apply the rule on recognition and
flag the missing marker.

## Output artifacts (all under `<artifacts.dir>/<screen>/`, gitignored)

This skill ships no scripts. The five artifacts below are its contract; what
validates, witnesses, renders and caches them is **the artifact toolchain**, the
install's own tools under `artifacts.tools_dir`, and `CONTEXT.md` ("The artifact
toolchain in this repo") names each tool and how it is invoked. The tree's
schema (`artifacts.tree_schema`) is the install's own too: every tree field
this file names is a floor that schema carries, never the whole of it. This
file refers to the toolchain by role:

- **the tree validator** - checks a tree against `artifacts.tree_schema`, and
  holds the one colour encoder; every tool that reads a tree runs it first;
- **the truth-baseline witness** - modes `write` and `check` for a tree's
  tracked baseline, `images-write` and `images-check` for an image set with no
  tree, and `selftest`; a check exits 0 on a match, 1 on drift, 3 when it
  cannot issue a verdict (INCONCLUSIVE), and 2 on bad usage or an IO error.
  `write` takes one
  flag that accepts a moved truth value and one that accepts a re-exported
  reference image; `artifacts.tamper_test` is the hermetic test proving the
  witness fires in both polarities;
- **the geometry audit** - measures the built screen against the tree;
- **the wireframe renderer** - draws one state of a tree as labeled boxes;
- **the cache tool** - keeps and restores artifact sets under
  `artifacts.cache_root` (`populate`, `status`, `restore`; a refusal exits 3).

An install that lacks one of these follows "The install's own tools, and an
install without one" above; the artifacts keep the same contract either way.

### 1. `reference-tree.json`: the component tree

**Before writing the walk that produces it, read "Chrome can be NESTED inside
another instance" above.** It is the one rule about how far the walk DESCENDS,
and the failure it prevents is a tree that is not wrong about anything it
contains - only incomplete, which no schema, no validator and no truth-baseline
witness can see.

The screen broken down recursively: components -> subelements -> final primitives. Each node: position, size, opacity, render specifics (fill/stroke, radius, font, `styleNotes` escape hatch), selector for the DOM audit, and `assetRef` links into artifact 2. One `states[]` entry per canonical state frame.

- **Contract:** `artifacts.tree_schema` - the schema file documents every field; never restate the field list here. Validate after writing, with the tree validator (which also runs inside every consuming tool). Unknown fields are hard errors by design.
- **A COLOUR IS WRITTEN BY ONE ENCODER, THE TREE VALIDATOR'S, NEVER BY A CONVERSION INLINED IN THE WALK.** The Plugin-API walk returns the raw floats - `paint.color` and `paint.opacity` - and the tree side encodes them. Figma stores a 30 % paint as 0.30000001 and 0.3 x 255 = 76.5, so a walk that truncates writes `4C` where the encoder writes `4D`; every odd-tenths opacity splits the same way. A PAINT opacity is the colour's alpha byte; the LAYER opacity (`node.opacity`) is the tree's own `opacity` field, and folding one into the other records a different drawing. A census over the tracked baselines that reds on one colour written as two different bytes is the check that keeps a second encoder from creeping back in.
- **A GITIGNORED ARTIFACT SET THAT BELONGS TO NO SCREEN GETS THE SECOND WITNESS, the witness's `images-write` / `images-check`.** The truth-baseline freeze below hangs off a `reference-tree.json`; some oracles have none - a set of Figma renders a pixel gate diffs against, say - and without this witness nothing can tell a CURRENT copy of such a set from one harvested off an older freeze. A gate that refuses loudly when a file is ABSENT makes a fresh worktree safe and a stale one silent.

  `images-write` records the set's manifest, a file beside the set directory that is TRACKED, unlike the set; it takes an include pattern and an optional exclude pattern. `images-check` compares the set against it (0 match, 1 drift, 3 INCONCLUSIVE). `CONTEXT.md` ("The artifact toolchain in this repo") gives both invocations and the manifest's path.

  **`include` and `exclude` are BOTH membership rules and they pull in opposite directions.** A set directory usually holds the gate's own RUN OUTPUT beside its INPUTS; a witness over the output reds on every run of the gate it guards, which is how a witness gets switched off and takes its inputs with it - so the output is DECLARED out with `exclude`. Everything matching neither pattern is reported UNWITNESSED and reds, and `images-write` refuses outright rather than blessing it: the person regenerating a set is the only one who knows whether a new filename is an input or an output, and a manifest that leaves the question open hands it to someone with no way to answer.

  **It witnesses BYTES, not parity with the design.** It can say the renders CHANGED; it can never give them back, and it cannot see them go stale against the live frames. Say which of the two you have when quoting a green. **Three outcomes, never two** - and the third is what earns it: a manifest that records nothing, a set whose files are ALL absent, and a set where even ONE recorded file is absent are each INCONCLUSIVE, never `match`. "N of N agreeing" is a true sentence about the files a run managed to open and says nothing about the ones it did not.

- **FREEZE THE TRUTH BASELINE - the last step of every extraction, and it is not optional.**

  With EVERY reference PNG, flat-blue variant and asset export already on disk,
  run the witness's `write` on `<artifacts.dir>/<screen>/reference-tree.json`
  and stage `<artifacts.dir>/<screen><artifacts.baseline_suffix>`, which is
  TRACKED, unlike the tree (`CONTEXT.md` ("The artifact toolchain in this repo")
  gives the invocation).

  **ORDER MATTERS, AND THIS IS THE STEP WHERE GETTING IT WRONG IS SILENT.** The
  baseline witnesses TWO oracles - the tree, and the reference IMAGES (checksum +
  dimensions per file). `write` records the images it can SEE, so a freeze taken
  before the PNGs and assets have landed would witness a shorter set. The
  witness REFUSES rather than doing that, naming the images the new baseline
  would drop, so the failure is loud; the remedy is to finish the extraction
  and re-run, never to reach for a flag.

  **When a RE-freeze is legitimate** (a real design update, re-extracted from
  Figma), `write` refuses again and names the flag that accepts that specific
  oracle: one for a moved truth value, one for a re-exported reference. Each
  unlocks only its own half, on purpose, so accepting a design's new geometry
  cannot quietly accept a swapped PNG as well.

  **The LAST thing `write` does is put the set into the machine-local artifact
  CACHE, and this needs no step of your own** - it says how many files it wrote
  to the cache, or why it did not. Same for `images-write`. See "The artifact
  cache" below for what that buys and what it deliberately is not;
  `<artifacts.cache_root>` is the per-install path, and reading that key is the
  only thing that knows it.
  Expect the resulting diff to be reviewed by someone who is not the person whose
  red it closes.

  **Why this step exists.** The tree is **gitignored**, so git cannot witness an edit to it - and the tree is the ORACLE every geometry audit measures the app against. Once an implementing engineer legitimately edits it, its integrity is unverifiable *by construction*: a **selector** rebind (legitimate, routine: the screen code moved a testID) and a **truth** edit (geometry, copy, colour, font, or an `audit` suppression, i.e. changing what "correct" means to close out a stubborn red) look identical to git and to a checksum. The baseline is a **tracked projection of the tree's truth values**, so those two become separable after the fact: a rebind produces no diff, a truth edit produces a legible one naming the node and the old->new value. For the TREE it records values rather than a hash deliberately: when the witness fires, the only useful question is *changed from what*, and a hash cannot answer it. **For the reference IMAGES it records a sha256 and the intrinsic dimensions, and that is not an inconsistency**: a PNG has no legible projection - there is no diff of a picture a reviewer can read in a JSON file - so the choice there is a checksum or nothing, and the dimensions ride beside it because they are the one part a person can act on ("somebody re-exported at the wrong scale"). Same rule, applied twice: witness the most legible thing the artifact admits.
  - **The baseline path is `<artifacts.dir>/<screen><artifacts.baseline_suffix>` - a FILE directly in that directory, deliberately outside the directory-only ignore rule.** Do not tidy baselines into a `baselines/` subdir: that silently un-tracks every one of them and the witness keeps passing while witnessing nothing.
  - **`write` is a separate, deliberate command: never call it from the extraction script.** A baseline regenerated by whatever regenerates the tree agrees with itself and proves nothing. The integrity anchor is that the regeneration shows up in `git diff` and gets reviewed.
  - **Adding the selector to a node later does NOT require a re-freeze**: that is the whole separability property. Re-freeze only when a *truth value* legitimately changed (a real design update), and expect the baseline diff to be reviewed as part of that change.
  - Every toolchain tool that loads a tree checks it against its baseline first, so the geometry audit and the wireframe renderer refuse a drifted tree. A screen with **no** baseline warns loudly and is reported **INCONCLUSIVE**, never green - "nothing to compare against" is not "compared and identical".
  - The witness projects the tree through a DENY-list of non-truth fields (the selector among them), not an allow-list: a field a later extraction adds to the schema is then protected the day it lands, and exempting it is a deliberate, reviewable act. An `audit` suppression counts as truth, because widening a tolerance until a red goes green changes what "correct" means. The full rationale is the header of the install's witness (`CONTEXT.md` ("The artifact toolchain in this repo") names it). The hermetic tamper test proving both polarities is `artifacts.tamper_test`.
- **LIVING SCHEMA rule:** when the screen has a Figma element specific the schema can't represent (blend mode, shadow stack, text property, ...), **extend the tree schema** with a structured field (additive-only, new fields optional) **and report the schema change to the user in the same turn** (what was added, which element forced it). `styleNotes` is for one-offs; a property recurring across screens gets promoted to a field.
- **Truth-value rules (zero tolerance for transcription drift):**
  - **IS THE NODE TRANSFORMED? Ask this FIRST, for every node, before you copy a single number - the answer picks the source of truth, and getting it wrong fails SILENTLY.**

    | Node | Source of truth for x/y | Why |
    |---|---|---|
    | **Untransformed** (the overwhelming majority) | **`get_metadata`'s numeric x/y/w/h** | Self-consistent; design-context CSS is relative to the parent and easy to misattribute. |
    | **Transformed** - rotated **or flipped/mirrored** | **`node.absoluteBoundingBox`** (read-only `use_figma` script), else **`get_design_context`** | **`get_metadata`'s x/y is PRE-TRANSFORM** and cannot be trusted - see below. |

  - **Untransformed nodes: numbers verbatim from `get_metadata`'s numeric x/y/w/h.** Mind which parent each node is nested under and sum ancestor offsets numerically. **Do not hand-derive an untransformed node's position from design-context CSS**: `calc(50% + Npx)` is relative to the node's parent, which is easy to misattribute, and a transcription error poisons both the implementation and the audit (they'd agree with each other and both be wrong: the audit is only as good as the independence of its truth data).
  - **TRANSFORMED nodes - `get_metadata`'s x/y IS WRONG AND NOTHING FLAGS IT.**
    - **Mechanism (this is the whole rule: internalize it and the rest follows): `get_metadata` reports x/y PRE-transform, but w/h as the POST-transform AABB.** The two halves of the same rect are in **different coordinate conventions**, so the pair is internally inconsistent: x/y is *not* the corner of the w/h box. Design-context encodes the transform **explicitly** and is self-consistent. **This is the one place the "never hand-derive from design-context" instinct is exactly backwards**: for these nodes design-context is the *better* source, not the forbidden one.
    - **It is NOT rotation-only. Flips/mirrors hit it identically**: a horizontally-mirrored vector reported x off by **exactly the node width**. Treat *any* transform as the trigger.
    - **The same trap exists on the WRITE side:** setting a rotated node's `.x`/`.y` via the Plugin API positions its **transform origin, not its rendered box** - and two mirror-rotated siblings (a pair of ellipses at +/-90 degrees) given the SAME `.y` rendered **at different heights**, silently un-leveling geometry the edit was meant to align. Rule: when moving any transformed node, compute rotation-corrected target values per node, and **prove the result by re-reading `absoluteBoundingBox` after the write**, never by the symmetry of the values you wrote. Symmetric inputs to asymmetric transforms are the write-side "both wrong, both green."
    - **A DIFFERENT write-side block, easy to mistake for the one above because both present as "the write did not take": you CANNOT resize an instance's internals proportionally.** Figma refuses `x`, `constraints` **and** `rescale` on instance sublayers (`"This property cannot be overridden in an instance"`) and permits only `resize`, which is useless for anything built as a composite: a glyph whose inner artwork is pinned `CENTER`/`MIN` stretches its frame under `resize` and leaves the artwork at its original size. There is no override path; the choices are (a) **detach** the instance, which is correct for a scratch mock and must be flagged as such on handover, or (b) **change the component master** and let every instance follow, which is the only correct route for anything that ships. Say which one a mock used: a detached copy that reads as an instance is how a design gets approved and then cannot be built the way it was shown. **Route (b) is a WRITE TO THE CURRENT PAGE, and needs an explicit instruction plus a report of the screens it moves**: every frame on that page that instances the master changes with it, silently, moving both a frozen build reference and the mirror of the landing branch. The rule and its honest residual: "Editing a shared component master IS a write to the current page", in the freeze section above.
      - **Do NOT generalise that refusal to every property. `name` IS settable on an instance sublayer, and the override persists** (measured 2026-08-13). The instinct built from the geometry refusals says "instance internals are read-only", and acting on it leaves every chrome node whose master is remote permanently unmarked, since a name override on the instance is the only way to mark it. Probe the specific property before concluding it is blocked; the blocked set is geometry and constraints, not the whole node.
      - **`remote: false` does NOT mean "editable in this file", and a lookup that resolves does not mean "live".** A node can report `remote: false` and resolve through `getNodeByIdAsync`, children and all, while its parent chain reaches no page: a deleted master, which Figma keeps addressable for the instances still pointing at it. Walk the parent chain to a `PAGE` before treating the node as a live local master. (`CONTEXT.md` ("Shared component masters on this file") records this install's measured instance.)
    - **How to detect:** the node's design-context carries an explicit `rotate(...)`/`scale(-1,...)` transform, and its own box disagrees with metadata's w/h. Cross-check the maths: an unrotated square of side `S` at angle `t` has AABB `S x (cos t + sin t)` - if that reproduces metadata's w/h, metadata's x/y is not its left/top edge.
    - **The arbiter, in order - do NOT pick by reasoning:**
      1. **Best: ask Figma for the post-transform box.** A read-only `use_figma` Plugin-API script: `node.absoluteBoundingBox` minus the frame's box. This is authoritative geometry, not an inference. (Also the only way to get numbers for instance-internal `I...`-prefixed nodes, which `get_metadata` cannot address at all.) **Connector caveat: `use_figma` DOES return output - but only via an explicit `return` statement.** Wrap the value in `return ...` and it comes back fine; a bare trailing expression yields nothing. Verify writes by screenshot regardless.
      2. **Next: `get_design_context`.** It encodes the transform explicitly and is self-consistent (the Mechanism bullet above), so for a transformed node its position is the better reading, not the forbidden one.
      3. **Fallback: scan the render's ink.** Take the 2x reference PNG, scan the rows/columns around the node for its **leftmost/topmost non-background pixel**, halve to CSS px, compare against both candidates. The one that matches the ink wins.
    - **Record it in the node's `transform` field** (schema-enforced, not prose): the rotation/flip, the pre-transform box, and a **required `source`** naming which arbiter produced x/y. The field's mere presence is the flag that metadata's x/y was untrustworthy for that node. `source` is an enum of the three arbiters - **`get_metadata` is not among them and cannot be written**, so a tree that took the wrong source fails validation instead of failing silently. Prose in `styleNotes` is where this hides from every check; don't put it there.
    - **Why this rule is worth its length:** the error lands on either axis, in mirrored and rotated nodes alike - x off by exactly the node width for a mirror, tens of pixels on y for a rotation, enough to move a state's pixel diff by double-digit percentage points - and in every case the truth tree and the audit **agree with each other and are both wrong** - "both wrong, both green", the exact failure this file's Design-consistency gate and `/verify-screen-vs-figma` warn about. `CONTEXT.md` ("The artifact toolchain in this repo") names the trees the worked examples live in.
  - **A `LINE` node's `y` is where its stroke band TERMINATES, not where the stroke CENTRES - and a LINE is not transformed, so nothing above catches it.**
    - **Mechanism:** a `LINE` has zero height and its stroke paints a band *around* the geometry. A **1px CENTER-aligned** stroke at `y=487` paints the pixel band **[486, 487]**, so its rendered centre is **486.5**: half a pixel off the number the node reports. Comparing that `y` against another element's *rendered* centre manufactures a phantom half-pixel offset.
    - **What it costs:** compared against other elements' rendered centres, a LINE's `y` produces a consistent half-pixel "misalignment" - consistent *because* it is systematic, which is exactly what makes it read as a design fact rather than a slip. Believed, an engineer shifts the element half a pixel to "correct" a design that was already right - **and a pixel gate regenerated against the shifted output then bakes the error into the reference image, making it permanently invisible.** A gate that validates a mistake is worse than no gate.
    - **WHAT TO WRITE INTO THE TREE IS `absoluteRenderBounds`, AND IT IS NOT WHAT THE ARITHMETIC ABOVE PREDICTS - MEASURE, DO NOT DERIVE.** The mechanism above is a claim about where the INK lands and it is what the extractor needs *after* it has a box. It does not tell you what to put in `x/y/w/h`, and deriving one from it is how a whole screen's rules move half a pixel. Measured 2026-09-12 on 1px horizontal LINEs with `strokeAlign: CENTER`: `absoluteBoundingBox` is `(x, 410, w, 0)` - zero height, the trap this bullet is about - and `absoluteRenderBounds` is `(x, 410, w, 1)`. The arithmetic form `y - strokeWeight/2` gives **409.5**: a half-pixel error that an extraction derived by reasoning bakes into the tracked oracle, and an extraction that probes does not.
      - **The operational rule: for a LINE, take `absoluteRenderBounds` verbatim; never compute the band from `strokeWeight` and `strokeAlign`.** A descending walk that records `absoluteBoundingBox` alone writes `h: 0` for every rule the design draws, and **a 0-tall row looks like a plausible number** - nothing downstream can tell it from truth.
      - **And REFUSE rather than guess when the probe is missing.** A visible LINE with no measured render bounds must stop the extraction, not fall back to the stored box. Both polarities are worth wiring: assert the probed values against a curated oracle node by node, and cross-check a state that has no oracle of its own against a sibling state's LINEs at the frame offset. A hidden LINE has `absoluteRenderBounds: null`, so scope the refusal to LINEs REACHABLE THROUGH VISIBLE ANCESTORS - the per-node `visible` flag is not that test, and using it refuses nodes no tree writes.

    - **The general rule this belongs to: a node's stored coordinates are NOT its rendered geometry.** The transformed-node trap above is the same family by a different mechanism (`.y` = the transform origin, so the two mirror-rotated ellipses above render their centres on opposite sides of their equal `.y` values: equal `.y` values render **not** level). So: derive geometry from **rendered bounds**: `absoluteBoundingBox` / `absoluteRenderBounds`, or a pixel probe of an actual render, never from raw `.x`/`.y`; and when two elements must share an axis, **prove it from rendered values on both**, not from their stored properties.
  - **A NON-UNIFORM STROKE IS EMITTED AS `strokeSides` + `strokeSideColor`, NEVER AS `stroke`/`strokeWidth` - AND THE `styleNotes` THAT ACCOMPANIES IT MUST NOT EXPLAIN WHY IN TERMS OF THE AUDIT.**
    - **What to emit:** when `strokeWeight` is `figma.mixed`, record the four per-side weights as `strokeSides: [top, right, bottom, left]` in CSS px and the colour as `strokeSideColor`. The schema refuses `strokeSides` alongside `stroke`/`strokeWidth` (they would assert a top border and a zero top border on the same node), refuses a drawn side with no `strokeSideColor`, and refuses an orphan `strokeSideColor`. The geometry audit asserts all four widths and the colour of every drawn side, so a per-side stroke is MEASURED - the zeros included, which is what stops a component bordering all four edges from passing a bottom-only truth.
    - **What the note must say:** the SIDES and the alignment, e.g. *"side-specific stroke #DEDEDE [top,right,bottom,left] = [0,0,1,0], strokeAlign INSIDE"*. That is a fact about the DESIGN and it does not expire.
    - **What it must NOT say:** anything about what the geometry audit would or would not do with a plain `stroke`, and above all no cross-reference to a section heading in another skill. A note reading *"NOT emitted as `stroke`: the geometry audit would false-FAIL; see <another skill's section>"* goes false clause by clause: the day the audit learns to read the field, the explanation is wrong, and the day that heading is renamed, the pointer dangles. **The trees are gitignored, so nothing can catch this: a note about a TOOL'S CURRENT BEHAVIOUR rots the moment the tool changes, in a file no diff will ever show.** Describe the design; let the tools describe themselves.
  - Instance-internal nodes (ids shaped `I<a>:<b>;<c>:<d>`) are NOT addressable by `get_metadata` (nor by `download_assets`). Either read `node.absoluteBoundingBox` via a read-only `use_figma` script (authoritative, and the same tool the transformed-node rule above needs), or find the **expanded twin frame** of the same name elsewhere on the page and take numbers from there, cross-checking one anchor against the instance's design context. This is routine, not exotic: a screen can be a `<symbol>` master whose numbered `<instance>` copies appear inside composite frames - always extract from the master.
  - Header carries frame ids + `extractedAt`. **Freshness guard:** a tree from a previous session is a hint, not truth - re-verify one anchor node against live Figma before reusing it.
  - **A state's `frameId` is the same id the frame registry holds under that state's key**, and the schema carries an OPTIONAL `states[].frameKey` for naming it. Write it on a NEW extraction; nothing is re-extracted to add it. **It is additive schema first, data second, and the order is not optional:** the tree validator treats an unknown property as a HARD ERROR, so a tree carrying `frameKey` against a schema that has not declared it fails validation for every tool that reads the tree. It is also a TRUTH field to the baseline witness - the witness's deny-list exempts only a few state-level fields, and this is not one of them - so adding it to an already-frozen tree reds the witness's `check` until the baseline is legitimately re-frozen. That is the correct behaviour (the key is identity, and identity must not drift in a gitignored file) and it is the reason this is a new-extraction field rather than a backfill.

### 2. Asset exports: strictly SVG

Every final graphic node (icons, illustrations, anything beyond a plain rect/outline) is exported as SVG - this skill's asset rule is vector-only.

**Take the export from `get_design_context`'s per-node asset URLs - NOT from `download_assets`.** `download_assets` returns **contaminated** exports for any **clipped or nested** node: the export is clipped to the **clipping ancestor** and the **whole ancestor chain is composited in**. Recorded 2026-07-15: an enclosing section's `#F5F5F5` background landed **inside an icon**, and a **241x140** Vector exported at **111x140**. `get_design_context`'s asset URLs are the clean per-node renders.

- **The symptom is subtle enough to survive review**: the asset *looks* like the node, just with a stray background, a bitten-off edge, or wrong dimensions. **Check every export's dimensions against the node's w/h**; a mismatch means contamination, not a rounding artifact.
- **Sanity-check before trusting an export:** open it. Ancestor fill where the node should be transparent = contaminated.
- `download_assets` also **rejects instance-internal `I...`-prefixed ids outright**: the design-context asset URLs are the only route for those. Same method, one less special case: prefer them by default.
- `download_assets` remains fine for whole-frame exports (artifact 3), where there is no clipping ancestor to leak **and the frame is opaque anyway**.
- **`download_assets` can NEVER produce a transparent export: it composites the full visual backdrop, page canvas included.** Measured 2026-07-16: exporting a node in place baked the overlay behind it into its transparent notches (`rgba(127,127,127)`), and exporting a **clone on an empty scratch page** (zero ancestors) still baked Figma's `#F5F5F5` canvas color into every alpha-0 pixel. It behaves as a region screenshot, not a node export; an asset that must keep its transparency then ships fully opaque, the canvas colour baked into every "transparent" pixel, and nothing reports it. **Any node whose transparency must survive goes through the screenshot renderer instead:** `get_screenshot` with `contentsOnly: true` preserves alpha but renders at 1x (no upscaling): for a higher-scale export, clone the node to the **scratchpad page (`figma.pages.scratchpad`)**, `rescale(N)` the clone (safe: rescale doesn't trip the missing-font blocker), screenshot it at natural size, then delete **your own nodes** from that page (never the page itself: it is the shared write target for every export/verification run).
  - **ASSERT THE RESULT'S REAL PIXEL DIMENSIONS: `IHDR width == N x` the node's `w`, and the same for `h`. A FAILED RESCALE IS A 1x PNG UNDER A 2x FILENAME.** The screenshot renderer never upscales (the bullet above, and artifact 3's `maxDimension` warning), so every way this route can go wrong - the rescale silently no-opping, the screenshot catching the clone before the rescale settles, the wrong node being screenshotted - lands on the SAME symptom: a valid, correct-looking, correctly-named PNG at half the intended resolution. Nothing downstream re-derives the scale: the file name asserts it and every consumer believes the name. This is the same rule artifact 3 states for the `download_assets` route, and it is owed here too precisely because this route exists to do what that one cannot. **Byte-verify every transparency-bearing export** (probe corner and notch alpha with an image library, sharp for one) before trusting it: a contaminated export looks perfect in review.
- **That clone-to-scratchpad recipe is WRONG for a CLIPPED node - it silently exports the ink the design never shows.** Cloning lifts the node OUT of its clipping ancestor, so the clip vanishes with no error and you get the node's full `absoluteBoundingBox` instead of its visible `absoluteRenderBounds`.
  - **Detect it BEFORE exporting - one comparison, every time: `absoluteBoundingBox` vs `absoluteRenderBounds`.** Equal: the plain recipe is safe. Different: the node is clipped and/or transformed, and the clip must be rebuilt. This is the same family as "a node's stored coordinates are NOT its rendered geometry" above, one level up: there the node's *position* lied, here its *extent* does.
    - **THE COMPARISON HAS A THIRD OUTCOME AND IT IS NOT "DIFFERENT": `absoluteRenderBounds` can be `null`, WHICH MEANS THE NODE RENDERS NOWHERE.** A node with `visible: true` on itself and on every ancestor still draws nothing when a clipping ancestor excludes it entirely. **Do not export it, and do not rebuild a clip from a `null`** - there is no rect to size the frame to, so the rebuild silently falls back to the unclipped box and exports ink the design never shows. **`download_assets` does not refuse either: it returns a successful-looking export that is a 149-byte 1x1 PNG**, which is a success that is not a success, in the same family as `upload_assets`'s missing receipt and the font gate above. **Assert the export is larger than one pixel** and treat `null` render bounds as a FINDING to report - either the node is genuinely dead in this frame, or the frame you resolved is not the one you meant.
  - **Rebuild the clip on the scratchpad page (`figma.pages.scratchpad` - the same one sanctioned target, not a page you create):** create a FRAME sized to `absoluteRenderBounds` with `fills = []` and `clipsContent = true`; append the clone; position it by the measured delta between the clone's `absoluteBoundingBox` and the frame's (**a flipped/rotated node ignores the `.x`/`.y` you write, so set, re-read `absoluteBoundingBox`, correct, and loop**), then `rescale(N)` the **FRAME**, which scales children *and* effects (a NOISE `noiseSize` 0.8 correctly became 2.4 at 3x, so grain fidelity survives). Screenshot the frame, then delete the frame you built, not the scratchpad page.
  - **`get_screenshot(contentsOnly: true)` will NOT upscale a transparent render**: asking for `maxDimension: 3W` on a `W`x`H` node returns `W`x`H`, which is why the clone/rescale path exists at all. Note it applies the ancestor **rect** clip but NOT the ancestor **corner radius**, so a rounded card corner comes back square; usually right where the app re-clips the card itself (in React Native, with its own `borderRadius` + `overflow:hidden`), but check the code rather than assuming.
  - **Verify by bytes, at the EDGES, not by eye.** Assert the dimensions equal `absoluteRenderBounds`; walk the rows and print the count of fully-opaque columns per row (a wrong export shows a near-full-width opaque band where the design has none, while a right one tapers to nothing); and prove the **grain is alive, not flat**, with the luminance stddev over visible pixels (a flat fill reads near zero). Then composite over the app's own background at 1x and diff against `get_screenshot(contentsOnly: true)` of the node in place.
  - **Orientation is settled by the COMPOSITED PARENT FRAME, not the node render**: sample a strip no overlay covers and locate a known ink gap. That is independent of every node-level tool.
  - **What it costs:** a texture that is clipped by its card frame (`clipsContent`) *and* carries a vertical flip (`relativeTransform` with a negative second row, so `.y` is its BOTTOM edge) exports, unclipped, MIRRORED: the strip that belongs ABOVE the card's top edge lands at the BOTTOM of the file, where the app paints it across the content below as a recurring bar. **Cropping cannot repair it: the surplus rows are at the opposite end of the file from where a crop takes them**, so every crop-based "fix" leaves the defect in place. (`CONTEXT.md` ("Retired files") carries this install's worked case, with its node coordinates as re-measured.)

Raster fills/nodes found in the frame:
- **User-generated content** (photos, camera feed, uploaded images): flag it to the user; the export is replaced with a **plain flat-blue (`#0000FF`) box PNG** at the node's size (this feeds `/verify-screen-vs-figma`'s flat-blue gates).
- **Design element in raster**: flag it to the user as a design-system violation (all design should be vector in Figma); export as PNG until the design file is fixed.
Record each node's `assetRef` + `raster` classification in the tree.

### 3. 2x reference PNG screenshots

Per canonical state frame: `figma-reference[-<state>].png` at **2x** via **`download_assets` with `defaultScale: 2`**. Verify the width is twice `figma.screen_width_px`.

**`get_screenshot` CANNOT produce a 2x export, and it fails silently.** Its `maxDimension` only ever *caps* the longer edge - it never upscales - so asking a `W`x`H` frame for `maxDimension: 2H` returns **`W`x`H`**, i.e. 1x, with a wholly successful-looking response carrying `width`/`height` you have to actually read. Measured 2026-08-19: every frame exported this way came back at half the intended resolution while named as a 2x reference. (The same non-upscaling behaviour was already recorded for `contentsOnly: true` in artifact 2 above - it is a property of the screenshot renderer, not of that one flag.) **`download_assets`'s `defaultScale` overrides the node's own export settings and does scale up**, so it is the only route to 2x. **Assert the PNG's real pixel dimensions after downloading** rather than trusting the request you made. A standard frame is `figma.screen_width_px` wide and exports at twice its width and height; some are intentionally taller (scrollable content): note that in the tree's state `notes` (`/verify-screen-vs-figma` diffs those against full-page screenshots).

**Flat-blue variants** (for `/verify-screen-vs-figma`'s flat-blue gate): duplicate the frame to the **scratchpad page (`figma.pages.scratchpad`)**, set every image fill to `#0000FF`, export at 2x, then **delete your own scratch frame. Never edit a design frame, and never write to the incoming page (`figma.pages.incoming`).** Clean up your own nodes only - leave the page itself in place; it is shared with every other verification run.

### 4. Wireframe render

The wireframe renderer's output for each state: the tree drawn as labeled boxes (`CONTEXT.md` ("The artifact toolchain in this repo") gives the invocation). **Read it next to the reference PNG before handing the tree to consumers:** a box floating over empty background = wrong truth value (transcription error). Regenerate whenever the tree changes.

### 5. `components-map.md`: generic-components map

Every generic component the screen uses (buttons, controls, sheets, nav, chart elements...), matched against the existing code component (read-only scan of the components directory and the theme constants). For each: **exact match** / **new component** / **existing component needs changes** - and where it needs changes (a new parameter, a new state, a changed metric), **describe the change thoroughly**: what changes, why Figma requires it, and the expected impact on every other screen using that component. This is the input to `/figma-implement-screen`'s shared-component consistency gate: divergences get decided by the user there, never papered over per-screen.

## Definition of done

All five artifacts present under `<artifacts.dir>/<screen>/` **before the freeze runs** (the baseline witnesses the images too, so freezing early witnesses a shorter set - `write` refuses, and the remedy is to finish the extraction); tree validation passes; **the truth baseline is frozen and STAGED** (the witness's `write` on the tree, then commit `<artifacts.dir>/<screen><artifacts.baseline_suffix>`; its `check` on the tree then reports a match, not INCONCLUSIVE); wireframe visually cross-checked against the reference PNG; every raster flag and schema extension reported to the user. Where the install has no truth-baseline witness (or no validator or renderer), the line that tool would have checked follows "The install's own tools, and an install without one" above, and the extraction is done with that gap named in its report.

The baseline is the only part of the artifact set that is **tracked** - everything else under `<artifacts.dir>/<screen>/` is gitignored, so a merge carries the code and drops the evidence. An extraction that skips the freeze therefore leaves nothing behind that anything can check, and the next engagement re-derives the truth from scratch with no way to tell whether it drifted.

## The artifact cache

**The bytes under `<artifacts.dir>/<screen>/` survive a worktree reap, and the thing that makes them survive is a CACHE rather than the repository.** The toolchain's cache tool keeps a copy under `<artifacts.cache_root>` - a machine-local directory outside every checkout, shared by every worktree on the machine.

- **It is a cache, and the ranking is explicit: Figma is the source of truth, the tracked baseline is the WITNESS, the cache is bytes.** Deleting the whole cache root costs a re-extraction and nothing else. Nothing may ever live only there.
- **Keyed by set AND by identity** - `<cache_root>/<set>/<sha256 of that set's tracked witness>` - so a branch that re-froze a screen and the landing branch each find THEIR OWN copy. There is no mutable per-set directory for a last writer to win.
- **A freeze populates it** (above), atomically, as its last step. **Any gate that reads a set restores it** when this worktree does not have it, by COPY (never a symlink - one worktree's run must not mutate another's oracle), and the restored copy is put through the same witness every gate goes through before anything may use it.
- **A set that is neither here nor in the cache is a refusal, and the refusal fails - as NO VERDICT, not as a finding about the screen**: exit 3, naming the set, the identity expected, the cache path searched and the one command that puts it back. Do not route around it.
- **Only what the tracked witness RECORDS travels.** An unwitnessed file in a set directory - a per-screen capture script, an unfrozen flat-blue variant, a photo fixture - has no tracked identity, so a cached copy of it could not be told from a stale one at the far end. The cure is to witness it (`write` / `images-write`), not to widen the cache.
- Back-fill an existing set into the cache by hand with the cache tool's `populate` on `<artifacts.dir>/<screen>`; its `status` prints the identity, the root and whether the entry is there. An environment variable overrides the configured root for one process, which is also how a test points the mechanism at an empty directory and proves the refusal still fires; `CONTEXT.md` ("The artifact toolchain in this repo") names the variable and both invocations.

## Screen numbering

**Screen numbering:** designers name each screen node with its number, optionally followed by a qualifier, and the numbers in the canonical section on the current page line up with the code's screen numbers under `repo.screens_dir`. A frame copy embedded in another frame can carry some other number as an internal name: **go by the screen node's own name, not its children's.** How a screen's states are numbered is `/ui-design` section 3. "Do screen `<N>`" means the screen node numbered `<N>` in the canonical section - found by the disambiguation rule above.

The canonical section (`figma.sections.canonical_name`) is **not the file's only section**, and not even the only one carrying that name: see the canonical-section trap above. Re-derive it live; ids re-alias on renames.

How route files are named after the screen number, and the route registry code imports instead of a hardcoded route string, are `/figma-implement-screen`'s (`naming.screen_slug_template`, `paths.routes_module`). `CONTEXT.md` ("This repo's screen numbering and route structure") records this install's route structure, including the URL shims that do not follow the numbering.

## Numbering governance

The numbering rules - one registry issues every number, a number is used once,
the order code > registry > current page > incoming page, realignment by the
design-file owner - are `/ui-design` section 3. `numbering.registry` names the
system that holds the register, the design map's Screen-number registry row says
where in it, and `CONTEXT.md` ("Numbering: the registry, and the numbers already
burned") says who is told. This section holds what the design file adds to them: the DORMANT term and how the
register tells a burned number from a dormant one, the literal retired-row
text, the code-number-wins worked example, the back-fill report, the rule that
only a screen gets a number, the NOTE-card reference rule and the non-screen
carve-out.

A reserved, unbuilt screen (`/ui-design` section 3) is called **DORMANT** here:
not retired, not dead, and not free. The register is how you tell a burned
number from a dormant one: a burn carries the registry's `CLAIMED AND DEPRECATED
(<old purpose>)` row, while a reservation still has a live owner on the code
side. `CONTEXT.md` ("Numbering: the registry, and the numbers already burned")
lists this install's burned numbers and its reservations.

A frame carrying a number the registry never issued is a process violation:
back-fill the registry (`/ui-design` section 3), then report it to the
design-file owner like any other numbering discrepancy.

**A retired number's row (`/ui-design` section 3) reads `CLAIMED AND DEPRECATED
(<old screen purpose>)`** - those literal words, with the purpose the number used
to serve in brackets. Blanking the row is deleting it: a deleted row and a
never-issued number look identical to the next reader, and one of those two
means "free".

  **Worked example.** Take a number that was the Settings screen and was vacated
  when that screen was renumbered to match its route file - the code-first
  consequence of the priority order (`/ui-design` section 3). The registry's row
  for the vacated number then reads:

  > **`<N>` - CLAIMED AND DEPRECATED (settings)**

  while the new number carries the live Settings screen. `<N>` is now permanently
  spent; no future screen takes it. Note which way the correction ran: the code's
  number was propagated INTO the registry and Figma, never the reverse (the
  order, `/ui-design` section 3). **The number it displaces is
  claimed-and-deprecated in the registry in the same pass**, not left behind as
  an apparently free number.

**Why the brackets carry the old PURPOSE and not just the word DEPRECATED.** The
failure the numbering rules exist to prevent is SILENT REUSE, two screens under
one number (`/ui-design` section 3), found only when somebody is much later
holding two designs that both claim to be the same screen. A bare "that number is
dead" cannot resolve that for the next reader - it does not tell them whether the
screen they are about to draw collides with something colleagues still call by
that number in chat, in a Figma comment, or in a six-week-old work order.
`CLAIMED AND DEPRECATED (settings)` does tell them: it says what the number WAS,
so a reader who meets that number in the wild can tell instantly which one they
are meeting.

### Only SCREENS get numbers - and un-numbering a non-screen does NOT burn the number

`/ui-design` section 3 issues screen numbers; this skill adds that only a
screen gets one: NOTE cards, annotation frames, component masters, asset
holders, scratch frames, legends and spacers never receive one. This section applies that to the board
and carves the single exception out of the one-time-use rule. The concrete case, because it is the
one that actually happens: **a NOTE card documenting a flow is named `NOTE -
<what it documents>` and nothing more, even when it sits in the canonical section
right beside the numbered frames of the flow it describes.** Sitting in the
canonical section is not what makes a frame a screen; being a screen is.

An older convention on a board may put the number after the word instead,
note-first. **Leave those alone** - the screens-only rule governs what you name,
not a sweep of what is already there.

#### A note may CITE a screen's number - a reference is not an issuance

There is a sharper reason than seniority for leaving such a card alone. A card
named `NOTE - <N>` that sits beside the screen frame owning `<N>` and describes
it points **at** the frame that owns the number; it does not claim it. That is a
REFERENCE, not an issuance: it issues nothing, burns nothing, and does not
violate the screens-only rule.

**The two cases look identical at a glance - a note card with a digit in its
name - so this cannot be applied by pattern-matching on "the name contains a
number".** That is exactly how someone would automate a numbering sweep, and
exactly how a legitimate reference would get wrongly stripped. Contrast it with a
card named `<N> - NOTE - <what it documents>`: there the number is the card's OWN
identity, prefixed exactly like the screen states it sits among.

**The test, in one question: does the name assign the number to THIS frame as its
identity, or does it point at ANOTHER frame that owns it?** Identity means the
frame is claiming to BE that screen; a reference means it is describing one. A
note is never the screen it documents.

Two consequences. A legitimate reference is **left alone even during a numbering
sweep** - it is not a stray number to strip. And if a referenced screen is ever
renumbered, the note's citation is **stale text to correct**, not a number to
burn - nothing was ever issued to the note.

**Removing a number from a NON-SCREEN does NOT burn it.** This is a genuine
carve-out from the one-time-use rule (`/ui-design` section 3), and the two only
look contradictory until you see what "burn" is actually counting. Remove the
number from the registry and Figma, and do not burn it.

**The reconciliation, and it is the whole of it: a number is burned when it has
been ISSUED TO A SCREEN and then vacated.** Deletion, rename and deprecation all
burn precisely because each one takes back an identifier that was validly a
screen's - it was issued, it was used, and people talked about it under that
number, so it carries collision risk forever. **A number that was never validly a
screen's was never issued at all.** Taking it back is correcting a mistake, not
spending an identifier. Nothing was ever handed out, so nothing is being
withdrawn, and there is no collision risk to carry: no design, work order or chat
thread ever attached to the non-screen under that number, because the non-screen
was never a legitimate holder of it.

`CONTEXT.md` ("Numbering: the registry, and the numbers already burned") carries
this install's worked case of exactly that - a NOTE card
that briefly carried a screen-number prefix, was renamed back, and returned
nothing to the pool - set against a rename that DID burn a number because the
number had genuinely been a screen's.

**How to tell the two apart in one question:** *was this number ever validly
carried by a screen?* If yes, vacating it burns it, by deletion, rename or
deprecation. If no - a typo, a stray prefix, a number put on something that is not a
screen - taking it off is a correction, the number stays available, and the
registry needs no `CLAIMED AND DEPRECATED` row for it. Note what this exception
does NOT open: it says nothing about a number a screen once held. A screen's
number is burned on the way out no matter how briefly it was worn.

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
radius, the install's dated measurements and retired-file history, the
artifact toolchain, and the literals other files match exactly.

**Writes:** `config.json` and `CONTEXT.md`: the coordinates and toolchain
paths, and the local human layer named above.

**Steps:** none beyond writing the files above.
