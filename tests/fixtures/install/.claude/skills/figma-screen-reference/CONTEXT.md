# CONTEXT - figma-screen-reference, fixture install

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
design files, their ids, the people and the tools do not exist. A real
install's `CONTEXT.md` answers the same questions under the same headings,
which `SKILL.md` cites by name.

`config.json` beside this file holds what an agent RESOLVES against; this file
holds what a person JUDGES with. Neither holds a credential:
`mcp.credentials_path` is a path template into the running session's own
config directory.

## The people, and which role in `SKILL.md` each one is

The design map (`ui-design`'s install `CONTEXT.md`) says who holds each role;
this is whom an agent asks.

| Role in `SKILL.md` | Person | Reach |
|---|---|---|
| the design-file owner | Grace Example | grace@example.com |
| the code-change authorizer | Alan Example | alan@example.com |
| the design approver | Ada Example | ada@example.com |
| the designer, who places new designs on the incoming page | Ada Example | ada@example.com |
| who rules on a likely design bug the design-consistency gate surfaces | Ada Example | ada@example.com |

## The file and its pages

One file, `figma.file_key`, named Fixture Design File.

| Config key | Name (volatile; never resolved by name) | Job |
|---|---|---|
| `figma.pages.drafts` | [1 - Drafts](https://design.example.com/file/ExAmPlEfIlEkEy0000000?node-id=300-1) | an agent's own design drafts |
| `figma.pages.incoming` | [2 - Approved](https://design.example.com/file/ExAmPlEfIlEkEy0000000?node-id=200-1) | where approved designs land; never built from |
| `figma.pages.current` | [3 - Implemented](https://design.example.com/file/ExAmPlEfIlEkEy0000000?node-id=100-1) | mirrors the landing branch; the only page built from |
| `figma.pages.scratchpad` | [Tooling scratch](https://design.example.com/file/ExAmPlEfIlEkEy0000000?node-id=400-1) | the one tooling write target |

- **Backup page template:** `BACKUP - Implemented - <YYYY-MM-DD>` (UTC day).
- **Release snapshot template:** `4 - Release [<x.y>] <YYYY-MM-DD>`.
- **The backups document:** Fixture Design Backups, key
  `ExAmPlEbAcKuPs00000000`.
- **The page-move harness:** none in this install. A person moves a backup
  page in the editor, with the checks `SKILL.md` lists; no browser profile
  exists, so no one re-signs one.
- **Phone screen frame radius:** `cornerRadius 44`.
- **Sections that read as canonical and are not:** `Screens (old)` on a
  scratch page.
- **Duplicate-name baseline:** a screen number with a copy on the scratch page
  returns 2 hits, one canonical (synthetic).
- **Page enumeration readings:** none recorded.

## Measured drift on the current page

None recorded. Re-derive live.

## The two Figma teams

The connector's account holds one team, on a Full seat; every write works.

## Retired files

`figma.retired_file_keys` is empty: the fixture install has never migrated.

## The live instance of the screen-number disambiguation trap

Screen 02 (Example home) carries two frames, `02 - full view` and
`02 - short`; neither is named plain `02`. Build from `02 - full view`.

## Export-exclusion: the marker inventory

None recorded.

## Font state

`figma.design_font` is uploaded to Ada Example's account, the connector's
sign-in (figma-workspace's `CONTEXT.md`); text writes work.

## Shared component masters on this file

All masters are local (`figma.design_system_file_key` is null).

## This repo's screen numbering and route structure

Route files under `repo.screens_dir` are prefixed with their screen number and
named by figma-implement-screen's `naming.screen_slug_template`, as in
`app/screens/02_home.tsx`. No route is a URL shim.

## Numbering: the registry, and the numbers already burned

`numbering.registry` is the repository document `docs/screen-numbers.md`,
the one the design map's Screen-number registry row names
(`doc docs/screen-numbers.md`). Burned: 03. Reservations: none. Live
route-deletion example: none. A numbering discrepancy is reported to Grace
Example, the design-file owner.

## The artifact toolchain in this repo

| Config key | Value here |
|---|---|
| `artifacts.dir` | `tests/screen-artifacts`: the ignore rule `tests/screen-artifacts/*/` covers each set directory, and each tracked baseline `<screen>.witness.json` sits beside its set, outside that rule |
| `artifacts.tools_dir` | `tests/screen-tools`, a package root: its dependencies install with `npm ci --prefix tests/screen-tools`, and `artifacts.tamper_test` runs from there |
| `artifacts.cache_root` | `/tmp/fleet-fixture-figma-trees`; `FIXTURE_ARTIFACT_CACHE` overrides it for one process |
| `paths.frame_registry` (owned by `verify-screen-vs-figma`) | `tests/screen-configs/frame-registry.json`, as `verify-screen-vs-figma`'s `config.json` names it; a freeze writes its `<screen>/<state>` rows there, and an asset export its provenance row |

All five roles exist, each run from the repository root:

| Role in `SKILL.md` | Invocation |
|---|---|
| the tree validator | `node tests/screen-tools/validate.js <tree>` |
| the truth-baseline witness | `node tests/screen-tools/witness.js`: `check <screen>`; `write <screen>`, with `--accept-truth` for a moved truth value and `--accept-images` for a re-exported reference image; `images-write <set-dir> --include <glob> [--exclude <glob>]` and `images-check <set-dir>`, whose manifest is `<set-dir>.manifest.json` beside the set; `selftest`. Its header carries the deny-list rationale |
| the geometry audit | `node tests/screen-tools/audit.js <screen> --url=<base-url>`; it produces the pixel kit's rects |
| the wireframe renderer | `node tests/screen-tools/wireframe.js <screen> --state=<state>`, writing `wireframe-<state>.png` into the set |
| the cache tool | `node tests/screen-tools/cache.js` with `populate`, `status` or `restore`, each on `<artifacts.dir>/<screen>` |

The pixel kit that consumes them, its corner mask included, is
`verify-screen-vs-figma`'s: its install `CONTEXT.md`, "The kit: this install's
tools by role", names where each part lives. No registry probe
(definition-of-done's `figma.registry_probe` is null): nothing reads a key
citation or a `FIGMA-HISTORICAL` line back. Worked-example trees and the full
master-rebind recipe: none recorded yet.

## Literals that other files in this repo grep for

| Literal | Matched by |
|---|---|
| `MARKED FOR DELETION [DO_NOT_EXPORT]` | the stripe layer name phase 2's deletion check matches |
| `DO_NOT_EXPORT` | the export tooling's substring check |
| `FIGMA-HISTORICAL` | nothing: the install has no registry probe |

## Harness note

The fallback in `SKILL.md` uses `mcp.endpoint` and `mcp.credentials_path`.
The connector is registered under figma-workspace's `mcp.connector_name`,
`example.ai Figma`, which the fallback's credentials check finds.
