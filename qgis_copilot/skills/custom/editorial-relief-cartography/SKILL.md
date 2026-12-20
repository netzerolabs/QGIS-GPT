---
name: editorial-relief-cartography
description: Publication-grade editorial topographic & relief cartography cookbook (Bromo-Tengger-Semeru Slope Atlas series & Oguzhan Kose cartographic portfolio styles). Covers multidirectional hillshade with Multiply blend mode, discrete percent-slope classification, raster class area statistics, dual-tier 100m/500m rule-based contours, DEM peak labeling, inverted-polygon figure-ground spotlight masks with drop shadow, custom PROJ world projections (Pacific-centred Equal Earth), geomorphological/tectonic fault symbology, and the editorial_topographic 4-column poster layout.
keywords: kemiringan lereng, slope map, peta topografi, shaded relief, editorial topographic, oguzhan kose, bromo, semeru, hillshade multiply, multidirectional hillshade, figure ground mask, inverted polygon, equal earth, pacific centred, geomorphology, tectonic fault, swatch table, stacked bar, proporsi luas
license: MIT
---

# Editorial Relief & Publication Cartography Cookbook

This skill encodes exact end-to-end workflows for two publication-grade cartographic standards:
1. **Topographic Slope & Relief Atlas Sheets** (e.g., *Seri Peta Topografi — Kemiringan Lereng Kompleks Bromo–Tengger–Semeru*): warm ivory parchment sheet (`#f7f5ef`), tracked kicker, classic serif title, italic serif subtitle, split two-tone north arrow (`U`/`N`), double-neatline hero map with subtle white 5 km UTM grid + 4-side outside km annotations, and a 4-column editorial footer (swatch table with computed area %, 100% horizontal stacked proportion bar + takeaway, bespoke vector symbol key, regional locator inset map with red extent box, and alternating box scale bar + technical metadata).
2. **Oğuzhan Köse–Grade Cartographic Portfolio Styles**:
   - **Natural Colour / Satellite + Shaded Relief with Figure-Ground Spotlight Mask** (focal state/region pops in crisp relief while surrounding terrain softly washes out with a lifted drop shadow).
   - **Historical Map Restored Over Real Elevation** (`georeference_raster` + `blend_mode="multiply"` over multidirectional DEM hillshade).
   - **Custom Re-centred World Projections** (`set_project_crs("equal_earth_pacific")` or custom PROJ strings `+proj=eqearth +lon_0=150 ...`).
   - **Geomorphological & Tectonic Fault Maps** (`style_rule_based` with toothed/ticked `marker_line` for thrust faults/moraines/scarps and vector `hatch_color`/`hatch_angle` geological fills).
   - **Data-Driven Storytelling Maps** (chronological rupture lines, hexbin grids, flow corridors, stacked proportion bars, and clean negative-space typography).

---

## Recipe A: Topographic Slope Atlas Sheet (*Kemiringan Lereng*)

### 1. Acquire DEM & Reproject to Local Metric UTM CRS
Never compute slope or hillshade on `EPSG:4326` degrees. Always reproject to the local UTM zone (e.g. `EPSG:32749` WGS 84 / UTM Zone 49S for East Java):
```python
set_project_crs("EPSG:32749")
# After loading Copernicus DEM GLO-30m COG via search_stac_items + load_public_cog:
run_processing("gdal:warpreproject", {
    "INPUT": "copernicus_dem",
    "TARGET_CRS": "EPSG:32749",
    "RESAMPLING": 1,  # Bilinear
}, output_name="dem_utm")
```

### 2. Derive Percent Slope (`AS_PERCENT=True`) & Dual-Tier Contours
```python
# Slope in PERCENT (0–8%, 8–15%, 15–25%, 25–45%, >45%)
run_processing("gdal:slope", {
    "INPUT": "dem_utm",
    "BAND": 1,
    "SCALE": 1.0,
    "AS_PERCENT": True,
}, output_name="slope_pct")

# 100 m topographic contours
run_processing("gdal:contour", {
    "INPUT": "dem_utm",
    "BAND": 1,
    "INTERVAL": 100.0,
    "FIELD_NAME": "ELEV",
}, output_name="contours_100m")
```

### 3. Apply Publication-Grade Cartographic Layer Stack (Bottom → Top)
**CRITICAL:** Never wash out slope/hypsometric colors using plain 50% opacity on a grey hillshade. Use **multidirectional hillshade with `blend_mode="multiply"`** so the earth-tone slope palette stays rich while volcanic calderas and gullies gain crisp 3D depth!

```python
# 1. Discrete 5-class Earth-Tone Slope Palette (bottom)
style_raster(
    layer="slope_pct",
    mode="discrete",
    stops=[
        {"value": 8,    "color": "#eef0e4", "label": "0 - 8 % Datar"},
        {"value": 15,   "color": "#d4d9b8", "label": "8 - 15 % Landai"},
        {"value": 25,   "color": "#eed391", "label": "15 - 25 % Agak curam"},
        {"value": 45,   "color": "#dc9c66", "label": "25 - 45 % Curam"},
        {"value": 9999, "color": "#9d503a", "label": "> 45 % Sangat curam"},
    ],
)

# 2. Blender/Rayshader-Grade 3D Ray-Marched Shaded Relief (Cast Shadows + AO + Multiply!)
render_3d_relief_raster(
    dem_layer="dem_utm",
    output_name="relief_3d_raytraced",
    azimuth=315,
    altitude=28,
    z_factor=2.0,
    shadow_strength=0.55,
    ao_strength=0.45,
    imhof_tint=False,
    blend_mode="multiply",
    opacity=0.76,
)
# (Or fast fallback: style_raster(layer="dem_utm", hillshade={"azimuth": 315, "altitude": 45, "z_factor": 1.6, "multidirectional": True}, blend_mode="multiply", opacity=0.62))

# 3. Dual-Tier Contours via style_rule_based (100m minor + 500m index)
style_rule_based(
    layer="contours_100m",
    rules=[
        {"label": "Kontur indeks 500 m", "filter": '"ELEV" % 500 = 0', "color": "#3e2f24", "width": 0.28, "opacity": 0.70},
        {"label": "Kontur interval 100 m", "else_rule": True, "color": "#5a4638", "width": 0.12, "opacity": 0.36},
    ],
)

# 4. Peak / Summit Markers (▲) with soft cream halo labels
style_single(layer="peaks", color="#1f1c19", outline_color="#f7f5ef", size=2.4)
set_labels(
    layer="peaks",
    expression='"name" || \'\\n\' || format_number("elev", 0) || \' m\'',
    size=6.5, color="#1f1c19", font="DejaVu Serif", italic=True,
    buffer_size=0.8, buffer_color="#f7f5ef", buffer_opacity=0.85,
)
```

### 4. Compute Authentic Area Percentages (Never Fabricate!)
```python
stats = raster_class_stats(
    layer="slope_pct",
    breaks=[0, 8, 15, 25, 45, 9999],
    labels=["Datar", "Landai", "Agak curam", "Curam", "Sangat curam"],
    bbox=study_bbox,
)
# Extract exact percentages for the swatch table & stacked proportion bar:
# steep_pct = stats["classes"][3]["pct"] + stats["classes"][4]["pct"]
```

### 5. Compose the Exact `editorial_topographic` Sheet
```python
create_styled_layout(
    name="Kemiringan_Lereng_Bromo",
    style_theme="editorial_topographic",
    page_size="A4",
    orientation="portrait",
    kicker="SERI PETA TOPOGRAFI  ·  04",
    title="Kemiringan Lereng",
    subtitle="Kompleks Bromo – Tengger – Semeru, Jawa Timur",
    north_label="U",
    scale_word="SKALA",
    extent_layer="slope_pct",
    bbox=study_bbox,
    grid_interval=5000,
    grid_format="km",
    grid_note="Grid UTM 5 km · label tepi dalam km",
    swatch_title="KELAS KEMIRINGAN LERENG",
    swatch_items=[
        {"color": "#eef0e4", "range": "0 - 8 %",   "label": "Datar",        "value": f"{c0:.1f} %".replace(".", ","), "pct": c0},
        {"color": "#d4d9b8", "range": "8 - 15 %",  "label": "Landai",       "value": f"{c1:.1f} %".replace(".", ","), "pct": c1},
        {"color": "#eed391", "range": "15 - 25 %", "label": "Agak curam",   "value": f"{c2:.1f} %".replace(".", ","), "pct": c2},
        {"color": "#dc9c66", "range": "25 - 45 %", "label": "Curam",        "value": f"{c3:.1f} %".replace(".", ","), "pct": c3},
        {"color": "#9d503a", "range": "> 45 %",    "label": "Sangat curam", "value": f"{c4:.1f} %".replace(".", ","), "pct": c4},
    ],
    stacked_title="PROPORSI LUAS DALAM PETA",
    stacked_caption=f"{(c3 + c4):.1f} % area lebih curam dari 25 %".replace(".", ","),
    symbol_title="SIMBOL",
    symbol_items=[
        {"kind": "line",       "color": "#6d5b4b", "label": "Kontur interval 100 m"},
        {"kind": "thick_line", "color": "#3e2f24", "label": "Kontur indeks 500 m"},
        {"kind": "triangle",   "color": "#1f1c19", "label": "Puncak (elevasi dari DEM)"},
        {"kind": "grid",       "color": "#8c857b", "label": "Grid UTM 5 km"},
    ],
    key_extent_layer="java_island",
    locator_layers=["east_java_highlight", "java_island"],
    locator_caption="Pulau Jawa · Provinsi Jawa Timur\nKotak merah: cakupan peta",
    meta_lines=[
        "Sistem koordinat: WGS 84 / UTM Zone 49S",
        "Data: DEM global (Copernicus GLO-30m)",
        "Kontur 100 m · Kemiringan (%) dari DEM 30 m",
        "Ukuran kertas: A4 · Resolusi 300 dpi",
    ],
)
```

---

## Recipe B: Oğuzhan Köse Cartographic Portfolio Techniques

### 1. Natural Colour / Satellite Over Shaded Relief + Figure-Ground Spotlight Mask
*Style reference: "Idaho in Natural Colour"*
1. Load true-color satellite imagery (`esri_satellite` or Sentinel-2 COG) + Copernicus DEM 30m.
2. Render DEM as multidirectional hillshade (`style_raster(..., hillshade={"azimuth": 315, "altitude": 40, "z_factor": 1.8, "multidirectional": True}, blend_mode="multiply", opacity=0.65)`) placed ABOVE the satellite layer.
3. Place the focal region boundary polygon on top and apply the inverted-polygon spotlight mask:
```python
style_figure_ground_mask(
    layer="focal_boundary",
    mask_color="#f7f5ef",
    mask_opacity=0.74,
    outline_color="#3a352f",
    outline_width=0.4,
    drop_shadow=True,
    shadow_blur=4.0,
    shadow_offset=1.5,
    shadow_opacity=0.32,
)
```
Result: The focal state/region shines in full true-colour 3D relief and appears gently lifted off a pale-relief parchment background.

### 2. Historical Geological / Archival Map Restored Over Real Elevation
*Style reference: "Texas Geology, 1916"*
1. Georeference the archival map scan (`georeference_raster` with `polynomial2` or `tps`, checking `rmse_pixels < 1.0`).
2. Place multidirectional DEM hillshade above it with `blend_mode="multiply"` (`opacity=0.55–0.70`) so original archival colors are preserved while real topography emerges beneath them.

### 3. Re-centred World Projections (Pacific-Centred Equal Earth, Robinson, Orthographic)
*Style reference: "Equal Earth World Map, Pacific-Centred 150°E"*
```python
set_project_crs("equal_earth_pacific")  # +proj=eqearth +lon_0=150 +datum=WGS84 +units=m +no_defs
# Or any custom PROJ string:
set_project_crs("+proj=ortho +lat_0=39 +lon_0=35 +datum=WGS84 +units=m +no_defs")
```
Add a clean WGS84 graticule via `add_layout_map(..., grid=True, grid_crs="EPSG:4326", grid_interval=30, grid_style="solid", grid_color="#cbd5e1", grid_opacity=0.45)`.

### 4. Geomorphological & Tectonic Fault Linework
*Style reference: "Glacial Geomorphology of the Aladağlar", "The Fault Walking Toward Istanbul"*
Use `style_rule_based` for toothed thrust faults, ticked cirque/moraine rims, and chronological earthquake rupture segments:
```python
style_rule_based(
    layer="tectonic_faults",
    rules=[
        {
            "label": "Thrust Fault / Cirque Rim",
            "filter": "\"type\" = 'thrust'",
            "color": "#9d3b2b",
            "width": 0.45,
            "marker_line": {"shape": "triangle", "interval": 4.5, "size": 1.8, "color": "#9d3b2b", "offset": -0.9},
        },
        {
            "label": "Seismic Gap (Unruptured)",
            "filter": "\"type\" = 'gap'",
            "color": "#c62828",
            "width": 0.7,
            "dash_pattern": "dash",
            "casing_color": "#f7f5ef",
            "casing_width": 1.3,
        },
    ],
)
```

---

## Recipe C: True 3D Cartography (3D Extruded Columns, 3D Terrain Blocks & Native QGIS 3D Layouts)

### 1. 3D Extruded Hexbin / Urbanization Spike Map (*Oğuzhan Köse — İstanbul 1975 to 2025* Style)
Works for any city, country, or thematic polygon/hexbin dataset (`population`, `density`, `building_height`, `growth`):
```python
# 1. Configure native QGIS 3D extrusion (for live QGIS 3D Map Views / QgsLayoutItem3DMap)
style_3d_extrusion(
    layer="hex_grid",
    height_expression='"pop_2025" * 0.08',
    color="#a85597",
    edges=True,
)

# 2. Render crisp 3D oblique perspective scene with cast ground shadows & atmospheric horizon haze
scene = render_3d_perspective_scene(
    mode="columns",
    layer="hex_grid",
    height_field="pop_2025",
    color_field="category",
    color_map={"urban": "#a85597", "suburban": "#d8a4cc", "rural": "#6e9e4c", "low": "#f0f2ee"},
    base_layer="coastline_land",
    heading=20,
    pitch=28,
    z_exaggeration=1.6,
    sky_color="#d9eaf4",
    ground_color="#8cc2de",
)

# 3. Compose full-bleed editorial 3D poster layout
create_blank_layout(name="Urban_3D_Poster", page_size="A4", orientation="portrait", background="#d9eaf4")
add_layout_picture(layout="Urban_3D_Poster", x=0, y=0, width=210, height=297, path=scene["path"], fit="clip", item_id="hero_3d")
add_layout_text(layout="Urban_3D_Poster", x=14, y=12, width=120, height=16, text="İstanbul", size=28, font="DejaVu Serif", color="#1f2937")
add_layout_view_cone(layout="Urban_3D_Poster", x=150, y=14, width=46, height=26, heading=20, fov=55, label="direction of map view", north_label="N")
add_layout_leader_callout(
    layout="Urban_3D_Poster", x=128, y=72, width=64, height=14,
    anchor_x=152, anchor_y=102,
    title="ŞİLE ×1.4", subtitle="4.5K → 6.4K rural residents", accent_color="#3f6212",
)
```

### 2. 3D Oblique Terrain Block Diagram & Native QGIS 3D Map Frame
* **Headless 3D oblique DEM block diagram** (ray-marched cast shadows + cutaway plinth):
  ```python
  scene = render_3d_perspective_scene(mode="terrain", layer="dem_utm", heading=30, pitch=30, z_exaggeration=1.8)
  ```
* **Native QGIS 3D Map Frame inside a Print Layout** (live interactive 3D terrain + extruded layers):
  ```python
  add_layout_3d_map(layout="Map_3D", x=10, y=38, width=190, height=210, dem_layer="dem_utm", vertical_scale=2.0, pitch=48, heading=20)
  ```

---

## Recipe D: Complete 31-Style Oğuzhan Köse Portfolio Playbook

Every style in Oğuzhan Köse's portfolio maps directly to reusable, generalizable tool combinations in `qgis_copilot`:

| Portfolio Archetype | Reference Works | Exact Tool Pipeline (Generalizable to Any Region/Data) |
|---|---|---|
| **Topographic Slope / Relief Atlas** | *Kemiringan Lereng Bromo*, *Aladağlar* | `gdal:slope(AS_PERCENT=True)` → `style_raster(mode="discrete", stops=...)` + `render_3d_relief_raster(blend_mode="multiply")` + `style_rule_based` (100m/500m contours) + `raster_class_stats` → `create_styled_layout(style_theme="editorial_topographic")` |
| **Natural Colour / Archival Map on 3D Relief** | *Idaho in Natural Colour*, *Texas Geology 1916*, *1855 World Geology* | `georeference_raster` or satellite COG + `render_3d_relief_raster(blend_mode="multiply")` + `style_figure_ground_mask(drop_shadow=True)` |
| **Physical World & Exotic Projections** | *Equal Earth 150°E*, *AuthaGraph*, *El Niño (Spilhaus)*, *Meteorites (Goode)*, *Too high to smell* | `set_project_crs("equal_earth_pacific" | "spilhaus" | "bertin1953" | "peirce_quincuncial" | "goode_homolosine" | "healpix" | "werner_heart")` OR custom mathematical warp `reproject_custom_projection(projection="equal_earth" | "goode_interrupted" | "orthographic_hemi" | "authagraph_approx" | "berghaus_star" | "armadillo" | "heart_cordiform" | "polyhedral_diamond", include_ocean_frame=True)` + `add_layout_colorbar_svg` |
| **3D Extruded Hexbin / Spike Maps** | *50 Years of Urbanization in Türkiye*, *Antalya 3D*, *Istanbul Rainfall* | `create_hexbin_grid(hex_size=..., point_layer/raster_layer=...)` → 2D choropleth OR `render_3d_perspective_scene(mode="columns", base_dem_layer=..., water_layer=..., bg_mode="gradient"|"studio_white")` + `style_3d_extrusion` + `add_layout_view_cone` + `add_layout_leader_callout` |
| **3D Oblique Terrain / Seafloor / Fault Blocks** | *The Sea That Already Drained*, *Mid-Atlantic Ridge*, *The Fault Walking Toward Istanbul*, *The Beacons Are Lit*, *The Pine Empire* | `render_3d_perspective_scene(mode="terrain", lighting_preset="daylight"|"twilight"|"desert"|"abyssal"|"alpine", float_shadow=True, overlay_layers=[...], z_exaggeration=2.0)` or `add_layout_3d_map(dem_layer=...)` |
| **Bioluminescent / Night Glow & Cyclone Roses** | *Lamps Below the Ocean's Last Light*, *Broadway at 3 a.m.*, *Tropical Cyclones*, *The Beacons Are Lit* | `editorial_story(mode="dark"|"light")` + `style_glow(color=..., rings=3, blend_mode="screen"|"addition")` + `normalize_tracks_to_origin` + `add_layout_map(clip_circle=True, rotation=...)` |
| **Proportional Ink Circles & Missing-Data Piles** | *AI Is the New Black*, *Meteorites: lat, lon = NULL* | Dense micro-dots (`style_single(size=0.4, opacity=0.25)`) + `style_proportional(field=..., exponent=0.57)` + `add_layout_chart_svg(kind="bars"|"dot_pile")` |
| **Curved Flow Networks & Barcode/Spiral Margins** | *Ukraine's Grain Corridor*, *The Invisible Reach*, *Too high to smell* | `create_flow_lines(flows=...)` → `style_proportional` or `style_glow` + `add_layout_chart_svg(kind="profile"|"barcode_fan")` |
| **Chronological Faults, Storm Timelines & Track Ribbons** | *The Fault Walking Toward Istanbul*, *Rain Has Favorites*, *Enduro Loop* | `style_rule_based` + `create_track_ribbons(mode="perpendicular_bars"|"offset_laps")` + `add_layout_chart_svg(kind="timeline"|"profile")` |
| **Predator-Prey / Cyclical Radial Glyphs** | *The Lynx Follows* | Regional map + `create_radial_glyphs(regions=...)` + `add_layout_chart_svg(kind="radial_cycle", data=[{label, outer, inner}, ...])` |
| **Coastal Hazard + Ripples + Detail Valley Inset** | *Tsunami Monuments of Northeast Japan*, *Florida Sandcastles* | `create_coastal_ripples(land_layer=...)` + `editorial_story(mode="light"|"ocean")` + `add_layout_inset_map(show_overview=True)` + `add_layout_leader_callout` |


