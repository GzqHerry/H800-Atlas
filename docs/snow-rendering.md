# Atlas snow surface rendering

Research and revision: 2026-12-08.

## References and scope

- [Disney Animation: Matterhorn](https://www.disneyanimation.com/technology/matterhorn/): snow has granular and cohesive behavior. Its production MPM solver models deformation and compaction. Atlas only uses a lightweight loose/packed mass approximation; it does not implement MPM.
- [DICE: Creating the Iconic Hoth Maps](https://blog.playstation.com/?p=165329): artists researched the real location in Norway, and the game gradually accumulates snow on exposed characters and props. Atlas deposits snow on exposed component tops, excluding the internal cover/statistics join.
- [Unreal: Creating Layered Materials](https://dev.epicgames.com/documentation/en-us/unreal-engine/creating-layered-materials-in-unreal-engine): upward-facing surface selection, reduced-contrast snow color, restrained normals, roughness variation and pale blue shading. These inform the 2D material rather than introducing a 3D engine into the dashboard.

## Geometry

Read all four computed CSS corner radii, including elliptical/percentage radii and CSS overlap scaling. Clip to that exact rounded rectangle. The upper snow surface follows the corner ellipse with an inset; deposition diminishes as the surface turns vertical. Do not assume a uniform 24 px radius or shift the raster above the panel.

Size the overlay backing store from its actual bounding rectangle, not `innerWidth`: native scrollbar gutters can make a fixed `width:100%` canvas narrower than the viewport. Map viewport coordinates into the canvas using the measured origin and per-axis backing scale. A ResizeObserver handles gutter changes even when no window resize event occurs. Alignment checks must include the displayed canvas transform, rather than only inspecting its backing pixels.

The home cover and statistics are one visual component. Its statistics section must never act as a separate snow-catching ledge.

## Material and performance

Snow body is opaque. Only subpixel boundary coverage is transparent. Fine stable grain and shallow relief affect color rather than opacity, with a cool compact lower lip and a narrow contact shadow. Avoid broad alpha falloff or coarse cloud noise, which make snow look like fog.

Rasterize deposits at the overlay backing resolution (2–3 pixels per CSS pixel); do not upscale one-pixel-per-CSS-pixel tiles. Cache the material at 2 Hz and animate flakes at approximately 30 fps. Geometry and pixel-ratio changes invalidate the material cache. Accumulation is bounded and preserves existing menu/control exclusion, reduced-motion, clearing and background suspension behavior.

## Visual acceptance

Inspect actual composed pages at desktop, tablet and phone widths, in light and dark themes. Check the left and right corners at high density, asymmetric elliptical corners, the cover/statistics join, scrolling and a long accumulation interval. Verify menu opening and settings remain usable, no opaque snow lies outside the component outline, and the snow body retains opaque pixels instead of becoming translucent texture.
