# Liquid Glass UI

- Source: https://github.com/bilalgursen/liquid-glass
- Documentation: https://liquidglass.onemorethink.dev/docs
- Commit: `54339a38f2c8df4fd52243ece1e813cc4eeeaa86`
- License: MIT, copied in `liquid-glass/LICENSE` and `dist/vendor/liquid-glass-LICENSE.txt`.

All files under upstream `src/components/liquid-glass/` were copied verbatim. Atlas customizations are in `ui/atlas-liquid.tsx`, `ui/theme.css` and the appearance settings. The engine, shaders, spring constants and component implementations are unmodified. Dependencies are pinned in `ui/package-lock.json`.

Atlas uses GlassButton, GlassLayer, GlassCard, GlassTabs, GlassSelect, GlassInput and Switch. All assets are bundled locally; runtime does not contact the documentation site or a CDN.
