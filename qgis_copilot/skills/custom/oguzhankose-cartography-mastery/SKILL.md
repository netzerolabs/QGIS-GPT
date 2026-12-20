---
name: oguzhankose-cartography-mastery
description: Exact style-cloning blueprints & prompt cookbook to replicate all 31 static publication map styles from oguzhankose.com (physical world projections, Spilhaus ocean maps, Goode interrupted NULL dot-piles, cyclone rose magnifier lenses, archival geological plates on 3D relief, micro-honeycomb 3D hex-on-DEM urban posters, floating cutaway terrain slabs with glowing extruded fault walls & point-light relighting, bundled Bosphorus silk flow corridors, rotated light-mode city glow maps, radial predator-prey clock glyphs, and proportional nested ink-circle legends).
keywords: oguzhan, oguzhankose, oguzhan kose, replika, semirip mungkin, identik, spilhaus, goode, dot pile, cyclone rose, lensa melingkar, clip circle, hex 3d, antalya, sesar 3d, bioluminesens, broadway, grain corridor, bosphorus, ukiyo-e, ripples, enduro, radial glyph, lynx, authagraph, geologi 1916, 1855, nemrut, aladaglar, beacons, mid-atlantic, drained sea, style clone, editorial atlas
license: MIT
---

# Oğuzhan Köse Cartography Mastery — Style-Cloning Blueprints

Use this skill whenever the user asks to replicate, match, or design a map in any of the **31 static cartographic styles** of `oguzhankose.com` (or requests high-fidelity publication cartography with *exact-match* visual discipline).

## The Strict Rules & 8-Axis Visual Style-Cloning Protocol (Mandatory Before Rendering)

### Strict Rule #0 — Geometry Type Fidelity (NEVER Substitute Wrong Geometry!)
- **Projected degree grid → Vector polygon grid, NOT raster**: For gridded climate/SST/ocean maps (e.g. *El Niño Spilhaus*), ALWAYS use **`create_projected_graticule_grid`** (discrete bordered curved quads merged near poles, zero seam wrap!). Never blur it into a smooth raster.
- **2D hexbin mosaic → Vector hex polygons, NOT pixel raster**: For regional divergence/urbanization maps (e.g. *Türkiye 2D*), ALWAYS use **`create_hexbin_grid`** at both national & zoom scales with discrete stepped fills and white hairline borders.
- **Oblique 3D panorama → `render_3d_perspective_scene(full_bleed=True)`, NOT flat 2D**: For crater calderas, tsunami coasts, twilight beacons, and mid-ocean rifts (*Nemrut*, *Tsunami Japan*, *Beacons*, *Atlantic*), use `full_bleed=True` (zero boxy plinth!).
- **Full-bleed 2D shaded relief → `render_3d_relief_raster`, NOT floating boxy 3D cube**: For drained-sea basins or wide regional bathymetry (*The Sea That Already Drained*), use full-bleed high-resolution 2D hillshade/AO relief.

### Strict Rule #1 — In-Map Cartographic Completeness
Every replicated or publication map MUST carry complete internal cartography — never an empty silhouette:
- Curved/projected **graticules**, **Equator**, and **Tropics (23.4°N/S)** where global.
- Authentic **ocean, continent, mountain, lake, and city labels** (italic serif for water, tracked caps for regions/plates).
- **Inline numeric values** directly beside points/callouts (e.g. `Seattle 35`, `1999 7.4`, `same year / lynx 1 yr later`).
- **Directional flow arrows, sightlines, travel-time isochrones, or motion fades** (`create_tapered_tracks(mode="motion_fade"|"braided_rope")`).
- **3D vertical pins** on terrain scenes (`pin_style="monolith"|"lollipop"|"flame"`).
- **Complete matching legend** (`colorbar_svg`, discrete swatch chips, `nested_circles`, or `column_scale`).

### Strict Rule #2 — Editorial Information, Placement & Custom Artwork Completeness
Every publication-grade or replicated map MUST populate all **6 editorial zones** with balanced placement and zero opaque boxes obscuring the map:
1. **Header**: Title, optional kicker/tagline, and concise multi-line narrative intro.
2. **In-map callouts & curved arrows**: Use `add_layout_leader_callout(curved=True, arrow=True, ...)` with multi-line `\n` labels tied to exact map coordinates.
3. **Structured multi-section legend**: Use **`add_layout_custom_svg(preset='editorial_legend_card'|'stratigraphic_column'|'key_ring_clock')`** for multi-section keys matching every visual element on the map.
4. **Side info & KPIs**: Callout stats, methodology notes, regional comparisons, and edge annotations placed naturally in open margin / ocean negative space.
5. **Custom illustrations & bespoke diagrams**: Use **`add_layout_illustration(image_path=..., remove_bg='white'|'black'|'auto', crop_norm=..., caption=...)`** for natural-history engravings, silhouettes, cutaway legend tiles, or satellite insets, and **`add_layout_custom_svg(svg_markup=...)`** for bespoke vector graphics.
6. **Credits, scale bar & north arrow**: Complete data provenance + **`scale_bar_editorial`** (or matching `add_layout_scalebar`) + tilted north arrow (`heading`).

### 8-Axis Visual Style-Cloning Protocol
1. **Projection & True Physical Aspect Ratio**: Match the exact projection (`equal_earth`, `equal_earth_pacific`, `spilhaus` `ESRI:54099`, `goode_interrupted`, `miller_peel_3lobe`, `orthographic_hemi`, `authagraph_approx`, Pacific Albers `+lon_0=180`, Canada Lambert `EPSG:3978`, CONUS Albers `ESRI:102003`, local UTM for DEM/slope/hex). Never stretch a terrain slab or world oval to fit an arbitrary box.
2. **Full-Bleed vs Framed Archival Mat**: Posters (`Antalya 3D`, `Nemrut`, `Beacons`, `Atlantic`, `Tsunami`, `Broadway`, `Grain Corridor`, `Anglerfish`) MUST bleed edge-to-edge (`x=0, y=0, w=page_w, h=page_h`). Archival/world plates (`Equal Earth`, `1855`, `Texas 1916`, `Aladağlar`, `Meteorites`, `Rain Has Favorites`) float on clean white or warm ivory (`#f7f5f0` / `#ede9df`).
3. **Exact Palette & Contrast Fidelity**: Copy exact foreground/background hex values from the blueprint below. Never substitute harsh default primaries or dark mode when the reference is light mode (e.g., *Broadway at 3 a.m.* is **Swiss light gray `#edf1f4` + vermilion `#ef4444`**, NOT dark neon!).
4. **Smooth Relief & Clean Sea Cutout**: Pre-smooth steep cliffs (`gaussian_filter`), separate geometric `mesh_z_gain` from ray-marched lighting `z_exaggeration`, and ALWAYS mask oceans out via `sea_cutout=True` (floating peninsula over pure `#ffffff`) OR `sea_color="#9ecae1"` (flat cerulean basin) OR DEM `NoData` (so ukiyo-e coastal ripples shine through).
5. **Micro-Hex Density & Power-Law Scaling**: For 3D urban carpets (*Antalya*, *Istanbul Rainfall*), keep 70–85% of land as a flat near-white undulating honeycomb carpet (`#f2f4f2`) and compress urban spike heights with **`height_power=0.60..0.68`** + **`base_dem_skirt=True`** so cities read as sculpted pastel skylines instead of jagged needles.
6. **Typography Hierarchy & Zero Overlap**: Separate title and subtitle cleanly (prefer two `add_layout_text` items OR `ModeHtml` with explicit `pt` units — never mix oversized outer `size` with tiny `px` spans). Serif (`DejaVu Serif`) for headlines/physical landforms/water italics; Sans (`DejaVu Sans`) for KPIs/UI/credits.
7. **Mathematically Anchored Callouts & Circular Lenses**: Always pass `project_points=[...]` to `render_3d_perspective_scene` and place `add_layout_leader_callout` pins from returned `norm` coordinates. Always anchor locator view cones via `add_layout_view_cone(map_id=..., camera_xy=...)`. Use native **`clip_circle=True`** on `add_layout_map` for magnifier lenses & hemisphere insets.
8. **Zero Data Fabrication & Honest Substitution**: Always acquire authentic open data (Natural Earth, AWS Elevation Tiles, Copernicus DEM, WorldPop, NOAA ERSST/IBTrACS, NASA Meteorites/CNEOS, GBIF, Open-Meteo, Overture Maps, OSM, Macrostrat). If a private survey, photogrammetry scan, proprietary formula (AuthaGraph), or Blender mesh is unavailable, substitute an honest open proxy and state it explicitly in a concise footer credit.

---

## The 10 Visual Archetype Blueprints

### 1. Physical World & Floating Polyhedral Unfoldings
- **References**: *Equal Earth Physical World*, *Equal Earth 150°E*, *The World from 150°E*, *AuthaGraph*
- **Palette**: Pure white `#ffffff` mat, ocean `#204457 -> #4b7f8f -> #a8cccf`, land `#b4c99e -> #d5d8ad -> #e4d3a9 -> #c5a27d -> #edf0f2`.
- **Pipeline**:
  - `set_project_crs("equal_earth" | "equal_earth_pacific")` → `HYP_50M_SR_W.tif` + `render_3d_relief_raster(blend_mode="multiply", opacity=0.58..0.72)` → inverted white oval mask.
  - For polyhedral floating continents: `warp_raster_custom_projection(raster_layer="world_hyp", projection="authagraph_approx", land_mask_layer="ne_50m_land", drop_shadow=True, background="#ffffff")`.

### 2. Ocean-Centric Spilhaus (Discrete Graticule Grid & Bioluminescence)
- **References**: *El Niño (Spilhaus)*, *Lamps Below the Ocean's Last Light*
- **Palette**:
  - *El Niño*: `#f6f5f0` margin, `#ebe6d8` land, 10-step discrete `-3..+5°C` bordered quads (`#d8d2c6`, `0.10 mm`) + polar sea-ice `#b6cfd8`, Niño 3.4 crimson `#991b1b` box.
  - *Anglerfish*: `#0c2c36 -> #1d6470 -> #76b6b8 -> #dcece6` clarity/bathymetry, hillshaded taupe `#968a80` land with sunlit upper Eurasia glow, 6,000 pinpoint `#eefcf7` starlight dots.
- **Pipeline**:
  - *El Niño*: **`create_projected_graticule_grid(step_deg=1.5, polar_merge_lat=70, target_crs="ESRI:54099", sea_ice_lat_n=76, sea_ice_lat_s=-65, stops=[...])`** + curved `10°` graticule + bold dark Equator + full ocean/continent labels.
  - *Anglerfish*: inverse-sampled `spilhaus_ocean_clarity.tif` + `spilhaus_land_relief_angler.tif` + pinpoint GBIF dots (no giant blobs!).

### 3. Interrupted Projections (`miller_peel_3lobe`) & Missing-Data Dot Piles
- **References**: *Meteorites: lat, lon = NULL*
- **Palette**: Parchment `#f7f5f0`, slate-blue ocean `#89aec4`, white continents `#f6f5f0`, finds `#1d5fa3`, fireballs & hollow NULL ring piles `#9e3528`.
- **Pipeline**: `reproject_custom_projection("miller_peel_3lobe", include_ocean_frame=True, include_graticule=True)` (cut at 170°W/25°W/100°E, tapered polar V-cracks) → binned circles + fireball tails → `dot_pile` tucked into cracks with connector curves.

### 4. Vertical Rotated Track Maps + Motion Fade + Circular Rose Magnifiers
- **References**: *Tropical Cyclones Bend Away from the Equator*
- **Palette**: Deep slate-teal `#254a54` / `#12323c`, tracks faded faint→bright (`#dbeafe`), Cat 3+ `#f5c451`, golden equator rule `#e9c46a`.
- **Pipeline**: `create_tapered_tracks(mode="motion_fade", n_bins=5)` + `normalize_tracks_to_origin` → center map `add_layout_map(rotation=-90)` with Tropics `23.4°N/S` → top-right & bottom-left **`add_layout_map(clip_circle=True)`** with distance axes (`2,000`, `4,000 km`).

### 5. Archival Geological Plates, Spotlight Masks & 3-Panel Topographic Figures
- **References**: *Idaho in Natural Colour*, *Texas Geology 1916*, *What Geology Knew in 1855*, *Nemrut Caldera*, *Aladağlar*
- **Palette**: Warm ivory/parchment `#ebe6da` / `#ede9df` / `#f2ede2`; natural forest greens or Macrostrat lithology colors multiplied with ray-marched relief.
- **Pipeline**:
  - Spotlight: `render_3d_relief_raster(blend_mode="multiply")` + `style_figure_ground_mask(drop_shadow=True, shadow_blur=5.0)`.
  - 1855 Plate: exterior degree ticks + dual bottom **`clip_circle=True`** hemisphere insets + discrete colorbar.
  - Aladağlar: 3-panel `a/b/c` (overview `panel_a`, country `panel_b` with `overview_of="panel_c"`, main DEM + toothed `marker_line` `panel_c` created FIRST).
  - Nemrut: full-bleed `cover=True` + giant thin translucent serif `NEMRUT` (`opacity=0.72, letter_spacing=5.5`).

### 6. Ukiyo-e Coastal Ripples & Multi-Frame Story Posters
- **References**: *Tsunami Monuments of Northeast Japan*
- **Palette**: Seafoam-teal `#9fc5c2`, ripple strokes `#4b7b7d`, soft ivory-stone land `#ded8c9`, vermilion monument pins `#b9382c`.
- **Pipeline**: `create_coastal_ripples(land_layer=...)` + DEM masked to `NoData` over sea (`<= 1.0 m`) + `render_3d_relief_raster(opacity=0.38)` + top-right locator + frosted `add_layout_chart_svg(kind="bars", background_opacity=0.86)`.

### 7. Micro-Honeycomb 3D Urban Columns on DEM (*Antalya / Türkiye / Florida*)
- **References**: *Antalya 3D*, *Fifty Years of Urbanization in Türkiye 2D*, *Florida Sandcastles*
- **Palette**: Sky `#dce8f0` → sea `#89c2de`, 75–85% carpet `#f2f4f2`, urban orchid-magenta `#b459a4`, suburban `#d49bc9`, rural sage `#77a859` (sand `#e2d7c5 / #cbbba4` for Florida).
- **Pipeline**: `create_hexbin_grid(hex_size=1600..2200)` → `render_3d_perspective_scene(mode="columns", base_dem_layer=..., base_dem_skirt=True, water_layer=..., height_power=0.62..0.68, zoom=1.85..2.0, dof=True, horizon_haze=0.72, project_points=[...])` → `add_layout_view_cone(map_id=..., camera_xy=...)` + `add_layout_leader_callout`.

### 8. Floating Cutaway Slabs, Full-Bleed Oblique 3D Panoramas & Vertical Pins
- **References**: *The Fault Walking Toward Istanbul*, *The Beacons Are Lit*, *The Sea That Already Drained*, *Where the Atlantic Is Still Opening*, *Rainfall over Istanbul*, *Nemrut Caldera*, *Tsunami Monuments Japan*
- **Pipeline**:
  - *Nemrut / Tsunami*: `mode="terrain", full_bleed=True` (520px mesh, no plinth!) + `pin_style="monolith"` for upright red warning stones.
  - *Fault*: `mode="terrain", bg_mode="studio_white", float_shadow=True, overlay_layers=[{extrude_height: 0.032, glow: True, color: "#d64531"}, {pin_style: "lollipop", pin_label_field: "lbl"}]`.
  - *Beacons*: `full_bleed=True, water_ripples=True, lighting_preset="twilight", overlay_layers=[{pin_style: "flame", light_radius: 1.15, light_color: "#ffbc58", light_intensity: 1.35}]`.
  - *Sea Drained*: **FULL-BLEED 2D shaded relief** (`render_3d_relief_raster`), NOT a floating cube, with sandstone land, slate-blue seabed, flat turquoise residual lakes, and 3 profile cards.
  - *Atlantic Opening*: `full_bleed=True, lighting_preset="abyssal", ocean_peel_flanks=True` + glowing `PB2002` rift line.
  - *Istanbul Rainfall (dual identical camera)*: TOP `mode="columns", base_dem_layer="ist_dem", bg_mode="studio_white"` + `column_scale`; BOTTOM `mode="terrain", texture_layer=<watershed RGB>, sea_cutout=True, float_shadow=True`.

### 9. Braided Maritime Silk Ropes & Orthographic Plume Hemispheres
- **References**: *Ukraine's Grain Corridor*, *Too High to Smell*, *The Invisible Reach*
- **Pipeline**:
  - *Grain Corridor*: **`create_tapered_tracks(mode="braided_rope", waypoints=[...], spreads=[...], strands=280, twist_idx=..., bulge_idx=..., jitter=...)`** colored gold `#dfb434` / wispy outer blue `#38689c` + `barcode_fan`.
  - *SO₂ Plume*: native `+proj=ortho +lat_0=22 +lon_0=68` (`-dstalpha`) with plume & ticks pre-projected via `pyproj` into `ortho_crs`, curved `PATH OF THE SULFUR CLOUD` arrow, and odor-threshold core.
  - *Fukushima*: Pacific Albers (`+lon_0=180`) + fallout dispersion wash, 3 colored dated trajectories, 120 curling ocean-drift filaments, bottom-left detail inset + bottom-right **`clip_circle=True`** lens with Hawaii.

### 10. Editorial Swiss Minimalism, Enduro Rings, Proportional Ink Circles & Smooth Radial Clocks
- **References**: *Rain Has Favorites*, *Four Laps of a 5 km Enduro Loop*, *AI Is the New Black*, *The Lynx Follows*, *Broadway at 3 a.m.*
- **Pipeline**:
  - *Broadway 3 a.m.*: **Light-mode `#f8f9fa` / `#edf1f4`** + `add_layout_map(rotation=29)` + Overture buildings/streets + `style_glow(color="#ef4444", blend_mode="normal")`.
  - *AI Is the New Black*: `#f7f6f2` canvas + subtle Texas 3D relief + oil-well stipple + `style_proportional(exponent=0.57, color="#111827")` + **`nested_circles`**.
  - *Enduro Loop*: **`create_track_ribbons(mode="enduro_rings")`** (dashed speed rings + wavy lap curves + radial blush→oxblood HR bars).
  - *Lynx Follows*: Canada Lambert `EPSG:3978`, mint sea `#8cc2b8`, **`create_radial_glyphs(style="smooth_band")`** + Boreal Forest band + lag labels.
  - *Rain Has Favorites*: CONUS Albers `ESRI:102003`, coral-orange `0 days` patches + muted blue steps + inline numeric city labels + 365-day curve.
