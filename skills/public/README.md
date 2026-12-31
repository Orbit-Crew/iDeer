# skills/public — upstream landing zone (not the authoritative skill tree)

This directory only receives original upstream skill packages. Do not make
enterprise adaptations here (governance frontmatter, offline behavior,
rebranding): upstream merges overwrite this tree freely.

The authoritative bundled skill tree is [`resources/skills/`](../../resources/skills/).
Enterprise skill content lives there and ships to the runtime (docker
bind-mount) and intranet packaging. Skill review and the script-level test
loader both target `resources/skills/` only.

To take an upstream change: copy what you need from here into
`resources/skills/<skill>/`, preserving that copy's enterprise SKILL.md
adaptations, and align it with the script-level tests in
`backend/tests/unit/skills/`.

This landing-zone rule is declared in the root `AGENTS.md` (mirrored to
`CLAUDE.md`), which is the surviving authority for repository structure.

## Reconciliation with `resources/skills/` (issue #261, P0-13)

`resources/skills/` is authoritative; this tree is upstream-only. The
divergence is reconciled as follows, not by copying files across:

### Common skills with a runtime-only governance flag

Five skills exist in both trees, but only the runtime copy carries the
`requires-internet` governance frontmatter (the landing-zone copy must stay
upstream-pristine). The runtime flags are the ones that hide internet-only
skills in offline deployments:

| Skill | Runtime `requires-internet` | Landing-zone frontmatter |
| --- | --- | --- |
| `academic-paper-review` | `false` (offline, uploaded files only) | no flag |
| `chart-visualization` | `true` | no flag |
| `music-generation` | `true` | no flag |
| `newsletter-generation` | `true` | no flag |
| `systematic-literature-review` | `true` | no flag |

The remaining common skills either already carry the same flag in both
trees (`image-generation`, `podcast-generation`, `video-generation`) or
differ only by runtime additions such as `description_zh` (e.g.
`bootstrap`, `data-analysis`); neither case is a governance divergence.

### Landing-zone-only skills

| Skill | Disposition |
| --- | --- |
| `claude-to-deerflow` | Superseded by the runtime successor `claude-to-ideer` in `resources/skills/`. Do not promote the upstream copy as-is; take changes through `claude-to-ideer` instead. |
| `skill-reviewer` | No runtime successor. Stays landing-zone-only and is not shipped to the runtime. Promote only by copying into `resources/skills/` with enterprise adaptations and script-level tests. |
