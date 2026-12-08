# Liquid Glass theme

The top-level **整体主题** choice selects `Atlas 经典` or `Liquid Glass`. The four customization sections start collapsed and share an accordion group. Their summaries show current choices. Existing storage keys remain valid; `h800-design-system` is the only new key. New and existing browsers remain on Atlas until the user chooses Liquid Glass.

Liquid Glass is a complete composition: a floating navigation bar, separate summary cards, clearer panel spacing, pill actions, refracting controls, travelling segmented selections, liquid select popups, search fields with detachable clear controls, and glass snow switches. Data-dense panels retain readable surfaces. Scene photography, star calculations, weather and backend actions are unchanged. Clear/frosted preference also controls the new theme's cards, adapted surfaces and search fields. The library's select popup and travelling lens retain their own optical material.

The official React/WebGL2 components are vendored without edits; provenance is in [the source record](../ui/vendor/liquid-glass.SOURCE.md). The adapter mounts React islands beside the original native controls and forwards actions to the existing handlers. Native controls remain the data and form submission source. Islands are disposed when their owners are replaced or the theme is switched off. Atlas's existing native dialogs retain their focus, Escape and confirmation behavior.

## Build

Run `npm ci` then `npm run build` in `ui/` (Node.js 22+). This writes `dist/liquid.js` and `dist/liquid.css`, committed build artifacts consumed by `publish.sh`; deployment does not install Node dependencies. Tailwind utilities have no preflight and are scoped to the optional theme. Theme variables are attached only to `html[data-design-system=liquid]`. The same build emits dependency license notices.

## Validation

Run `python ui/smoke.py` with Python Playwright and Chrome installed. It assembles the source page, uses read-only API fixtures, and checks theme hierarchy, select interactions, responsive layout, persistence, classic restoration and WebGL fallback. No account or server credentials are needed.

Check both themes at 1440, 820 and 390 px, then use the actual settings entry point. Exercise Select with pointer/keyboard, snow Switch, clear/frosted material, local storage reload, repeated theme switches and cross-tab changes. Navigate all five business pages; search/clear fields must update the existing form value. Repeated ranking updates and page refreshes must not duplicate islands or lose handlers. Confirm original photography and independent weather are retained, and no refracting elements remain after returning to Atlas.

Also test reduced motion and WebGL2 unavailable: the upstream CSS fallback must remain readable and interactive. The upstream engine pauses when resting and tracks visibility; no per-card permanent animation loop is added by Atlas. Busy pages should be checked with real data, not just empty fixtures.
