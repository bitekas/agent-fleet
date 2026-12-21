# CONTEXT - figma-screen-reference, fixture install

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

Screen 7 (Settings) carries two frames, `7 - full view` and `7 - short`;
neither is named plain `7`. Build from `7 - full view`.

## Export-exclusion: the marker inventory

None recorded.

## Font state

`figma.design_font` is uploaded to the connector's account; text writes work.

## Shared component masters on this file

All masters are local (`figma.design_system_file_key` is null).

## This repo's screen numbering and route structure

Route files under `repo.screens_dir` are prefixed with their screen number.

## Numbering: the registry, and the numbers already burned

`numbering.registry` is the Fixture Registry. Burned: none. Live
route-deletion example: none.

## The artifact toolchain in this repo

| Config key | Value here |
|---|---|
| `artifacts.dir` | `tests/screen-artifacts` |
| `artifacts.tools_dir` | `tests/screen-tools`: none of the tools exists in the fixture |
| `paths.frame_registry` (owned by `verify-screen-vs-figma`) | `tests/screen-configs/frame-registry.json`, as `verify-screen-vs-figma`'s `config.json` names it; a freeze writes its rows there |

No registry probe and no artifact cache tool.

## Literals that other files in this repo grep for

| Literal | Matched by |
|---|---|
| `MARKED FOR DELETION [DO_NOT_EXPORT]` | the stripe layer name phase 2's deletion check matches |
| `DO_NOT_EXPORT` | the export tooling's substring check |
| `FIGMA-HISTORICAL` | no probe in the fixture |

## Harness note

The fallback in `SKILL.md` uses `mcp.endpoint` and `mcp.credentials_path`.
