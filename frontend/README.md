# Starwind-adapted, Django-rendered frontend

This is an explicit **Django port of the open-source documented Card/Form and Table compositions**, not an installed Astro or React integration and not a copied Starwind Pro block. Starwind’s styled-only compositions are used as the source structure: Card → Header / Title / Description / Content / Footer; semantic Table sections; Label / Input / Button. Django `{% include %}` partials replace component imports. The inputs, buttons and details use native browser behavior, so there is no Starwind JavaScript runtime or client framework to build or hydrate.

Upstream sources inspected 2026-12-15:
- https://starwind.dev/docs/components/card.md — form inside card composition.
- https://starwind.dev/docs/components/table.md — semantic table composition.
- https://starwind.dev/docs/getting-started/manual-setup/ — semantic color-token vocabulary.
- https://github.com/starwind-ui/starwind-ui — MIT source-owned component project.
- https://raw.githubusercontent.com/starwind-ui/starwind-ui/main/LICENSE — retained in `vendor/starwind/LICENSE`.

No paid/sign-in-only blocks were copied. We preferred these public block-like compositions rather than introducing an Astro build or replacing Django with React/StyleX for Astryx. Custom layout and styles adapt the compositions to route planning; they are not claimed to be an unmodified upstream theme.

## Modify blocks, not pages

- `planner/templates/planner/blocks/route_form.html`: Card/Form block; includes search preferences and accessible labels.
- `planner/templates/planner/blocks/fuel_table.html`: Card/Table block, scrollable on small screens.
- `planner/templates/planner/blocks/navigation.html`: shared navigation.
- `planner/templates/planner/ui/{brand,footer}.html`: shared primitives.
- `planner/static/planner/app.css`: local semantic tokens and component styles; no CDN fonts or Tailwind runtime.
- `form.js`: submit, swap, timeout, coverage state, server errors.
- `map.js`: safe text rendering, real Leaflet map when available, explicitly labeled geometry-only fallback.

All business logic stays in the Django/DRF API. A static preview expands only includes/known demo branches; it is not evidence that Django's template engine ran. The separate HTTP browser gate tests actual Django rendering once dependencies are installed.

## GitHub reuse and notices

`vendor/starwind/SOURCES.json` maps the inspected public upstream compositions to
local blocks. `vendor/starwind/LICENSE` and `ATTRIBUTION.md` preserve Starwind's MIT
notice and its upstream attribution. The repo was inspected through public web
sources; it was not cloned in this network-limited runner. The adapted UI is not
presented as an unmodified checkout or as Starwind Pro. Navigation and the road
summary are project-authored compositions around those adapted form/table blocks.
