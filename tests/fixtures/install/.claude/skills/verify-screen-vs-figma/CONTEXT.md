# verify-screen-vs-figma - fixture install

**The example install, in one sentence:** Example App is a React Native app
with a web build, its code under `app/` and its screen tooling under `tests/`,
whose screens are built from one Figma file by `/ui-design` section 5 (its
screen-building procedure) and shown under `docs/ui-evidence.md` (its UI
evidence gate), with the artifact toolchain in all five roles under
`tests/screen-tools/`, the truth-baseline witness among them and its tracked
baselines at `tests/screen-artifacts/<screen>.witness.json`, and the pixel kit
under `tests/e2e/pixel/`, and with no correspondence kit, no cross-resolution
gate or core, no device pixel arm, no registry probe and no page-move harness.

FIXTURE install context for the fleet's own tests
(`FLEET_CONTEXT_ROOT=tests/fixtures/install`). Every value is synthetic: the
project, the design file, its pages, the people and the paths do not exist. A
real install's `CONTEXT.md` answers the same questions with its own values,
under the same headings, because `SKILL.md` cites them by heading. A section
`SKILL.md` names that this fixture leaves out (most of the measured-instance
sections) means "none yet" for this example install.

## The project

Example App, a React Native app with a web build, its code under `app/`. Its
consumer screens are verified against the design; the internal support console
under `app/console/` is functional only, so nothing in this skill applies to
it. `repo.landing_branch` is `main`.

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
  `<screen>-correspondence.js` there is committed like any other file, and so
  is the frame registry beside them.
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
| the mask module, with the corner mask it owns | `tests/e2e/pixel/mask.js` |
| the per-screen runner | `node tests/e2e/pixel/run.js <mode> <screen>`, over the per-screen config `tests/e2e/pixel/screens/<screen>.js` |
| the flat-blue gate's test switch | `FIXTURE_FLAT_FEED=1` (figma-implement-screen's `stack.flat_feed_env`), set when the web bundle is built |
| the truth-baseline witness, the geometry audit and the cache tool | figma-screen-reference's artifact toolchain: its install `CONTEXT.md`, "The artifact toolchain in this repo", names each and how it is invoked |
| the device pixel arm | none yet: the native build exists (device-emulators), and no device capture is measured against the design |
| the cross-resolution ink gates and the cross-resolution core | none yet; figma-implement-screen's `paths.du_oracle` reads `none yet` too |
| the scale function | `sz()`, figma-implement-screen's `naming.scale_fn`, defined in `app/ui/scale.ts`: `W0` is 360 (`design.frame_width`) and `cap` is 1.75, so the factor stops growing at 630; the content column caps the body at 540 (`design.content_column_cap_pt`), below that |
| the install's UI evidence gate | `docs/ui-evidence.md`: the screenshot rule and the viewport set, which includes `wide` (720 x 780) and `tall` (360 x 1560) |

A part of the pixel kit this table does not name is one the install does not
have yet.

## What a gate needs in order to remain auditable

The pixel kit reads the ignored reference tree and reference images through the
truth-baseline witness, against the tracked baseline
`tests/screen-artifacts/<screen>.witness.json`: it has the witness, which is the
mitigation, and not rule 1's committed oracle.

## Width guidance

Not yet measured: the install has no cross-resolution gate, and no screen has
been swept across widths.

## The worked instance

None yet. The first screen verified end to end gets its oracle, map and
rationale under `docs/figma-oracles/<screen>/`, and is named here.
