# QGIS Copilot — 31 Editorial, Projection & 3D Cartography Samples (`v1.2.0`)

A curated gallery of **31 static publication-grade maps** generated inside QGIS using **QGIS Copilot v1.2.0** (**101 MCP tools**, **64 GIS domain skills**), demonstrating custom world projections, curved graticule grids, seamless archival relief, 2D/3D hex mosaics, oblique 3D terrain panoramas, braided flow ropes, radial cycle glyphs, and multi-zone editorial print layouts.

These style studies are inspired by the static cartographic portfolio on [`oguzhankose.com`](https://oguzhankose.com/) (skipping the 2 animated/interactive WebGL works). Every map uses **only original QGIS Copilot renders** paired with authentic open geospatial datasets — **no third-party reference images are included in this repository**.

---

## AI CLI & Models Used

All 31 samples were designed, scripted, rendered, visually audited, and refined inside a single orchestrated workflow using **Google Antigravity (`agy`)**:

| Role | CLI / Harness | Model Name (ID) | Used On |
| :--- | :--- | :--- | :--- |
| **Planning & Cartographic Orchestration** | Google Antigravity (`agy`) | `Orchestrator (Neon)` (`gemini-pro-orchestrator-neon`) & `Gemini Neon (Medium)` (`gemini-4-neon-medium`) | All 31 maps (architecture, tool design, visual QA) |
| **Execution Worker** | Google Antigravity (`agy`) | `gemini-flash-worker-agy` | All 31 maps (scripting, rendering, layout polish) |
| **Custom Illustrations Subagent** | Google Antigravity (`agy`) `image-generator` | **Nano Banana** (Gemini image generation) | Maps `07`, `14`, `17`, `20`, `22`, `30` (6 custom artwork/inset assets) |

*(3 brief turn-level planning checks also involved `claude-sonnet-5-5-medium` earlier in the session; the primary orchestration/execution pipeline used the models above.)*

---

## Honest Data & Illustrative Asset Disclosure

QGIS Copilot enforces a strict **Zero Data Fabrication** policy. All real-world geographic layers come from open public sources (Natural Earth 10m/50m/110m, Macrostrat Carto XYZ 512 px, AWS Terrarium Elevation & Bathymetry Tiles, Copernicus DEM GLO-30m/90m, WorldPop 2000/2020, NOAA ERSST v5, NOAA IBTrACS v04r01, NASA Meteoritical Bulletin & JPL CNEOS, GBIF `taxonKey=774`, Open-Meteo ERA5 Historical Archive, OpenStreetMap Overpass, and Overture Maps Foundation).

**Illustrative Generated Artwork (`image-generator` / Nano Banana — NOT satellite photos or survey scans):**
- `07_anglerfish.jpg`: Graphite scientific engraving of a Black Seadevil (*Melanocetus johnsonii*) with SVG concentric lure glow.
- `14_tsunami_japan.jpg`: Japanese ink-and-wash Grey Heron illustration placed beside the Tohoku coastline.
- `17_fault_istanbul.jpg`: Matte coral-red 3D coiled tectonic fault ribbon diagram (`"3D coil diagram"`).
- `20_atlantic_opening.jpg`: Four rounded cutaway legend cards (axial troughs, exposed seafloor, underside of sea, sea surface).
- `22_pine_empire.jpg`: Flat Scots pine silhouette accompanying the `"this sheet"` human scale figure.
- `30_too_high_smell.jpg`: Illustrative Afar / Red Sea eruption plume inset (`"illustrative MODIS-style inset"` — not a real MODIS scene).

**Private / Proprietary Source Data Intentionally Omitted (Demonstrated via Honest Open Proxies):**
- `13_aladaglar.jpg`: Private PhD geomorphological shapefiles omitted; toothed ridges derived from Copernicus DEM GLO-30m `≥3,000 m` contours.
- `22_pine_empire.jpg`: 1:1 pine bark photogrammetry scan omitted; substituted with a vertical Copernicus DEM GLO-30m terrain slice.
- `23_florida_sandcastles.jpg`: Blender toy-house photo-composite omitted; built from real Overture Maps POI density extruded into 2.8 km hex mounds.
- `25_enduro_loop.jpg`: Personal GPX heart-rate/speed telemetry omitted; speed rings & offset laps demonstrated on real OSM Belgrad Forest trails + Copernicus DEM.
- `26_ai_new_black.jpg`: Private Epoch AI & RRC 338k well dumps omitted; uses published TX AI hub capacities + 4,000 real OSM oil/gas wells.
- `29_grain_corridor.jpg`: Private UN 1,004-voyage AIS logs omitted; schematic braided corridor geometry demonstrates `create_tapered_tracks(mode="braided_rope")`.
- `30_too_high_smell.jpg`: Raw Sentinel-5P TROPOMI NetCDF omitted; schematic plume & odor-threshold bands over orthographic Natural Earth relief.
- `31_fukushima_reach.jpg`: Raw NOAA HYSPLIT / HYCOM dispersion grids omitted; illustrative airborne paths & 120 curling drift filaments in Pacific Albers Equal-Area.

---

## Batch 1 — World Projections & Global Thematic (01–08)

### 01. The Physical World — Equal Earth (`EPSG:8857`)
<a href="images/01_equal_earth.jpg"><img src="images/01_equal_earth.jpg" alt="01 Equal Earth" width="460"/></a>

- **Prompt:** `"Create a clean Equal Earth world physical relief map (EPSG:8857) centered on the prime meridian with Natural Earth 50m shaded relief, ETOPO bathymetry, subtle graticules, minimal serif title, and data attribution."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `set_project_crs`, `render_3d_relief_raster`, `style_raster`, `add_layout_map` · Natural Earth 50m + NOAA ETOPO

### 02. The Physical World — Pacific-Centered 150°E (`EPSG:8859`)
<a href="images/02_pacific_150e.jpg"><img src="images/02_pacific_150e.jpg" alt="02 Pacific 150E" width="460"/></a>

- **Prompt:** `"Create a Pacific-centered Equal Earth physical relief world map (EPSG:8859, central meridian 150°E) showing unbroken Pacific bathymetry, clean serif typography, and minimal framing."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `set_project_crs`, `render_3d_relief_raster`, `add_layout_map` · Natural Earth 50m + NOAA ETOPO

### 03. World Physical Relief 150°E — Bare Plate
<a href="images/03_world_150e_bare.jpg"><img src="images/03_world_150e_bare.jpg" alt="03 World 150E Bare" width="460"/></a>

- **Prompt:** `"Export a borderless, label-free Pacific-centered Equal Earth (150°E) physical world relief plate suitable for wall print or book spread."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `set_project_crs`, `render_3d_relief_raster`, `create_blank_layout` · Natural Earth 50m + NOAA ETOPO

### 04. AuthaGraph-Style Polyhedral World (Approximation)
<a href="images/04_authagraph.jpg"><img src="images/04_authagraph.jpg" alt="04 AuthaGraph Approximation" width="460"/></a>

- **Prompt:** `"Build an AuthaGraph-style rectangular polyhedral world relief map approximation using forward-splatting, white oceans, and a soft floating drop shadow."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `reproject_custom_projection`, `style_figure_ground_mask` · Natural Earth 50m + NOAA ETOPO

### 05. El Niño, November 2023 — Spilhaus Curved Vector Grid
<a href="images/05_elnino_spilhaus.jpg"><img src="images/05_elnino_spilhaus.jpg" alt="05 El Nino Spilhaus" width="380"/></a>

- **Prompt:** `"Create an ocean-centric Spilhaus (ESRI:54099) El Niño SST anomaly map using a TRUE curved 1.5° × 1.5° polygon grid (not a smooth raster), merged polar cells beyond 70°, sea-ice ring, Equator line, Niño-3.4 box, right-side editorial narrative, and a soft-scrimmed discrete legend with 2,000 km scale bar."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_projected_graticule_grid`, `add_layout_colorbar_svg`, `add_layout_custom_svg(scale_bar_editorial)` · NOAA ERSST v5 + Natural Earth 50m

### 06. Meteorites (`lat, lon = NULL`) — 3-Lobe Miller Peel
<a href="images/06_meteorites_null.jpg"><img src="images/06_meteorites_null.jpg" alt="06 Meteorites NULL" width="380"/></a>

- **Prompt:** `"Design an editorial meteorite and fireball map on a 3-lobe Miller orange-peel projection (cuts at 170°W, 25°W, 100°E) with 4° binned blue circles, crimson fireball flight tails, hollow outlined NULL typography, red threads draining into 3 triangular dot piles below the cracks, 2,000 km scale bar, and a 2-column legend + essay footer."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `reproject_custom_projection(miller_peel_3lobe)`, `style_proportional`, `add_layout_chart_svg(dot_pile)`, `add_layout_custom_svg(editorial_legend_card)` · NASA Meteoritical Bulletin CSV + JPL CNEOS API

### 07. Lamps Below the Ocean's Last Light — Deep-Sea Anglerfish
<a href="images/07_anglerfish.jpg"><img src="images/07_anglerfish.jpg" alt="07 Anglerfish Glow" width="380"/></a>

- **Prompt:** `"Map 6,000 deep-sea anglerfish records (GBIF Lophiiformes) as pinpoint bioluminescent starlight dots on an ocean-centric Spilhaus map with sunlit hillshaded taupe continents, ocean clarity gradient, dark-teal serif title over Eurasia, a scientific Black Seadevil engraving with glowing lure halo, and subtle translucent scrims for the narrative and bottom-left legend."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy` + **Nano Banana (`image-generator`)**
- **Key Tools & Data:** `style_glow`, `add_layout_illustration(remove_bg="white")`, `add_layout_custom_svg(editorial_legend_card)` · GBIF `taxonKey=774` (6,000 records) + NOAA ETOPO

### 08. Tropical Cyclones Bend Away from the Equator
<a href="images/08_cyclones.jpg"><img src="images/08_cyclones.jpg" alt="08 Tropical Cyclones" width="380"/></a>

- **Prompt:** `"Create a dark-teal editorial cyclone atlas with a vertically rotated central world map (Equator vertical), dashed 23.4°N/S Tropics lines, progressive motion-fade IBTrACS tracks, two origin-aligned circular hemisphere magnifier roses with bold white median recurving arrows, gold KPI stats (73%, 1,600 km), Coriolis explanation, and structured 5-row legend."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_tapered_tracks(mode="motion_fade")`, `normalize_tracks_to_origin`, `add_layout_map(clip_circle=True)`, `add_layout_custom_svg(editorial_legend_card)` · NOAA IBTrACS v04r01 + Natural Earth 110m

---

## Batch 2 — Relief, Archival & Topographic (09–14)

### 09. Idaho — Natural-Colour Shaded Relief Spotlight
<a href="images/09_idaho_natural.jpg"><img src="images/09_idaho_natural.jpg" alt="09 Idaho Natural" width="380"/></a>

- **Prompt:** `"Create a minimalist archival shaded-relief portrait of Idaho using Copernicus DEM, deep forest-green hypsometric tinting, inverted spotlight masking to fade surrounding states, and subtle lat-lon graticules."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `render_3d_relief_raster`, `style_figure_ground_mask` · Copernicus DEM + Natural Earth US States

### 10. Geological Map of Texas — 1916 Archival Lithograph Style
<a href="images/10_texas_1916.jpg"><img src="images/10_texas_1916.jpg" alt="10 Texas 1916" width="460"/></a>

- **Prompt:** `"Compose a 1916 University of Texas archival geological plate using seamless 512 px Macrostrat Carto tiles draped over NOAA ETOPO hillshaded relief inside a spotlight mask and double neatline, paired with a compact 2-column stratigraphic explanation column, centered serif title, NOTE paragraph, and circular 1916 archival seal."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `render_3d_relief_raster`, `style_figure_ground_mask`, `add_layout_custom_svg(stratigraphic_column, archival_crest)` · Macrostrat Carto XYZ (25 tiles, 512 px) + NOAA ETOPO

### 11. The Geological Structure — 1855 Archival World Plate
<a href="images/11_geology_1855.jpg"><img src="images/11_geology_1855.jpg" alt="11 Geology 1855" width="460"/></a>

- **Prompt:** `"Build an 1855 archival global geological plate with land-masked Macrostrat 512 px tiles over sepia bathymetric hillshade, dual true Polar Azimuthal Equidistant insets (ESRI:102016 Arctic & ESRI:102019 Antarctic), 9-era discrete geological colorbar, and a comparative mountain chain elevation profile along the bottom."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `add_layout_map(map_crs="ESRI:102016"/"ESRI:102019", clip_circle=True)`, `add_layout_colorbar_svg`, `add_layout_chart_svg(profile)` · Macrostrat Carto XYZ (48 tiles, land-masked) + NOAA ETOPO

### 12. Nemrut Caldera — 3D Oblique Panorama
<a href="images/12_nemrut_caldera.jpg"><img src="images/12_nemrut_caldera.jpg" alt="12 Nemrut Caldera" width="380"/></a>

- **Prompt:** `"Render a full-bleed 3D oblique NW panorama of Nemrut Caldera and Lake Van from Copernicus DEM GLO-30m with desert-to-emerald palette, giant airy serif title, white transect line, regional locator inset, frosted elevation profile, and summit/lake elevations table."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `render_3d_perspective_scene(full_bleed=True)`, `add_layout_chart_svg(profile)` · Copernicus DEM GLO-30m

### 13. Aladağlar Mountains — 3-Panel Geomorphological Journal Figure
<a href="images/13_aladaglar.jpg"><img src="images/13_aladaglar.jpg" alt="13 Aladaglar 3-Panel" width="380"/></a>

- **Prompt:** `"Create a 3-panel geomorphological journal figure (a: Eastern Mediterranean, b: Türkiye overview box, c: main Copernicus DEM GLO-30m relief) with DEM-derived toothed ridge contours (>=3,000 m), peak labels (Demirkazık, Kızılkaya, Emler, Yedigöller Plateau), frosted legend, elevation ramp, scale bar, and honest note disclosing omitted PhD shapefiles."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `style_rule_based(marker_line)`, `add_layout_map(overview_of)`, `add_layout_symbol_key`, `add_layout_colorbar_svg` · Copernicus DEM GLO-30m

### 14. Tsunami Monuments of Northeast Japan — 3D Oblique + Heron
<a href="images/14_tsunami_japan.jpg"><img src="images/14_tsunami_japan.jpg" alt="14 Tsunami Japan" width="380"/></a>

- **Prompt:** `"Render a full-bleed 3D oblique Tohoku & Hokkaido panorama (ocean clamped >=0 m) with red upright warning-stone monoliths, 10-min tsunami isochrones from the 2011 M9.0 epicenter, Japanese inscription subtitle, curved Aneyoshi Stone callout, top-right Japan view-cone inset, frosted rounded legend + oblique scale bar, bottom run-up profile, and a Japanese ink-and-wash Grey Heron illustration."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy` + **Nano Banana (`image-generator`)**
- **Key Tools & Data:** `render_3d_perspective_scene(pin_style="monolith")`, `add_layout_leader_callout(curved=True)`, `add_layout_view_cone`, `add_layout_illustration`, `add_layout_chart_svg(profile)` · AWS Terrarium DEM + GSI reference locations + Natural Earth 50m

---

## Batch 3 — 2D Hex Mosaic, 3D Scenes & Cutaways (15–23)

### 15. Twenty Years of Urbanization in Türkiye — TRUE 2D Hex Mosaic
<a href="images/15_turkiye_urban_2d.jpg"><img src="images/15_turkiye_urban_2d.jpg" alt="15 Turkiye Urban 2D" width="380"/></a>

- **Prompt:** `"Build a dual-scale 2D hexagonal mosaic urbanization poster of Türkiye (11 km national + 2.8 km Marmara zoom) using WorldPop 2000→2020 log change with mutually exclusive green (rural decline) to magenta (urban growth) hex classes, 3 KPI metrics, 6 vertical regional callouts, numbered badges 1–7, discrete chip legend, and site directory."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_hexbin_grid`, `style_rule_based`, `add_layout_leader_callout`, `add_layout_custom_svg(editorial_legend_card)` · WorldPop 1 km (2000 & 2020) + GeoBoundaries TUR

### 16. Antalya 1975–2025 Style — 3D Micro-Hex Columns on DEM
<a href="images/16_antalya_urban_3d.jpg"><img src="images/16_antalya_urban_3d.jpg" alt="16 Antalya 3D DEM" width="380"/></a>

- **Prompt:** `"Render an oblique 3D perspective map of Antalya's coastline with 2 km urban (magenta) and rural (green) extruded hex columns seated directly on Copernicus DEM terrain, real Lakes Eğirdir & Beyşehir, top-right Türkiye view-cone inset, KPI summary lines, and leader callouts."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `render_3d_perspective_scene(mode="columns", base_dem_layer=...)`, `add_layout_view_cone` · Copernicus DEM + WorldPop (2000 & 2020) + OSM Lakes

### 17. The Fault Walking Toward Istanbul — 3D Block + Coral Coil
<a href="images/17_fault_istanbul.jpg"><img src="images/17_fault_istanbul.jpg" alt="17 Fault Istanbul 3D" width="460"/></a>

- **Prompt:** `"Create a landscape 3D terrain block diagram of the Sea of Marmara and western North Anatolian Fault with draped bathymetry texture, red fault strands, vertical lollipop rupture pins (1509–1999), curved Marmara Seismic Gap and strand callouts, GPS wavy motion arrow SVG, plate context inset, and a 3D coral-red coiled fault ribbon illustration beside the east block edge."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy` + **Nano Banana (`image-generator`)**
- **Key Tools & Data:** `render_3d_perspective_scene(pin_style="lollipop", texture_layer=...)`, `add_layout_leader_callout(curved=True, arrow=True)`, `add_layout_illustration` · AWS Terrarium DEM (wide Marmara) + published NAF rupture sequence

### 18. The Beacons Are Lit — Twilight 3D Anatolia
<a href="images/18_beacons_lit.jpg"><img src="images/18_beacons_lit.jpg" alt="18 Beacons Are Lit" width="380"/></a>

- **Prompt:** `"Render a dramatic midnight-indigo twilight 3D panorama of Anatolia showing the 9th-century Byzantine fire-beacon relay chain from Loulon to Constantinople using glowing flame pins, warm terrain light pools, white sightline path, frontier boundary, tracked BYZANTIUM / ABBASID CALIPHATE labels, relay inset, and transparent bottom-left legend."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `render_3d_perspective_scene(lighting_preset="twilight", pin_style="flame", full_bleed=True)`, `add_layout_custom_svg(editorial_legend_card)` · AWS Terrarium wide Anatolia DEM

### 19. The Sea That Already Drained — 2D Messinian Bathymetry
<a href="images/19_sea_drained.jpg"><img src="images/19_sea_drained.jpg" alt="19 Sea Drained" width="460"/></a>

- **Prompt:** `"Create a full-bleed 2D multi-directional shaded-relief map of the drained Mediterranean Sea (Messinian Salinity Crisis) using high-res AWS Terrarium bathymetry with turquoise residual brine lakes, paleoriver canyons, dashed A–B / B–D / E–F transect lines, frosted parchment title card over the Alps, and 3 frosted cross-section elevation profiles."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `render_3d_relief_raster`, `add_layout_chart_svg(profile)`, `add_layout_custom_svg(editorial_legend_card)` · AWS Terrarium bathymetry/DEM (z=5, 15 tiles)

### 20. Where the Atlantic Is Still Opening — 3D Peel + 4 Cutaway Cards
<a href="images/20_atlantic_opening.jpg"><img src="images/20_atlantic_opening.jpg" alt="20 Atlantic Opening" width="380"/></a>

- **Prompt:** `"Render a full-bleed 3D abyssal North Atlantic scene with softened ocean-peel water flanks parted along the glowing PB2002 Mid-Atlantic Ridge, horizon tick-leader labels (Greenland, Iceland, Azores, Europe, Newfoundland), top-right locator inset, and a 4-card rounded cutaway legend strip explaining axial troughs, seafloor, water underside, and sea surface."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy` + **Nano Banana (`image-generator`)**
- **Key Tools & Data:** `render_3d_perspective_scene(ocean_peel_flanks=True)`, `add_layout_illustration(crop_norm, corner_radius_px=24)`, `add_layout_leader_callout` · NOAA ETOPO + PB2002 Plate Boundaries

### 21. Rainfall over Istanbul — Paired 3D Hex & Drainage Basins
<a href="images/21_istanbul_rain.jpg"><img src="images/21_istanbul_rain.jpg" alt="21 Istanbul Rain 3D" width="380"/></a>

- **Prompt:** `"Pair two studio-white 3D models at matching camera heading (-14°): top shows 1.5 km extruded blue Open-Meteo 48h flash-flood hex columns on Istanbul DEM with a 26 mm leader callout and tilted north arrow; bottom shows a floating sculpted peninsula draped with topographic drainage basins and crimson divide line; add a clean 4-column editorial footer with column scale, methodology, basin key, and view-cone inset."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_hexbin_grid`, `render_3d_perspective_scene(bg_mode="studio_white", texture_layer=...)`, `add_layout_proportional_legend_svg`, `add_layout_view_cone` · Open-Meteo ERA5 (5–6 Sep 2023) + Copernicus DEM GLO-30m

### 22. The Pine Empire — Museum Plate + Silhouette Scale
<a href="images/22_pine_empire.jpg"><img src="images/22_pine_empire.jpg" alt="22 Pine Empire" width="380"/></a>

- **Prompt:** `"Design a Borges-inspired archival vertical plate framed by dashed neighboring sheet guides ('THE SHEET ABOVE/BELOW', 'AROUND THE TRUNK'), ochre-to-umber terrain relief proxy with cyan contours, borderless legend, translucent Scots pine silhouette behind a human-to-tree 'this sheet' scale figure SVG, and an honest proxy attribution note."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy` + **Nano Banana (`image-generator`)**
- **Key Tools & Data:** `render_3d_relief_raster`, `add_layout_illustration(remove_bg="white", opacity=0.22)`, `add_layout_custom_svg` · Copernicus DEM GLO-30m (honest proxy for 1:1 bark photogrammetry)

### 23. Florida Sandcastles — Coastal 3D Hex Mounds
<a href="images/23_florida_sandcastles.jpg"><img src="images/23_florida_sandcastles.jpg" alt="23 Florida Sandcastles" width="380"/></a>

- **Prompt:** `"Create a serene slate-blue 3D coastal isometric scene along SE Florida (Miami, Fort Lauderdale, West Palm Beach, Port St. Lucie) displaying real Overture Maps POI density as sculpted sand-colored 2.8 km hex mounds with a crisp Florida locator inset and minimal house-icon legend."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_hexbin_grid`, `render_3d_perspective_scene(mode="columns")` · Overture Maps Foundation POIs (honest stylized substitute for Blender toy-house composite)

---

## Batch 4 — Data Storytelling & Custom Layouts (24–31)

### 24. Rain Has Favorites — CONUS Storm Days + Weekly Area Chart
<a href="images/24_rain_favorites.jpg"><img src="images/24_rain_favorites.jpg" alt="24 Rain Favorites" width="380"/></a>

- **Prompt:** `"Map 2024 heavy-rain days (>=10 mm) across the contiguous US in USA Albers Equal Area with a coral '0 days' class and muted watercolor blue ramp, inline city day counts (Seattle, Las Vegas, Denver, Dallas, Chicago, Pittsburgh, New York, Miami), discrete 7-chip legend, and a Jan–Dec weekly area chart below."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `style_raster`, `add_layout_colorbar_svg`, `add_layout_chart_svg` · Open-Meteo ERA5 (144-point CONUS grid, 2024) + Natural Earth US States

### 25. Four Laps of a 5 km Enduro Loop — Radial Speed & HR Rings
<a href="images/25_enduro_loop.jpg"><img src="images/25_enduro_loop.jpg" alt="25 Enduro Loop" width="380"/></a>

- **Prompt:** `"Visualize a 5 km Belgrad Forest loop over faint DEM contours and OSM trails using concentric dashed 10–50 km/h speed rings, 4 wavy green lap curves, outer radial blush→oxblood heart-rate bars, corner registration crosses, 500 m scale bar, 4 radial callouts, and a framed right-hand 3-section legend card with Istanbul locator inset and honest GPX note."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_track_ribbons(mode="enduro_rings")`, `add_layout_leader_callout`, `add_layout_custom_svg(editorial_legend_card, scale_bar_editorial)` · OSM Overpass trails + Copernicus DEM GLO-30m

### 26. AI Is the New Black — Texas Data Centers vs Oil Stipple
<a href="images/26_ai_new_black.jpg"><img src="images/26_ai_new_black.jpg" alt="26 AI New Black" width="380"/></a>

- **Prompt:** `"Map major Texas AI/hyperscale data-center clusters as Flannery-scaled black circles (exponent 0.57) over 4,000 real OSM oil/gas wells and masked grayscale relief, paired with a top-left nested-circle load scale, US locator inset, curved Abilene callout arrow, 200 km scale bar, and an ERCOT peak vs large-load requests bar chart (91.1 GW vs 474.7 GW)."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `style_figure_ground_mask`, `style_proportional(exponent=0.57)`, `add_layout_proportional_legend_svg(nested_circles)`, `add_layout_chart_svg(bars)`, `add_layout_leader_callout(curved=True, arrow=True)` · OSM Overpass (4,000 oil/gas wells) + Natural Earth + NOAA ETOPO

### 27. The Lynx Follows — Smooth Radial Cycle Clocks + Key SVG
<a href="images/27_lynx_follows.jpg"><img src="images/27_lynx_follows.jpg" alt="27 Lynx Follows" width="380"/></a>

- **Prompt:** `"Create a Canada Lambert (EPSG:3978) sea-glass poster plotting 6 regional Elton & Nicholson (1942) 10-year lynx/hare cycle rings as smooth teardrop bands draped above a pale sage Boreal Forest polygon, paired with a bespoke top-right key clock SVG featuring Canada lynx and Snowshoe hare silhouettes (ticks 0–8), sea labels, 7-line transparent legend, and tilted 500 km scale bar."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_radial_glyphs(style="smooth_band")`, `add_layout_custom_svg(key_ring_clock, scale_bar_editorial)` · Natural Earth 50m + Elton & Nicholson (1942) cycle pattern

### 28. Broadway at 3 a.m. — Rotated Swiss-Gray Manhattan
<a href="images/28_broadway_3am.jpg"><img src="images/28_broadway_3am.jpg" alt="28 Broadway 3am" width="380"/></a>

- **Prompt:** `"Design a Swiss-gray Manhattan map rotated +29° so Broadway slices cleanly diagonally from bottom-left to top-right, highlighting 802 late-night venues with red 5-minute walking glow halos, double editorial header rule, neighborhood labels, clean tilted north arrow SVG, and a tight frosted legend card nesting a 1 km scale bar."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `add_layout_map(rotation=29.0)`, `style_glow`, `add_layout_custom_svg(editorial_legend_card, scale_bar_editorial)` · Overture Maps Foundation (buildings, roads, places)

### 29. Ukraine's Grain Corridor — Braided Shipping Rope + Barcode
<a href="images/29_grain_corridor.jpg"><img src="images/29_grain_corridor.jpg" alt="29 Grain Corridor" width="380"/></a>

- **Prompt:** `"Compose a vertical data-storytelling map of the Black Sea–Bosphorus–Marmara strait using a 280-strand braided Catmull-Rom rope twisting tightly through the 700 m Bosphorus and fanning across Marmara, paired with a top-right barcode departure histogram with scrimmed timeline strip, leader callouts (767 voyages, 700 m), frosted wait-time legend, bottom Wait Spiral SVG, Black Sea locator inset, and 20 km scale bar."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `create_tapered_tracks(mode="braided_rope")`, `add_layout_chart_svg(barcode_fan)`, `add_layout_custom_svg(editorial_legend_card, scale_bar_editorial)` · Natural Earth 50m (schematic corridor; private UN AIS omitted)

### 30. Too High to Smell — Orthographic SO₂ Plume + MODIS-Style Inset
<a href="images/30_too_high_smell.jpg"><img src="images/30_too_high_smell.jpg" alt="30 Too High to Smell" width="380"/></a>

- **Prompt:** `"Render an orthographic globe centered at 22°N, 68°E with Natural Earth shaded relief, curved Equator and 45°N graticules, a gold-to-lime schematic SO₂ plume traveling ~10,200 km from Hayli Gubbi toward Japan with dated distance labels, a top-left illustrative MODIS-style Afar eruption inset with white curved arrow, tilted north arrow SVG, and a 1–100 DU odor-threshold legend bar."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy` + **Nano Banana (`image-generator`)**
- **Key Tools & Data:** `set_project_crs(ortho)`, `add_layout_map(clip_circle=True)`, `add_layout_illustration`, `add_layout_leader_callout(curved=True, arrow=True)`, `add_layout_custom_svg(editorial_legend_card)` · Natural Earth shaded relief (TROPOMI NetCDF omitted; inset marked illustrative)

### 31. The Invisible Reach — Pacific-Centered Albers Academic Plate
<a href="images/31_fukushima_reach.jpg"><img src="images/31_fukushima_reach.jpg" alt="31 Fukushima Reach" width="380"/></a>

- **Prompt:** `"Build an academic Pacific-centered Albers Equal-Area (+lon_0=180) plate with a rose-to-amber atmospheric fallout wash, 3 colored dated airborne paths (12, 15, 21 Mar), 120 curling teal ocean-drift filaments, clean title with zero graticule clutter, Fukushima-to-Tokyo inset with city labels and 'About the Inset' note, unbroken Pacific circular lens, open-water 1,000 km scale bar, and a structured 3-column SVG legend footer."`
- **AI Model:** Google Antigravity (`agy`) — `Orchestrator (Neon)` / `Gemini Neon (Medium)` + `gemini-flash-worker-agy`
- **Key Tools & Data:** `set_project_crs(pac_aea)`, `style_glow`, `add_layout_map(clip_circle=True)`, `add_layout_custom_svg(editorial_legend_card, scale_bar_editorial)` · Natural Earth 50m (HYSPLIT/HYCOM grids omitted; illustrative dispersion classes)
