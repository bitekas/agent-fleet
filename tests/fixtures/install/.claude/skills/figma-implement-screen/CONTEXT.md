# figma-implement-screen - fixture install

**The example install, in one sentence:** Example App is a React Native app
with a web build, its code under `app/` and its screen tooling under `tests/`,
whose screens are built from one Figma file by `/ui-design` section 5 (its
screen-building procedure) and shown under `docs/ui-evidence.md` (its UI
evidence gate), with the artifact toolchain in all five roles under
`tests/screen-tools/`, the truth-baseline witness among them and its tracked
baselines at `tests/screen-artifacts/<screen>.witness.json`, and the pixel kit
under `tests/e2e/pixel/`, and with no correspondence kit, no cross-resolution
gate or core, no device pixel arm, no registry probe and no page-move harness.

FIXTURE. A synthetic install context for the fleet's tests; every value is
invented. A real install's `CONTEXT.md` answers the same questions with its own
values. The design file and its pages are `figma-screen-reference`'s keys; this
file keeps no copy.

## The project

Example App, a React Native app with a web build, its code under `app/`, built
from the fixture design file. **The exempt surface** is the internal support
console under `app/console/`: it is functional, not pixel-perfect.

## The design frame and its adaptivity checkpoints

`design.frame_width` x `design.frame_height` is 360 x 780; 360 is also
figma-screen-reference's `figma.screen_width_px`. The 2x-width and 2x-height
checkpoints are the `wide` (720 x 780) and `tall` (360 x 1560) viewports of the
UI evidence gate below. **What must not be wrapped** in the content column is
the section "Full-bleed surfaces" of `docs/screen-traps.md`.

## The scale-unit API on this install

`naming.scale_fn` is `sz()`, defined in `app/ui/scale.ts` with its two
companions: `sheet((sz) => ...)` replaces the static stylesheet constructor and
`useSz()` scales inline props. **One deliberate exception:** the status-bar
overlay stays inset-anchored. **OS font scaling is off** app-wide:
`app/ui/Text.tsx` passes `allowFontScaling={false}`, and every screen imports
`Text` from it.

## Tools and procedures behind the roles

| Role in `SKILL.md` | On this install |
|---|---|
| Cross-resolution gate | none yet (`paths.du_oracle` reads `none yet`): nothing checks the scaling away from the design width, so the `wide` and `tall` captures are its only evidence |
| Truth-baseline witness | `node tests/screen-tools/witness.js`, figma-screen-reference's artifact toolchain (its `CONTEXT.md`, "The artifact toolchain in this repo", gives every mode): `check <screen>`; write mode `write <screen>`; image-set modes `images-write` and `images-check <set-dir>`; truth-change override `--accept-truth`; image-change override `--accept-images`. It keeps the baselines `paths.truth_baseline_template` names |
| Registry probe | none (definition-of-done's `figma.registry_probe` is null): a node id pasted into a comment is caught in review only |
| Tooling index | the tooling-index skill's install `CONTEXT.md` (`fleet where tooling-index CONTEXT.md`) |
| UI evidence gate | `docs/ui-evidence.md`: the screenshot rule and the viewport set, which includes `wide` and `tall` |
| Screen-building procedure | `/ui-design` section 5; this install keeps no procedure of its own, so the sanctioned divergence's steps are the ones listed there |
| Divergence marker | `FIXTURE DIVERGENCE FROM DESIGN` |
| Root radius in the gates | the geometry audit (`tests/screen-tools/audit.js`) asserts no root radius, and the pixel kit's mask module (`tests/e2e/pixel/mask.js`) excludes the four corner regions in the pixel differ and the flat-blue gate |

## The worked instance of "same node name is not the same asset"

The `close` glyph is ink-on-white on screen 01 and white-on-ink on screen 02:
one node name, two assets. Asset provenance comment, citing the asset's row in
the frame registry (`verify-screen-vs-figma`'s `paths.frame_registry`) by its
key:

```
// Verbatim filled Figma export - registry node app/assets/screens/02_home/close.svg
```

No cost of an invented icon and no count of pasted node ids has been measured
on this install.

## The trap doc, enumerated

`docs/screen-traps.md` holds the entries; the doc is authoritative over this
list. Keyboard handling: one section. Rendering traps: natural-size images.
Gesture traps: claim on start. Verification traps: the mutation check that
rewrites its own oracle.

## Who decides

**Alan Example** rules on a new control's behaviour and on any other case the
adaptivity rules leave open. Shared-component discrepancies go to **Ada
Example**, who rules intentional divergence versus stale frame.
