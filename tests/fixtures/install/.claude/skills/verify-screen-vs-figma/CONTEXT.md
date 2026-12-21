# verify-screen-vs-figma - fixture install

FIXTURE install context for the fleet's own tests
(`FLEET_CONTEXT_ROOT=tests/fixtures/install`). Every value is synthetic: the
project, the design file, its pages, the people and the paths do not exist. A
real install's `CONTEXT.md` answers the same questions with its own values,
under the same headings, because `SKILL.md` cites them by heading. A section
`SKILL.md` names that this fixture leaves out (most of the measured-instance
sections) means "none yet" for this example install.

## The project

Example App. Its consumer screens are verified against the design; its admin
screens are functional only, so nothing in this skill applies to them.
`repo.landing_branch` is `main`.

## Who approves what

- **Alan Example** authorizes code changes, and approves a deliberate
  divergence from the design.
- **Grace Example** owns the design file and confirms what may be deleted from
  a design page after a freeze.
- **Ada Example** approves designs and moves them freely on the incoming page.

## Figma coordinates

The values are in `config.json`; the page names a person finds in the Figma UI
are in the design map (`fleet where ui-design CONTEXT.md`). No scratchpad target
has been retired.

## Repository paths

- `tests/screen-configs/` is tracked: no ignore rule covers it, so a new
  `<screen>-correspondence.js` there is committed like any other file.
- The repository's ignore rules exclude `docs/figma-oracles/*/renders/` and
  re-admit nothing else, so every oracle, `correspondence.json` and `README.md`
  under `docs/figma-oracles/` is tracked.
- The kits' dependencies install with `npm ci --prefix tests/e2e`.

## The kit: this install's tools by role

| Role in `SKILL.md` | This install |
|---|---|
| the correspondence kit | none: this install applies the method by hand |
| the pixel kit | `tests/e2e/pixel/`, run from `tests/e2e/` |
| the screenshot shooter | `tests/e2e/pixel/shoot.js` |
| the pixel differ | `tests/e2e/pixel/diff.js` |
| the capture module | `tests/e2e/pixel/capture.js` |
| the device pixel arm | none: no native build |
| the cross-resolution core | none |
| the scale function | the one figma-implement-screen's `naming.scale_fn` names, defined in `src/theme/scale.ts` |
| the install's UI evidence gate | the screenshot rule in `docs/ui-evidence.md` |
| the screen-building procedure | `/ui-design` section 5 |

## Width guidance

Not yet measured: no screen has been swept across widths.

## The worked instance

None yet. The first screen verified end to end gets its oracle, map and
rationale under `docs/figma-oracles/<screen>/`, and is named here.
