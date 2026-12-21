# figma-implement-screen - fixture install

FIXTURE. A synthetic install context for the fleet's tests; every value is
invented. A real install's `CONTEXT.md` answers the same questions with its own
values. The design file and its pages are `figma-screen-reference`'s keys; this
file keeps no copy.

## The project

A React Native app with a phone UI built from the fixture design file. **The
exempt surface** is the internal settings console under `app/console/`: it is
functional, not pixel-perfect.

## The design frame and its adaptivity checkpoints

`design.frame_width` x `design.frame_height` is 360x780. The 2x-width and
2x-height checkpoints are the `wide` and `tall` viewports of the UI evidence
gate below. **What must not be wrapped** in the content column is the section
"Full-bleed surfaces" of `docs/screen-traps.md`.

## The scale-unit API on this install

`naming.scale_fn` is `sz()`. `sheet((sz) => ...)` replaces the static
stylesheet constructor and `useSz()` scales inline props. **One deliberate
exception:** the status-bar overlay stays inset-anchored. **OS font scaling is
off** app-wide: `app/ui/Text.tsx` passes `allowFontScaling={false}`, and every
screen imports `Text` from it.

## Tools and procedures behind the roles

| Role in `SKILL.md` | On this install |
|---|---|
| Cross-resolution gate | `node checks/crossres.js sweep`, with `FIXTURE_FLAT_FEED=1` |
| Truth-baseline witness | `node checks/truth.js check <tree>`; write mode `write`; image-set mode `sets-check <dir>`; image-change override `--accept-images`; truth-change override `--accept-truth` |
| Registry probe | `checks/registry-ids.test.sh` |
| Tooling index | `docs/tools.md` |
| UI evidence gate | `docs/screenshots.md` (viewports `wide`, `tall`) |
| Screen-building procedure | `docs/build-a-screen.md`, section "The design is wrong" |
| Divergence marker | `FIXTURE DIVERGENCE FROM DESIGN` |
| Root radius in the gates | `checks/crossres.js` asserts no root radius and masks the four corners |

## The worked instance of "same node name is not the same asset"

The `search` glyph is ink-on-white on screen 7 and white-on-ink on screen 9:
one node name, two assets. Asset provenance comment:

```
// Verbatim filled Figma export - registry node `app/assets/screens/7_settings/search.svg`
```

## The trap doc, enumerated

`docs/screen-traps.md` holds the entries; the doc is authoritative over this
list. Keyboard handling: one section. Rendering traps: natural-size images.
Gesture traps: claim on start. Verification traps: the mutation check that
rewrites its own oracle.

## Who decides

**Alan Example** rules on a new control's behaviour and on any other case the
adaptivity rules leave open. Shared-component discrepancies go to **Ada
Example**, who rules intentional divergence versus stale frame.
