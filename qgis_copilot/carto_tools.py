"""Publication-grade cartography & terrain analysis tools.

Provides:
- `raster_class_stats`: exact pixel counts, area (km²), and percentage share per class break
  (for editorial swatch tables and proportional stacked bars).
- `style_rule_based`: multi-tier rule-based vector styling (dual-tier contours, ticked/toothed
  tectonic/geomorphological lines, cased roads, hatched geological fills).
- `style_figure_ground_mask`: inverted-polygon spotlight masking with soft exterior wash and
  lifted drop shadow (Oguzhan Kose / editorial relief isolation style).

Registered into tools.TOOLS on import.
"""
import math

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.core import (
    Qgis, QgsProject, QgsRectangle, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsRasterLayer, QgsVectorLayer, QgsGeometry, QgsSymbol, QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol,
    QgsSimpleFillSymbolLayer, QgsSimpleLineSymbolLayer, QgsSimpleMarkerSymbolLayer,
    QgsLinePatternFillSymbolLayer, QgsMarkerLineSymbolLayer, QgsRuleBasedRenderer,
    QgsSingleSymbolRenderer, QgsInvertedPolygonRenderer,
    QgsEffectStack, QgsDropShadowEffect, QgsDrawSourceEffect,
)

from .tools import tool, S, LOGGER, _layer, _iface, _safe_transform_extent, _is_valid_extent


_BLEND_MODE_NAMES = {
    "normal": "SourceOver",
    "source_over": "SourceOver",
    "multiply": "Multiply",
    "screen": "Screen",
    "overlay": "Overlay",
    "soft_light": "SoftLight",
    "hard_light": "HardLight",
    "darken": "Darken",
    "lighten": "Lighten",
    "color_burn": "ColorBurn",
    "color_dodge": "ColorDodge",
    "difference": "Difference",
    "addition": "Plus",
}


def resolve_blend_mode(name):
    """Return QPainter.CompositionMode for a friendly blend mode name (Qt5 & Qt6 safe)."""
    if not name:
        return None
    key = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    suffix = _BLEND_MODE_NAMES.get(key)
    if not suffix:
        raise ValueError(
            f"Unknown blend_mode {name!r}. Valid options: {', '.join(sorted(_BLEND_MODE_NAMES))}"
        )
    enum_cls = getattr(QPainter, "CompositionMode", None)
    if enum_cls is not None:
        val = getattr(enum_cls, f"CompositionMode_{suffix}", None)
        if val is not None:
            return val
    val = getattr(QPainter, f"CompositionMode_{suffix}", None)
    if val is not None:
        return val
    raise ValueError(f"QPainter composition mode '{suffix}' unavailable in this Qt build")


def _pen_style(name):
    ps = getattr(Qt, "PenStyle", Qt)
    mapping = {
        "solid": getattr(ps, "SolidLine", Qt.PenStyle.SolidLine if hasattr(Qt, "PenStyle") else 1),
        "dash": getattr(ps, "DashLine", Qt.PenStyle.DashLine if hasattr(Qt, "PenStyle") else 2),
        "dot": getattr(ps, "DotLine", Qt.PenStyle.DotLine if hasattr(Qt, "PenStyle") else 3),
        "dash_dot": getattr(ps, "DashDotLine", Qt.PenStyle.DashDotLine if hasattr(Qt, "PenStyle") else 4),
        "no": getattr(ps, "NoPen", Qt.PenStyle.NoPen if hasattr(Qt, "PenStyle") else 0),
    }
    return mapping.get(str(name or "solid").strip().lower(), mapping["solid"])


def _brush_style(name):
    bs = getattr(Qt, "BrushStyle", Qt)
    mapping = {
        "solid": getattr(bs, "SolidPattern", 1),
        "dense": getattr(bs, "Dense4Pattern", 5),
        "horizontal": getattr(bs, "HorPattern", 9),
        "vertical": getattr(bs, "VerPattern", 10),
        "cross": getattr(bs, "CrossPattern", 11),
        "b_diagonal": getattr(bs, "BDiagPattern", 12),
        "f_diagonal": getattr(bs, "FDiagPattern", 13),
        "diagonal_x": getattr(bs, "DiagCrossPattern", 14),
        "no": getattr(bs, "NoBrush", 0),
        "none": getattr(bs, "NoBrush", 0),
    }
    return mapping.get(str(name or "solid").strip().lower(), mapping["solid"])


def _build_rule_symbol(gtype, spec):
    """Construct a rich QgsSymbol (Line, Polygon, or Point) from a rule dict."""
    color = spec.get("color", "#333333")
    opacity = float(spec.get("opacity", 1.0))

    if gtype == Qgis.GeometryType.Line:
        sym = QgsLineSymbol()
        sym.deleteSymbolLayer(0)

        # Optional casing underneath main stroke
        if spec.get("casing_color"):
            c_layer = QgsSimpleLineSymbolLayer(
                QColor(spec["casing_color"]),
                float(spec.get("casing_width", float(spec.get("width", 0.5)) + 0.45)),
            )
            c_layer.setPenCapStyle(Qt.PenCapStyle.RoundCap)
            c_layer.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
            sym.appendSymbolLayer(c_layer)

        # Primary stroke
        width = float(spec.get("width", 0.35))
        if width > 0 and str(spec.get("dash_pattern", "solid")).lower() != "no":
            sl = QgsSimpleLineSymbolLayer(QColor(color), width)
            sl.setPenStyle(_pen_style(spec.get("dash_pattern", "solid")))
            sl.setPenCapStyle(Qt.PenCapStyle.RoundCap)
            sl.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
            sym.appendSymbolLayer(sl)

        # Optional marker line (ticks, teeth for thrust faults / moraines / scarps)
        ml_spec = spec.get("marker_line")
        if isinstance(ml_spec, dict):
            ml = QgsMarkerLineSymbolLayer(
                bool(ml_spec.get("rotate", True)),
                float(ml_spec.get("interval", 4.0)),
            )
            mk_props = {
                "name": str(ml_spec.get("shape", "triangle")),
                "color": QColor(ml_spec.get("color", color)).name(),
                "outline_color": QColor(ml_spec.get("outline_color", ml_spec.get("color", color))).name(),
                "outline_width": str(ml_spec.get("outline_width", 0.1)),
                "size": str(ml_spec.get("size", 1.8)),
            }
            sub_mk = QgsMarkerSymbol.createSimple(mk_props)
            if "angle" in ml_spec:
                sub_mk.setAngle(float(ml_spec["angle"]))
            ml.setSubSymbol(sub_mk)
            if "offset" in ml_spec:
                ml.setOffset(float(ml_spec["offset"]))
            sym.appendSymbolLayer(ml)

        if sym.symbolLayerCount() == 0:
            sym.appendSymbolLayer(QgsSimpleLineSymbolLayer(QColor(color), 0.3))
        sym.setOpacity(opacity)
        return sym

    if gtype == Qgis.GeometryType.Polygon:
        sym = QgsFillSymbol()
        sym.deleteSymbolLayer(0)

        fill_style = str(spec.get("pattern", "solid")).strip().lower()
        outline_color = spec.get("outline_color")
        outline_width = float(spec.get("outline_width", 0.25 if outline_color else 0.0))

        base_fill = QgsSimpleFillSymbolLayer(
            QColor(color) if fill_style != "none" else QColor(0, 0, 0, 0),
            _brush_style(fill_style),
            QColor(outline_color) if outline_color else QColor(0, 0, 0, 0),
            _pen_style("solid" if (outline_color and outline_width > 0) else "no"),
            outline_width,
        )
        sym.appendSymbolLayer(base_fill)

        # Optional custom vector hatching overlay (geological / geomorphological units)
        if spec.get("hatch_color") or spec.get("hatch_distance"):
            hatch = QgsLinePatternFillSymbolLayer()
            hatch.setLineAngle(float(spec.get("hatch_angle", 45.0)))
            hatch.setDistance(float(spec.get("hatch_distance", 2.5)))
            hatch.setColor(QColor(spec.get("hatch_color", color)))
            hatch.setLineWidth(float(spec.get("hatch_width", 0.2)))
            sym.appendSymbolLayer(hatch)

        sym.setOpacity(opacity)
        return sym

    # Point geometry
    mk_props = {
        "name": str(spec.get("shape", "circle")),
        "color": QColor(color).name(),
        "outline_color": QColor(spec.get("outline_color", "#ffffff")).name(),
        "outline_width": str(spec.get("outline_width", 0.3)),
        "size": str(spec.get("size", 3.0)),
    }
    sym = QgsMarkerSymbol.createSimple(mk_props)
    sym.setOpacity(opacity)
    return sym


@tool(
    "Compute exact raster pixel counts, area (km²), and percentage share per class interval "
    "(e.g., slope classes [0, 8, 15, 25, 45, 999]). Optionally clip calculation to a bbox or extent layer. "
    "Use these authentic computed percentages in editorial swatch tables and proportional stacked bars.",
    {
        "layer": S("string", "raster layer name or id"),
        "breaks": S(
            "array",
            "ascending class break boundaries, e.g. [0, 8, 15, 25, 45, 1000] for 5 classes",
            items={"type": "number"},
        ),
        "labels": S("array", "optional class labels (len = len(breaks) - 1)", items={"type": "string"}),
        "band": S("integer", "1-based band index, default 1"),
        "bbox": S("array", "optional [xmin, ymin, xmax, ymax] clip extent", items={"type": "number"}),
        "bbox_crs": S("string", "CRS of bbox (default: project CRS, or EPSG:4326 if lon/lat)"),
        "extent_layer": S("string", "optional layer whose extent defines the analysis window"),
        "max_pixels": S("integer", "sampling cap for huge rasters (default 2000000)"),
    },
)
def raster_class_stats(
    layer,
    breaks,
    labels=None,
    band=1,
    bbox=None,
    bbox_crs=None,
    extent_layer=None,
    max_pixels=2000000,
):
    lyr = _layer(layer)
    if not isinstance(lyr, QgsRasterLayer):
        raise ValueError(f"Layer '{lyr.name()}' is not a raster layer.")
    if not breaks or len(breaks) < 2:
        raise ValueError("breaks must be a list of at least 2 ascending numeric bounds, e.g. [0, 8, 15, 25, 45, 999].")

    bounds = [float(b) for b in breaks]
    n_classes = len(bounds) - 1
    if labels and len(labels) == n_classes:
        cls_labels = [str(x) for x in labels]
    else:
        cls_labels = [
            f"{bounds[i]:g} - {bounds[i + 1]:g}" if i < n_classes - 1 else f"> {bounds[i]:g}"
            for i in range(n_classes)
        ]

    dp = lyr.dataProvider()
    lyr_ext = lyr.extent()
    p = QgsProject.instance()

    # Resolve analysis extent in layer CRS
    target_ext = QgsRectangle(lyr_ext)
    if bbox:
        b = QgsRectangle(*[float(v) for v in bbox])
        src_crs = QgsCoordinateReferenceSystem(bbox_crs) if bbox_crs else p.crs()
        if (
            not bbox_crs
            and not lyr.crs().isGeographic()
            and abs(b.xMinimum()) <= 180.0
            and abs(b.xMaximum()) <= 180.0
            and abs(b.yMinimum()) <= 90.0
            and abs(b.yMaximum()) <= 90.0
        ):
            src_crs = QgsCoordinateReferenceSystem("EPSG:4326")
        tr_ext = _safe_transform_extent(b, src_crs, lyr.crs(), p)
        if _is_valid_extent(tr_ext):
            target_ext = lyr_ext.intersect(tr_ext)
    elif extent_layer:
        el = _layer(extent_layer)
        tr_ext = _safe_transform_extent(el.extent(), el.crs(), lyr.crs(), p)
        if _is_valid_extent(tr_ext):
            target_ext = lyr_ext.intersect(tr_ext)

    if target_ext.isEmpty():
        raise ValueError("Analysis extent does not intersect the raster layer.")

    px_x = lyr.rasterUnitsPerPixelX() or (lyr_ext.width() / max(lyr.width(), 1))
    px_y = lyr.rasterUnitsPerPixelY() or (lyr_ext.height() / max(lyr.height(), 1))
    cols = max(1, int(round(target_ext.width() / max(px_x, 1e-12))))
    rows = max(1, int(round(target_ext.height() / max(px_y, 1e-12))))

    # Downsample proportionally only if raster window exceeds max_pixels
    scale = 1.0
    if cols * rows > int(max_pixels):
        scale = math.sqrt((cols * rows) / float(max_pixels))
        cols = max(1, int(round(cols / scale)))
        rows = max(1, int(round(rows / scale)))

    block = dp.block(int(band), target_ext, cols, rows)
    counts = [0] * n_classes
    valid_total = 0

    for r_idx in range(rows):
        for c_idx in range(cols):
            if block.isNoData(r_idx, c_idx):
                continue
            v = block.value(r_idx, c_idx)
            if math.isnan(v) or math.isinf(v):
                continue
            valid_total += 1
            for i in range(n_classes):
                lo, hi = bounds[i], bounds[i + 1]
                if i == n_classes - 1:
                    if v >= lo and v <= hi:
                        counts[i] += 1
                        break
                else:
                    if v >= lo and v < hi:
                        counts[i] += 1
                        break

    # Approximate pixel area in km²
    eff_px_x = target_ext.width() / cols
    eff_px_y = target_ext.height() / rows
    if lyr.crs().isGeographic():
        mid_lat = math.radians(target_ext.center().y())
        m_x = eff_px_x * 111320.0 * max(math.cos(mid_lat), 0.01)
        m_y = eff_px_y * 110540.0
        px_area_km2 = (m_x * m_y) / 1e6
    else:
        px_area_km2 = (eff_px_x * eff_px_y) / 1e6

    total_area_km2 = round(valid_total * px_area_km2, 2)
    classes = []
    for i in range(n_classes):
        pct = round((counts[i] / valid_total) * 100.0, 1) if valid_total > 0 else 0.0
        classes.append({
            "label": cls_labels[i],
            "min": bounds[i],
            "max": bounds[i + 1],
            "pixels": counts[i],
            "area_km2": round(counts[i] * px_area_km2, 2),
            "pct": pct,
        })

    return {
        "layer": lyr.name(),
        "band": int(band),
        "sample_grid": [cols, rows],
        "valid_pixels": valid_total,
        "total_area_km2": total_area_km2,
        "classes": classes,
    }


@tool(
    "Apply multi-tier rule-based vector styling (QgsRuleBasedRenderer). Essential for dual-tier "
    "topographic contours (e.g., 100m minor + 500m index), ticked/toothed tectonic fault lines, "
    "geomorphological scarps/moraines, cased hierarchies, and hatched geological polygons.",
    {
        "layer": S("string", "vector layer name or id"),
        "rules": S(
            "array",
            "list of rule dicts: {label, filter (QGIS expression, omit for else/all), color, width, "
            "opacity, dash_pattern ('solid'|'dash'|'dot'|'dash_dot'), casing_color, casing_width, "
            "marker_line ({shape, interval, size, color, offset, angle, rotate}), outline_color, "
            "outline_width, pattern ('solid'|'diagonal_x'|'b_diagonal'|'f_diagonal'|'horizontal'|'vertical'|'no'), "
            "hatch_color, hatch_angle, hatch_distance, hatch_width, size, shape, else_rule}",
            items={"type": "object"},
        ),
    },
)
def style_rule_based(layer, rules):
    lyr = _layer(layer)
    if not isinstance(lyr, QgsVectorLayer):
        raise ValueError(f"Layer '{lyr.name()}' is not a vector layer.")
    if not rules:
        raise ValueError("rules must be a non-empty list of rule specifications.")

    gtype = lyr.geometryType()
    root_rule = QgsRuleBasedRenderer.Rule(None)
    applied = []

    for idx, spec in enumerate(rules):
        sym = _build_rule_symbol(gtype, spec)
        filt = str(spec.get("filter") or "")
        is_else = bool(spec.get("else_rule", False))
        lbl = str(spec.get("label") or f"Rule {idx + 1}")
        rule = QgsRuleBasedRenderer.Rule(sym, 0, 0, "" if is_else else filt, lbl)
        if is_else:
            rule.setIsElse(True)
        if spec.get("min_scale"):
            rule.setMinimumScale(float(spec["min_scale"]))
        if spec.get("max_scale"):
            rule.setMaximumScale(float(spec["max_scale"]))
        root_rule.appendChild(rule)
        applied.append({"label": lbl, "filter": "ELSE" if is_else else filt})

    rend = QgsRuleBasedRenderer(root_rule)
    lyr.setRenderer(rend)
    lyr.triggerRepaint()
    _iface().layerTreeView().refreshLayerSymbology(lyr.id())
    return {"layer": lyr.name(), "rules_applied": applied}


@tool(
    "Style a polygon boundary as a figure-ground spotlight mask (Oguzhan Kose / editorial relief style) "
    "using QgsInvertedPolygonRenderer. Softly washes out everything outside the boundary while keeping "
    "the focal study region crisp, with an optional boundary stroke and lifted drop shadow.",
    {
        "layer": S("string", "polygon boundary layer name or id"),
        "mask_color": S("string", "exterior wash colour, default '#f7f5ef' (warm ivory) or '#0f172a' for dark mode"),
        "mask_opacity": S("number", "exterior wash opacity 0..1, default 0.72 (lets pale relief show through)"),
        "outline_color": S("string", "crisp boundary stroke colour, default '#3a352f' (or 'none')"),
        "outline_width": S("number", "boundary stroke width mm, default 0.45"),
        "drop_shadow": S("boolean", "add subtle shadow along the cutout edge so the focal region lifts off the page, default true"),
        "shadow_color": S("string", "drop shadow colour, default '#1a1a1a'"),
        "shadow_blur": S("number", "shadow blur radius mm, default 3.5"),
        "shadow_offset": S("number", "shadow offset distance mm, default 1.2"),
        "shadow_opacity": S("number", "shadow opacity 0..1, default 0.30"),
    },
)
def style_figure_ground_mask(
    layer,
    mask_color="#f7f5ef",
    mask_opacity=0.72,
    outline_color="#3a352f",
    outline_width=0.45,
    drop_shadow=True,
    shadow_color="#1a1a1a",
    shadow_blur=3.5,
    shadow_offset=1.2,
    shadow_opacity=0.30,
):
    lyr = _layer(layer)
    if not isinstance(lyr, QgsVectorLayer) or lyr.geometryType() != Qgis.GeometryType.Polygon:
        raise ValueError(f"Layer '{lyr.name()}' must be a Polygon vector layer.")

    mc = QColor(mask_color)
    mc.setAlphaF(max(0.0, min(1.0, float(mask_opacity))))

    has_outline = bool(outline_color and str(outline_color).lower() != "none" and float(outline_width or 0) > 0)
    oc = QColor(outline_color) if has_outline else QColor(0, 0, 0, 0)

    fill_layer = QgsSimpleFillSymbolLayer(
        mc,
        _brush_style("solid"),
        oc,
        _pen_style("solid" if has_outline else "no"),
        float(outline_width or 0.0),
    )
    sym = QgsFillSymbol()
    sym.deleteSymbolLayer(0)
    sym.appendSymbolLayer(fill_layer)

    if drop_shadow:
        stack = QgsEffectStack()
        ds = QgsDropShadowEffect()
        ds.setColor(QColor(shadow_color))
        ds.setBlurLevel(float(shadow_blur))
        ds.setOffsetDistance(float(shadow_offset))
        ds.setOffsetAngle(135)  # SE shadow consistent with NW 315° lighting
        ds.setOpacity(max(0.0, min(1.0, float(shadow_opacity))))
        ds.setEnabled(True)
        src = QgsDrawSourceEffect()
        src.setEnabled(True)
        stack.appendEffect(ds)
        stack.appendEffect(src)
        stack.setEnabled(True)
        fill_layer.setPaintEffect(stack)

    sub = QgsSingleSymbolRenderer(sym)
    inv = QgsInvertedPolygonRenderer(sub)
    inv.setPreprocessingEnabled(True)
    lyr.setRenderer(inv)
    lyr.triggerRepaint()
    _iface().layerTreeView().refreshLayerSymbology(lyr.id())
    return {
        "layer": lyr.name(),
        "mask_color": mask_color,
        "mask_opacity": float(mask_opacity),
        "drop_shadow": bool(drop_shadow),
    }


# ---------------------------------------------------------------- 3D relief & perspective cartography
def _raymarch_cast_shadow(dem, cell_x, cell_y, azimuth_deg=315.0, altitude_deg=30.0, z_factor=1.5, steps=48):
    """Fast vectorized ray-marched cast shadow map (0 = deep cast shadow, 1 = sunlit)."""
    import numpy as np
    from scipy.ndimage import gaussian_filter

    h, w = dem.shape
    z = np.nan_to_num(dem.astype(np.float32), nan=float(np.nanmedian(dem))) * float(z_factor)
    az = math.radians(float(azimuth_deg))
    alt = math.radians(max(4.0, min(85.0, float(altitude_deg))))
    # Ray direction TOWARD the sun in raster (row, col) coordinates
    # North = -row, East = +col
    dx_col = math.sin(az)
    dy_row = -math.cos(az)
    tan_alt = math.tan(alt)
    step_px = max(1.0, min(h, w) / float(max(steps, 16)) * 0.45)

    occluded = np.zeros((h, w), dtype=np.float32)
    ys = np.arange(h, dtype=np.float32)
    xs = np.arange(w, dtype=np.float32)

    for k in range(1, int(steps) + 1):
        dist_px = k * step_px
        sc = np.clip(np.round(xs + dx_col * dist_px).astype(np.int32), 0, w - 1)
        sr = np.clip(np.round(ys + dy_row * dist_px).astype(np.int32), 0, h - 1)
        sampled = z[sr[:, None], sc[None, :]]
        horiz_m = math.hypot(dx_col * dist_px * cell_x, dy_row * dist_px * cell_y)
        ray_h = z + horiz_m * tan_alt
        diff = sampled - ray_h
        # Soft penumbra weight
        occluded = np.maximum(occluded, np.clip(diff / max(horiz_m * 0.08, 12.0), 0.0, 1.0))

    # Smooth penumbra slightly for Blender/Rayshader-like softness
    shadow = 1.0 - gaussian_filter(occluded, sigma=1.1)
    return np.clip(shadow, 0.0, 1.0)


def _compute_ao(dem, z_factor=1.5):
    """Multi-scale ambient occlusion / Sky-View Factor approximation (0..1)."""
    import numpy as np
    from scipy.ndimage import gaussian_filter

    z = np.nan_to_num(dem.astype(np.float32), nan=float(np.nanmedian(dem))) * float(z_factor)
    z_range = max(float(np.percentile(z, 98) - np.percentile(z, 2)), 1.0)
    ao = np.ones_like(z, dtype=np.float32)
    for sigma, weight in ((2.0, 0.22), (6.0, 0.28), (16.0, 0.25)):
        local_mean = gaussian_filter(z, sigma=sigma)
        # Concave valleys (z < local_mean) darken; convex ridges stay bright
        delta = (local_mean - z) / (z_range * 0.12)
        ao -= weight * np.clip(delta, 0.0, 1.0)
    return np.clip(ao, 0.35, 1.0)


@tool(
    "Generate a Blender/Rayshader-grade 3D shaded relief GeoTIFF with ray-marched cast shadows, "
    "multi-scale ambient occlusion (Sky-View Factor), and multi-directional Lambertian lighting from a DEM. "
    "Auto-loads into QGIS with 'multiply' blend mode so draped slope, satellite, or historical geology maps "
    "gain deep, tactile 3D relief.",
    {
        "dem_layer": S("string", "DEM raster layer name or id (projected metric CRS recommended)"),
        "output_name": S("string", "name for the generated 3D relief layer, default 'relief_3d_raytraced'"),
        "azimuth": S("number", "primary sun azimuth degrees (0=N, 315=NW), default 315"),
        "altitude": S("number", "sun elevation angle degrees (lower = longer dramatic 3D cast shadows), default 28"),
        "z_factor": S("number", "vertical exaggeration factor, default 2.0"),
        "shadow_strength": S("number", "cast shadow intensity 0..1, default 0.55"),
        "ao_strength": S("number", "ambient occlusion valley darkening 0..1, default 0.45"),
        "imhof_tint": S("boolean", "use warm sunlit highlights + cool alpine slate-blue shadows (RGB), default false (grayscale)"),
        "blend_mode": S("string", "blend mode when loaded into QGIS, default 'multiply'"),
        "opacity": S("number", "layer opacity 0..1, default 0.78"),
    },
)
def render_3d_relief_raster(
    dem_layer,
    output_name="relief_3d_raytraced",
    azimuth=315.0,
    altitude=28.0,
    z_factor=2.0,
    shadow_strength=0.55,
    ao_strength=0.45,
    imhof_tint=False,
    blend_mode="multiply",
    opacity=0.78,
):
    import numpy as np
    from osgeo import gdal
    from .tools import _project_scratch_file, add_raster_layer

    lyr = _layer(dem_layer)
    if not isinstance(lyr, QgsRasterLayer):
        raise ValueError(f"Layer '{lyr.name()}' is not a raster layer.")
    src_path = lyr.source().split("|")[0]
    ds = gdal.Open(src_path, gdal.GA_ReadOnly)
    if ds is None:
        raise ValueError(f"Could not open DEM raster at {src_path!r} with GDAL.")

    band = ds.GetRasterBand(1)
    nodata = band.GetNoDataValue()
    dem = band.ReadAsArray().astype(np.float32)
    gt = ds.GetGeoTransform()
    proj = ds.GetProjection()
    ds = None

    if nodata is not None:
        dem = np.where(dem == nodata, np.nan, dem)

    cell_x = abs(gt[1]) or 30.0
    cell_y = abs(gt[5]) or 30.0
    if lyr.crs().isGeographic():
        mid_lat = math.radians(lyr.extent().center().y())
        cell_x = cell_x * 111320.0 * max(math.cos(mid_lat), 0.1)
        cell_y = cell_y * 110540.0

    # Surface normals for multi-directional Lambertian shading
    z_filled = np.nan_to_num(dem, nan=float(np.nanmedian(dem))) * float(z_factor)
    gy, gx = np.gradient(z_filled, cell_y, cell_x)
    norm = np.sqrt(gx * gx + gy * gy + 1.0)
    nx, ny, nz = -gx / norm, gy / norm, 1.0 / norm

    def _lambert(az_d, alt_d):
        a = math.radians(az_d)
        e = math.radians(alt_d)
        lx, ly, lz = math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)
        return np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)

    # Primary NW + secondary oblique warm fill + zenith ambient
    shade = (
        0.58 * _lambert(azimuth, altitude)
        + 0.24 * _lambert((azimuth - 45.0) % 360.0, min(75.0, altitude + 18.0))
        + 0.18 * _lambert((azimuth + 40.0) % 360.0, min(80.0, altitude + 25.0))
    )

    # Ray-marched cast shadows + multi-scale ambient occlusion
    cast = _raymarch_cast_shadow(dem, cell_x, cell_y, azimuth_deg=azimuth, altitude_deg=altitude, z_factor=z_factor)
    ao = _compute_ao(dem, z_factor=z_factor)

    s_str = max(0.0, min(1.0, float(shadow_strength)))
    a_str = max(0.0, min(1.0, float(ao_strength)))
    combined = shade * (1.0 - s_str + s_str * cast) * (1.0 - a_str + a_str * ao)

    # Normalize gently to [0.18, 1.0] so Multiply never crushes colors to pure black
    lo, hi = float(np.percentile(combined, 1)), float(np.percentile(combined, 99.5))
    combined = np.clip((combined - lo) / max(hi - lo, 1e-5), 0.0, 1.0)
    combined = 0.22 + 0.78 * combined

    out_path = _project_scratch_file(output_name, ".tif")
    drv = gdal.GetDriverByName("GTiff")
    h, w = dem.shape
    if imhof_tint:
        out_ds = drv.Create(out_path, w, h, 3, gdal.GDT_Byte, options=["COMPRESS=DEFLATE"])
        # Cool alpine blue-slate shadow -> warm ivory highlight
        r_ch = np.clip((0.72 + 0.28 * combined) * combined * 255.0, 0, 255).astype(np.uint8)
        g_ch = np.clip((0.80 + 0.20 * combined) * combined * 255.0, 0, 255).astype(np.uint8)
        b_ch = np.clip((0.92 + 0.05 * combined) * combined * 255.0, 0, 255).astype(np.uint8)
        out_ds.GetRasterBand(1).WriteArray(r_ch)
        out_ds.GetRasterBand(2).WriteArray(g_ch)
        out_ds.GetRasterBand(3).WriteArray(b_ch)
    else:
        out_ds = drv.Create(out_path, w, h, 1, gdal.GDT_Byte, options=["COMPRESS=DEFLATE"])
        out_ds.GetRasterBand(1).WriteArray(np.clip(combined * 255.0, 0, 255).astype(np.uint8))
    out_ds.SetGeoTransform(gt)
    out_ds.SetProjection(proj)
    out_ds.FlushCache()
    out_ds = None

    add_raster_layer(out_path, name=output_name)
    out_lyr = _layer(output_name)
    if blend_mode:
        out_lyr.setBlendMode(resolve_blend_mode(blend_mode))
    if opacity is not None:
        out_lyr.setOpacity(float(opacity))
    out_lyr.triggerRepaint()
    return {
        "layer": out_lyr.name(),
        "path": out_path,
        "blend_mode": blend_mode,
        "opacity": float(opacity),
        "imhof_tint": bool(imhof_tint),
    }


@tool(
    "Apply native QGIS 3D polygon extrusion (QgsVectorLayer3DRenderer + QgsPolygon3DSymbol) to a "
    "polygon layer (buildings, 3D hexbin population columns, zoning blocks) for QGIS 3D Map Views "
    "and QgsLayoutItem3DMap print layouts.",
    {
        "layer": S("string", "polygon vector layer name or id"),
        "extrusion_height": S("number", "default constant extrusion height in map units/meters, default 10"),
        "height_expression": S("string", "optional QGIS expression for per-feature extrusion height, e.g. '\"population\" * 0.05'"),
        "base_height": S("number", "base elevation offset, default 0"),
        "color": S("string", "diffuse surface colour, default '#a85597'"),
        "ambient_color": S("string", "ambient shadow colour, default '#3b2436'"),
        "specular_color": S("string", "specular highlight colour, default '#ffffff'"),
        "shininess": S("number", "surface shininess 0..100, default 15"),
        "edges": S("boolean", "draw crisp 3D edge outlines, default true"),
        "edge_color": S("string", "edge outline colour, default '#2a2228'"),
        "clamping": S("string", "relative|absolute|terrain, default relative"),
    },
)
def style_3d_extrusion(
    layer,
    extrusion_height=10.0,
    height_expression=None,
    base_height=0.0,
    color="#a85597",
    ambient_color="#3b2436",
    specular_color="#ffffff",
    shininess=15.0,
    edges=True,
    edge_color="#2a2228",
    clamping="relative",
):
    import qgis._3d as q3d
    from qgis.core import QgsProperty, QgsPropertyCollection

    lyr = _layer(layer)
    if not isinstance(lyr, QgsVectorLayer) or lyr.geometryType() != Qgis.GeometryType.Polygon:
        raise ValueError(f"Layer '{lyr.name()}' must be a Polygon vector layer.")

    sym = q3d.QgsPolygon3DSymbol()
    sym.setHeight(float(base_height))
    sym.setExtrusionHeight(float(extrusion_height))

    mat = q3d.QgsPhongMaterialSettings()
    mat.setDiffuse(QColor(color))
    mat.setAmbient(QColor(ambient_color))
    mat.setSpecular(QColor(specular_color))
    mat.setShininess(float(shininess))
    sym.setMaterialSettings(mat)

    sym.setEdgesEnabled(bool(edges))
    if edges:
        sym.setEdgeColor(QColor(edge_color))
        sym.setEdgeWidth(0.8)

    clamp_enum = getattr(Qgis, "AltitudeClamping", None)
    if clamp_enum is not None:
        cmap = {
            "relative": clamp_enum.Relative,
            "absolute": clamp_enum.Absolute,
            "terrain": clamp_enum.Terrain,
        }
        sym.setAltitudeClamping(cmap.get(str(clamping or "relative").lower(), clamp_enum.Relative))

    if height_expression:
        ddp = QgsPropertyCollection()
        prop_enum = getattr(q3d.QgsPolygon3DSymbol, "Property", None)
        if prop_enum is not None and hasattr(prop_enum, "ExtrusionHeight"):
            key = prop_enum.ExtrusionHeight
        else:
            key = q3d.QgsPolygon3DSymbol.PropertyExtrusionHeight
        ddp.setProperty(key, QgsProperty.fromExpression(str(height_expression)))
        sym.setDataDefinedProperties(ddp)

    rend = q3d.QgsVectorLayer3DRenderer(sym)
    lyr.setRenderer3D(rend)
    lyr.triggerRepaint()
    return {
        "layer": lyr.name(),
        "extrusion_height": float(extrusion_height),
        "height_expression": height_expression,
        "color": color,
        "edges": bool(edges),
    }


@tool(
    "Render a publication-grade 3D oblique perspective map image (PNG) directly from QGIS layers — "
    "works 100% headlessly without GPU/Blender and can be embedded into any Print Layout via add_layout_picture. "
    "Supports two modes: (1) 'columns': 3D extruded hexagonal/grid/building spike maps (Oguzhan Kose Antalya/Istanbul 3D style) "
    "with directional 3-face shading, optional DEM terrain base (`base_dem_layer`), inland lakes (`water_layer`), "
    "soft cast ground shadows, and atmospheric horizon haze; "
    "(2) 'terrain': 3D oblique DEM block diagram with ray-marched cast shadows, lighting presets, custom hypsometric stops, "
    "floating studio drop shadow (`float_shadow`), draped glowing/extruded vector overlays (`overlay_layers`), and base plinth.",
    {
        "mode": S("string", "'columns' (3D extruded polygons/hexbins) | 'terrain' (3D oblique DEM block diagram)"),
        "layer": S("string", "primary polygon layer (for 'columns') or DEM raster layer (for 'terrain')"),
        "height_field": S("string", "numeric attribute for 3D column height (mode='columns')"),
        "color_field": S("string", "optional attribute for column colour (mode='columns')"),
        "color_map": S("object", "optional dict mapping color_field value -> '#hex' colour"),
        "base_layer": S("string", "optional land/coastline polygon layer drawn on the ground plane (mode='columns')"),
        "base_dem_layer": S("string", "optional DEM raster layer so 3D hex columns sit on undulating mountain topography (mode='columns')"),
        "base_z_exaggeration": S("number", "vertical relief scale for base_dem_layer under columns, default 0.65"),
        "base_dem_skirt": S("boolean", "draw a continuous NW-shaded DEM land base beneath columns when base_dem_layer is set (prevents sea slivers), default true"),
        "height_power": S("number", "nonlinear power exponent compressing column heights (e.g. 0.65 builds realistic tiered skylines without extreme needles), default 0.68"),
        "water_layer": S("string", "optional inland water/lake polygon layer rendered flat inside the 3D hex carpet (mode='columns')"),
        "water_color": S("string", "fill colour for water_layer, defaults to ground_color"),
        "bg_mode": S("string", "'gradient' (sky-to-ground gradient) | 'studio_white' (pure white backdrop without sky haze), default 'gradient'"),
        "texture_layer": S("string", "optional draped colour/slope raster layer (mode='terrain')"),
        "lighting_preset": S("string", "'daylight' | 'twilight' | 'desert' | 'abyssal' | 'alpine' (mode='terrain'), default 'daylight'"),
        "stops": S("array", "optional hypsometric stops [{frac: 0..1, color: '#hex'}] (mode='terrain')", items={"type": "object"}),
        "float_shadow": S("boolean", "render a soft drop shadow under the floating terrain cutaway slab (mode='terrain'), default false"),
        "full_bleed": S("boolean", "edge-to-edge oblique panorama without plinth cutaway walls; feathers far edge into sky_color (mode='terrain'), default false"),
        "water_ripples": S("boolean", "draw concentric coastal contour ripples across sea pixels <= sea_level (mode='terrain'), default false"),
        "sea_cutout": S("boolean", "cut out ocean/flat pixels <= sea_level so only sculpted landmass floats cleanly (mode='terrain'), default false"),
        "sea_color": S("string", "optional flat water tint colour for pixels <= sea_level when sea_cutout=false (mode='terrain')"),
        "sea_level": S("number", "elevation threshold distinguishing sea from land for sea_cutout/sea_color, default 0.5"),
        "ocean_peel_flanks": S("boolean", "composite translucent curled ice-blue ocean sheets flanking left/right margins of a 3D rift (mode='terrain'), default false"),
        "overlay_layers": S("array", "optional vector overlays draped onto terrain: [{layer, color, width, glow, glow_color, extrude_height, point_size, opacity, light_radius, light_color, light_intensity, pin_style ('monolith'|'lollipop'|'flame'), pin_height_field, pin_label_field, pin_height_scale}]", items={"type": "object"}),
        "heading": S("number", "camera azimuth degrees (0=looking North, 30=looking NNE, 315=looking NW), default 20"),
        "pitch": S("number", "camera tilt angle from horizontal degrees (15=low dramatic, 45=isometric), default 28"),
        "z_exaggeration": S("number", "vertical height multiplier, default 1.5"),
        "width_px": S("integer", "output image width px, default 1600"),
        "height_px": S("integer", "output image height px, default 1200"),
        "sky_color": S("string", "horizon/sky colour, default '#d9eaf4'"),
        "ground_color": S("string", "water/ground plane colour, default '#8cc2de'"),
        "land_color": S("string", "base_layer land fill colour, default '#e4ece8'"),
        "default_color": S("string", "fallback column colour, default '#a85597'"),
        "plinth_color": S("string", "terrain cutaway skirt colour (mode='terrain'), default '#3d3731'"),
        "dof": S("boolean", "enable photorealistic camera depth-of-field bokeh blur & translucent atmospheric mist, default true"),
        "dof_strength": S("number", "lens bokeh blur intensity 0..1, default 0.55"),
        "horizon_haze": S("number", "translucent sky-mist gradient intensity over upper horizon 0..1, default 0.65"),
        "height_cap_pct": S("number", "percentile cap for outlier column heights (e.g. 98 prevents a single giant needle), default 98"),
        "zoom": S("number", "camera zoom multiplier (>1.0 fills frame edge-to-edge like Antalya/Istanbul 3D), default 1.0"),
        "center_y": S("number", "vertical focal center fraction of image height (0.45..0.75), default 0.62"),
        "focus_y": S("number", "vertical screen fraction (0..1) where the DOF focal plane is sharpest, default 0.56"),
        "project_points": S("array", "optional list of {name, x, y, z?} dicts to project through the exact 3D camera", items={"type": "object"}),
        "points_crs": S("string", "CRS of project_points coordinates, default 'EPSG:4326'"),
        "output_path": S("string", "optional PNG file path; defaults to project scratch directory"),
    },
)
def render_3d_perspective_scene(
    mode="columns",
    layer=None,
    height_field=None,
    color_field=None,
    color_map=None,
    base_layer=None,
    base_dem_layer=None,
    base_z_exaggeration=0.65,
    base_dem_skirt=True,
    height_power=0.68,
    water_layer=None,
    water_color=None,
    bg_mode="gradient",
    texture_layer=None,
    lighting_preset="daylight",
    stops=None,
    float_shadow=False,
    full_bleed=False,
    water_ripples=False,
    sea_cutout=False,
    sea_color=None,
    sea_level=0.5,
    ocean_peel_flanks=False,
    overlay_layers=None,
    heading=20.0,
    pitch=28.0,
    z_exaggeration=1.5,
    width_px=1600,
    height_px=1200,
    sky_color="#d9eaf4",
    ground_color="#8cc2de",
    land_color="#e4ece8",
    default_color="#a85597",
    plinth_color="#3d3731",
    dof=True,
    dof_strength=0.55,
    horizon_haze=0.65,
    height_cap_pct=98.0,
    zoom=1.0,
    center_y=0.62,
    focus_y=0.56,
    project_points=None,
    points_crs="EPSG:4326",
    output_path=None,
):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    from .tools import _project_scratch_file

    W = max(400, int(width_px or 1600))
    H = max(300, int(height_px or 1200))
    out_file = output_path or _project_scratch_file(f"scene_3d_{mode}", ".png")
    bg_key = str(bg_mode or "gradient").strip().lower()
    is_studio_white = bg_key == "studio_white"

    def _hex_rgb(h_str):
        c = QColor(h_str)
        return (c.red(), c.green(), c.blue())

    def _shade_rgb(rgb, factor):
        return (
            max(0, min(255, int(rgb[0] * factor))),
            max(0, min(255, int(rgb[1] * factor))),
            max(0, min(255, int(rgb[2] * factor))),
        )

    def _apply_photoreal_post(pil_img, focus_y=0.56):
        """Apply photorealistic translucent depth-of-field bokeh + horizon mist + soft vignette."""
        if not dof or float(dof_strength or 0) <= 0:
            return pil_img
        s = max(0.0, min(1.0, float(dof_strength)))
        arr = np.asarray(pil_img, dtype=np.float32)
        blur_mid = np.asarray(pil_img.filter(ImageFilter.GaussianBlur(radius=max(1.8, W / 520.0) * s)), dtype=np.float32)
        blur_far = np.asarray(pil_img.filter(ImageFilter.GaussianBlur(radius=max(4.5, W / 210.0) * s)), dtype=np.float32)

        y_norm = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None, None]
        dist_focus = np.abs(y_norm - float(focus_y))
        w_mid = np.clip((dist_focus - 0.10) / 0.22, 0.0, 1.0) * (0.75 * s)
        w_far = np.clip((dist_focus - 0.24) / 0.26, 0.0, 1.0) * (0.85 * s)
        out = arr * (1.0 - w_mid) + blur_mid * w_mid
        out = out * (1.0 - w_far) + blur_far * w_far

        if not is_studio_white:
            hh = max(0.0, min(1.0, float(horizon_haze if horizon_haze is not None else 0.65)))
            mist = np.clip((0.46 - y_norm) / 0.46, 0.0, 1.0) ** 1.45 * (0.86 * hh)
            sky_col = np.array(_hex_rgb(sky_color), dtype=np.float32)[None, None, :]
            out = out * (1.0 - mist) + sky_col * mist

            fg_sheen = np.clip((y_norm - 0.72) / 0.28, 0.0, 1.0) ** 1.5 * (0.14 * hh)
            gnd_deep = np.array(_shade_rgb(_hex_rgb(ground_color), 0.88), dtype=np.float32)[None, None, :]
            out = out * (1.0 - fg_sheen) + gnd_deep * fg_sheen

            x_norm = np.linspace(-1.0, 1.0, W, dtype=np.float32)[None, :, None]
            y_cen = np.linspace(-1.0, 1.0, H, dtype=np.float32)[:, None, None]
            rad2 = x_norm * x_norm + y_cen * y_cen
            vig = 1.0 - np.clip((rad2 - 0.95) * 0.09 * s, 0.0, 0.14)
            out = out * vig

        out = np.clip(out, 0, 255).astype(np.uint8)
        return Image.fromarray(out, mode="RGB")

    # Background canvas: pure studio white or atmospheric sky -> water/ground gradient
    if is_studio_white:
        sky_rgb = np.array([255, 255, 255], dtype=np.float32)
        gnd_rgb = np.array([255, 255, 255], dtype=np.float32)
        img = Image.new("RGB", (W, H), (255, 255, 255))
    else:
        sky_rgb = np.array(_hex_rgb(sky_color), dtype=np.float32)
        gnd_rgb = np.array(_hex_rgb(ground_color), dtype=np.float32)
        t_grad = np.linspace(0.0, 1.0, H, dtype=np.float32)
        t_curve = np.clip((t_grad - 0.08) / 0.72, 0.0, 1.0) ** 0.85
        bg_arr = (sky_rgb * (1.0 - t_curve[:, None]) + gnd_rgb * t_curve[:, None]).astype(np.uint8)
        bg_arr = np.broadcast_to(bg_arr[:, None, :], (H, W, 3)).copy()
        img = Image.fromarray(bg_arr, mode="RGB")

    hd = math.radians(float(heading))
    pt = math.radians(max(8.0, min(78.0, float(pitch))))
    cos_h, sin_h = math.cos(hd), math.sin(hd)
    sin_p, cos_p = math.sin(pt), math.cos(pt)
    zf = max(0.3, float(zoom or 1.0))
    cy_frac = max(0.25, min(0.85, float(center_y or 0.62)))

    mode_key = str(mode or "columns").strip().lower()

    if mode_key == "columns":
        lyr = _layer(layer)
        if not isinstance(lyr, QgsVectorLayer) or lyr.geometryType() != Qgis.GeometryType.Polygon:
            raise ValueError(f"Mode 'columns' requires a Polygon vector layer, got '{lyr.name()}'.")

        feats = []
        all_xy = []
        max_h = 0.0
        for ft in lyr.getFeatures():
            geom = ft.geometry()
            if geom.isNull() or geom.isEmpty():
                continue
            polys = geom.asMultiPolygon() if geom.isMultipart() else [geom.asPolygon()]
            ring = polys[0][0] if polys and polys[0] else []
            if len(ring) < 3:
                continue
            pts = [(p.x(), p.y()) for p in ring[:-1]]
            if len(pts) < 3:
                continue
            hv = 1.0
            if height_field and ft[height_field] is not None:
                try:
                    hv = max(0.0, float(ft[height_field]))
                except Exception:  # nosec B110
                    hv = 0.0
            max_h = max(max_h, hv)
            col_val = ft[color_field] if (color_field and color_field in lyr.fields().names()) else None
            feats.append((pts, hv, col_val))
            all_xy.extend(pts)

        if not feats:
            raise ValueError(f"No valid polygon features found in '{lyr.name()}'.")

        arr_xy = np.array(all_xy, dtype=np.float64)
        cx, cy = float(arr_xy[:, 0].mean()), float(arr_xy[:, 1].mean())
        span = max(float(arr_xy[:, 0].max() - arr_xy[:, 0].min()), float(arr_xy[:, 1].max() - arr_xy[:, 1].min()), 1e-6)
        pos_h = [f[1] for f in feats if f[1] > 0]
        cap_pct = max(50.0, min(100.0, float(height_cap_pct if height_cap_pct is not None else 98.0)))
        norm_h = float(np.percentile(pos_h, cap_pct)) if pos_h else max(max_h, 1e-6)
        norm_h = max(norm_h, 1e-6)
        h_pow = max(0.25, min(2.0, float(height_power if height_power is not None else 0.68)))
        z_amp = 0.16 * float(z_exaggeration)

        def _col_z(hv_raw):
            if hv_raw <= 0:
                return 0.003
            frac = max(0.0, min(1.15, float(hv_raw) / norm_h))
            return max(0.003, (frac ** h_pow) * z_amp)

        # Optional DEM base array so 3D hex columns undulate over real mountain topography
        has_base_dem = False
        bd_arr = None
        bd_shade = None
        bd_gt = None
        bd_tr = None
        bd_zmin = 0.0
        bd_zspan = 1.0
        bd_scale = 0.0
        if base_dem_layer:
            from osgeo import gdal
            bdlyr = _layer(base_dem_layer)
            if not isinstance(bdlyr, QgsRasterLayer):
                raise ValueError(f"base_dem_layer '{bdlyr.name()}' must be a raster layer.")
            bds = gdal.Open(bdlyr.source().split("|")[0], gdal.GA_ReadOnly)
            if bds is not None:
                bband = bds.GetRasterBand(1)
                bnodata = bband.GetNoDataValue()
                raw_bd = bband.ReadAsArray().astype(np.float32)
                if bnodata is not None:
                    raw_bd = np.where(raw_bd == bnodata, np.nan, raw_bd)
                raw_bd = np.where(np.isfinite(raw_bd), np.maximum(raw_bd, 0.0), 0.0)
                bd_arr = raw_bd
                bd_gt = bds.GetGeoTransform()
                bds = None
                if bdlyr.crs() != lyr.crs():
                    bd_tr = QgsCoordinateTransform(lyr.crs(), bdlyr.crs(), QgsProject.instance())
                b_cell_x = max(abs(bd_gt[1]), 1e-6)
                b_cell_y = max(abs(bd_gt[5]), 1e-6)
                if bdlyr.crs().isGeographic():
                    b_cell_x *= 111320.0
                    b_cell_y *= 110540.0
                pos_z = bd_arr[bd_arr > 1.0]
                bd_zmin = float(np.percentile(pos_z, 1)) if pos_z.size else 0.0
                bd_zmax = float(np.percentile(pos_z, 99.5)) if pos_z.size else 1.0
                bd_zspan = max(bd_zmax - bd_zmin, 1.0)
                bd_scale = 0.085 * float(base_z_exaggeration if base_z_exaggeration is not None else 0.65)
                gy_b, gx_b = np.gradient(bd_arr * 2.4, b_cell_y, b_cell_x)
                bnorm = np.sqrt(gx_b * gx_b + gy_b * gy_b + 1.0)
                blam = np.clip((-gx_b * (-0.58) + gy_b * 0.58 + 0.57) / bnorm, 0.0, 1.0)
                bd_shade = np.clip(0.86 + 0.21 * blam, 0.85, 1.06).astype(np.float32)
                has_base_dem = True

        def _sample_base_dem_vec(xs_arr, ys_arr):
            if not has_base_dem:
                return np.zeros(len(xs_arr), dtype=np.float32), np.ones(len(xs_arr), dtype=np.float32)
            if bd_tr is not None:
                from qgis.core import QgsPointXY
                tx = np.empty_like(xs_arr, dtype=np.float64)
                ty = np.empty_like(ys_arr, dtype=np.float64)
                for idx_p in range(len(xs_arr)):
                    pt_t = bd_tr.transform(QgsPointXY(float(xs_arr[idx_p]), float(ys_arr[idx_p])))
                    tx[idx_p], ty[idx_p] = pt_t.x(), pt_t.y()
            else:
                tx, ty = xs_arr, ys_arr
            cols_i = np.clip(((tx - bd_gt[0]) / bd_gt[1]).astype(np.int32), 0, bd_arr.shape[1] - 1)
            rows_i = np.clip(((bd_gt[3] - ty) / abs(bd_gt[5])).astype(np.int32), 0, bd_arr.shape[0] - 1)
            z_vals = bd_arr[rows_i, cols_i]
            zb = np.clip((z_vals - bd_zmin) / bd_zspan, 0.0, 1.25) * bd_scale
            sh = bd_shade[rows_i, cols_i]
            return zb.astype(np.float32), sh.astype(np.float32)

        mx_arr = np.array([sum(p[0] for p in f[0]) / len(f[0]) for f in feats], dtype=np.float64)
        my_arr = np.array([sum(p[1] for p in f[0]) / len(f[0]) for f in feats], dtype=np.float64)
        feat_zb, feat_sh = _sample_base_dem_vec(mx_arr, my_arr)

        def _proj(x, y, z_norm):
            rx = ((x - cx) * cos_h - (y - cy) * sin_h) / span
            ry = ((x - cx) * sin_h + (y - cy) * cos_h) / span
            depth = 2.4 - ry * cos_p
            persp = (2.1 * zf) / max(depth, 0.45)
            sx = W * 0.5 + rx * (W * 0.72) * persp
            sy = H * cy_frac - (ry * sin_p + z_norm * cos_p) * (W * 0.72) * persp
            return sx, sy, depth

        draw = ImageDraw.Draw(img, "RGBA")
        if base_layer:
            try:
                blyr = _layer(base_layer)
                b_tr = QgsCoordinateTransform(blyr.crs(), lyr.crs(), QgsProject.instance()) if blyr.crs() != lyr.crs() else None
                l_rgb = _hex_rgb(land_color)
                for bft in blyr.getFeatures():
                    bg = QgsGeometry(bft.geometry())
                    if bg.isNull() or bg.isEmpty():
                        continue
                    if b_tr:
                        bg.transform(b_tr)
                    bpolys = bg.asMultiPolygon() if bg.isMultipart() else [bg.asPolygon()]
                    for bp in bpolys:
                        if not bp or len(bp[0]) < 3:
                            continue
                        if has_base_dem:
                            ring_pts = bp[0]
                            rx_a = np.array([p.x() for p in ring_pts], dtype=np.float64)
                            ry_a = np.array([p.y() for p in ring_pts], dtype=np.float64)
                            rz_a, _ = _sample_base_dem_vec(rx_a, ry_a)
                            ring_2d = [_proj(float(rx_a[k]), float(ry_a[k]), float(rz_a[k]) * 0.25)[:2] for k in range(len(ring_pts))]
                        else:
                            ring_2d = [_proj(p.x(), p.y(), 0.0)[:2] for p in bp[0]]
                        draw.polygon(ring_2d, fill=(*l_rgb, 235), outline=(*_shade_rgb(l_rgb, 0.82), 200))
            except Exception as exc:
                LOGGER.debug(f"Skipping base land polygon backdrop in 3D columns: {exc}")

        # Optional continuous NW-shaded DEM land skirt underneath hex carpet so zero sea-blue slivers leak
        if has_base_dem and base_dem_skirt:
            sk_step = max(1, int(max(bd_arr.shape) / 90))
            sb_arr = bd_arr[::sk_step, ::sk_step]
            sb_sh = bd_shade[::sk_step, ::sk_step]
            sbh, sbw = sb_arr.shape
            c_idx = np.arange(sbw) * sk_step
            r_idx = np.arange(sbh) * sk_step
            xs_g = bd_gt[0] + (c_idx + 0.5) * bd_gt[1]
            ys_g = bd_gt[3] + (r_idx + 0.5) * bd_gt[5]
            if bd_tr is not None:
                # Approximate inverse bbox mapping cleanly in layer CRS
                xmin_l, ymin_l = float(arr_xy[:, 0].min()), float(arr_xy[:, 1].min())
                xmax_l, ymax_l = float(arr_xy[:, 0].max()), float(arr_xy[:, 1].max())
                xs_l = np.linspace(xmin_l, xmax_l, sbw)
                ys_l = np.linspace(ymax_l, ymin_l, sbh)
            else:
                xs_l, ys_l = xs_g, ys_g
            sk_quads = []
            for ri in range(sbh - 1):
                for ci in range(sbw - 1):
                    if sb_arr[ri, ci] <= 1.0 and sb_arr[ri + 1, ci] <= 1.0 and sb_arr[ri, ci + 1] <= 1.0 and sb_arr[ri + 1, ci + 1] <= 1.0:
                        continue
                    xm = float(xs_l[ci]); ym = float(ys_l[ri])
                    if abs(xm - cx) > span * 0.65 or abs(ym - cy) > span * 0.65:
                        continue
                    zb0 = float(np.clip((sb_arr[ri, ci] - bd_zmin) / bd_zspan, 0.0, 1.25) * bd_scale)
                    zb1 = float(np.clip((sb_arr[ri, ci + 1] - bd_zmin) / bd_zspan, 0.0, 1.25) * bd_scale)
                    zb2 = float(np.clip((sb_arr[ri + 1, ci + 1] - bd_zmin) / bd_zspan, 0.0, 1.25) * bd_scale)
                    zb3 = float(np.clip((sb_arr[ri + 1, ci] - bd_zmin) / bd_zspan, 0.0, 1.25) * bd_scale)
                    p0 = _proj(float(xs_l[ci]), float(ys_l[ri]), zb0)
                    p1 = _proj(float(xs_l[ci + 1]), float(ys_l[ri]), zb1)
                    p2 = _proj(float(xs_l[ci + 1]), float(ys_l[ri + 1]), zb2)
                    p3 = _proj(float(xs_l[ci]), float(ys_l[ri + 1]), zb3)
                    d_q = (p0[2] + p1[2] + p2[2] + p3[2]) * 0.25
                    sk_quads.append((d_q, [p0[:2], p1[:2], p2[:2], p3[:2]], float(sb_sh[ri, ci])))
            sk_quads.sort(key=lambda t: t[0])
            for d_q, qpoly, shv in sk_quads:
                haze_q = 0.0 if is_studio_white else max(0.0, min(0.45, (2.35 - d_q) * 0.45))
                cr = _shade_rgb((232, 236, 238), shv)
                cr = tuple(int(cr[k] * (1.0 - haze_q) + sky_rgb[k] * haze_q) for k in range(3))
                draw.polygon(qpoly, fill=(*cr, 255))

        # Soft cast ground shadow pass
        shad_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shad_layer, "RGBA")
        sun_dx, sun_dy = 0.72, -0.45
        sh_rgb = (108, 128, 152) if is_studio_white else (24, 48, 68)
        for fi, (pts, hv, _) in enumerate(feats):
            if hv <= 0:
                continue
            zn = _col_z(hv)
            if zn < 0.008:
                continue
            zb = float(feat_zb[fi])
            top_sh = [_proj(x + sun_dx * zn * span * 1.15, y + sun_dy * zn * span * 1.15, zb)[:2] for x, y in pts]
            base_sh = [_proj(x, y, zb)[:2] for x, y in pts]
            sdraw.polygon(top_sh, fill=(*sh_rgb, 52 if is_studio_white else 48))
            for i in range(len(pts)):
                j = (i + 1) % len(pts)
                sdraw.polygon([base_sh[i], base_sh[j], top_sh[j], top_sh[i]], fill=(*sh_rgb, 36))
        shad_layer = shad_layer.filter(ImageFilter.GaussianBlur(radius=max(2, W // 400)))
        img = Image.alpha_composite(img.convert("RGBA"), shad_layer).convert("RGB")
        draw = ImageDraw.Draw(img, "RGBA")

        # Inland water polygons (flat cerulean basins sitting at DEM lake elevation)
        water_items = []
        if water_layer:
            try:
                wlyr = _layer(water_layer)
                w_tr = QgsCoordinateTransform(wlyr.crs(), lyr.crs(), QgsProject.instance()) if wlyr.crs() != lyr.crs() else None
                w_rgb = _hex_rgb(water_color or ground_color)
                for wft in wlyr.getFeatures():
                    wg = QgsGeometry(wft.geometry())
                    if wg.isNull() or wg.isEmpty():
                        continue
                    if w_tr:
                        wg.transform(w_tr)
                    wpolys = wg.asMultiPolygon() if wg.isMultipart() else [wg.asPolygon()]
                    for wp in wpolys:
                        if not wp or len(wp[0]) < 3:
                            continue
                        wpts = [(p.x(), p.y()) for p in wp[0]]
                        wx_a = np.array([p[0] for p in wpts], dtype=np.float64)
                        wy_a = np.array([p[1] for p in wpts], dtype=np.float64)
                        wz_a, _ = _sample_base_dem_vec(wx_a, wy_a)
                        wz_med = float(np.median(wz_a)) if wz_a.size else 0.0
                        _, _, wd = _proj(float(wx_a.mean()), float(wy_a.mean()), wz_med)
                        water_items.append((wd, wpts, wz_med, w_rgb))
            except Exception as exc:
                LOGGER.debug(f"Skipping water overlay layer in 3D columns: {exc}")

        # Painter's sort: farthest (smallest depth) to nearest (largest depth)
        enriched = []
        centroids = []
        for fi, (pts, hv, col_val) in enumerate(feats):
            mx, my = float(mx_arr[fi]), float(my_arr[fi])
            zb = float(feat_zb[fi])
            sh_f = float(feat_sh[fi])
            _, _, depth = _proj(mx, my, zb)
            enriched.append((depth, "col", pts, hv, col_val, zb, sh_f))
            centroids.append((mx, my, hv, zb))
        for wd, wpts, wz, wrgb in water_items:
            enriched.append((wd + 0.002, "water", wpts, 0.0, wrgb, wz, 1.0))
        enriched.sort(key=lambda t: t[0])

        cmap = color_map or {}
        def_rgb = _hex_rgb(default_color)
        for depth, kind_it, pts, hv, col_val, zb, sh_f in enriched:
            if kind_it == "water":
                w_rgb = col_val
                haze = 0.0 if is_studio_white else max(0.0, min(0.45, (2.35 - depth) * 0.42))
                wc = tuple(int(w_rgb[c] * (1.0 - haze) + sky_rgb[c] * haze) for c in range(3))
                w2d = [_proj(x, y, zb + 0.0018)[:2] for x, y in pts]
                draw.polygon(w2d, fill=(*wc, 245), outline=(*_shade_rgb(wc, 0.90), 210))
                continue

            zn = _col_z(hv)
            if col_val is not None and str(col_val) in cmap:
                base_rgb = _hex_rgb(cmap[str(col_val)])
            elif col_val is not None and isinstance(col_val, (int, float)):
                f = max(0.0, min(1.0, float(col_val) / norm_h))
                base_rgb = (
                    int(238 * (1 - f) + 158 * f),
                    int(240 * (1 - f) + 68 * f),
                    int(238 * (1 - f) + 148 * f),
                )
            else:
                base_rgb = def_rgb

            # Sculpt undulating near-white carpet hexes with NW terrain slope shading
            is_carpet = sum(base_rgb) > 620
            if has_base_dem and is_carpet:
                base_rgb = _shade_rgb(base_rgb, sh_f)

            haze = 0.0 if is_studio_white else max(0.0, min(0.45, (2.35 - depth) * 0.45))
            base_rgb = tuple(int(base_rgb[c] * (1.0 - haze) + sky_rgb[c] * haze) for c in range(3))

            base_2d = [_proj(x, y, zb)[:2] for x, y in pts]
            top_2d = [_proj(x, y, zb + zn)[:2] for x, y in pts]

            n_v = len(pts)
            for i in range(n_v):
                j = (i + 1) % n_v
                x1, y1 = base_2d[i]
                x2, y2 = base_2d[j]
                tx2, ty2 = top_2d[j]
                tx1, ty1 = top_2d[i]
                cross = (x2 - x1) * (ty1 - y1) - (y2 - y1) * (tx1 - x1)
                if cross >= 0:
                    dx_e = x2 - x1
                    shade_f = 0.96 if dx_e > 0 else 0.74
                    if zn < 0.015:
                        scol = _shade_rgb(base_rgb, shade_f * 0.95)
                        draw.polygon([(x1, y1), (x2, y2), (tx2, ty2), (tx1, ty1)], fill=(*scol, 255))
                    else:
                        for t0, t1, ao_f in ((0.0, 0.35, 0.84), (0.35, 0.72, 0.96), (0.72, 1.0, 1.05)):
                            bx1 = x1 + (tx1 - x1) * t0
                            by1 = y1 + (ty1 - y1) * t0
                            bx2 = x2 + (tx2 - x2) * t0
                            by2 = y2 + (ty2 - y2) * t0
                            ux1 = x1 + (tx1 - x1) * t1
                            uy1 = y1 + (ty1 - y1) * t1
                            ux2 = x2 + (tx2 - x2) * t1
                            uy2 = y2 + (ty2 - y2) * t1
                            scol = _shade_rgb(base_rgb, shade_f * ao_f)
                            draw.polygon([(bx1, by1), (bx2, by2), (ux2, uy2), (ux1, uy1)], fill=(*scol, 255))
                        draw.line([(x1, y1), (tx1, ty1)], fill=(*_shade_rgb(base_rgb, shade_f * 0.80), 105), width=1)

            tcol = _shade_rgb(base_rgb, 1.09 if (has_base_dem and is_carpet) else 1.12)
            rim_f = 0.88 if sum(base_rgb) > 620 else 1.20
            draw.polygon(top_2d, fill=(*tcol, 255), outline=(*_shade_rgb(base_rgb, rim_f), 165))

        img = _apply_photoreal_post(img, focus_y=float(focus_y if focus_y is not None else 0.56))
        img.save(out_file, "PNG")
        res = {
            "mode": "columns",
            "path": out_file,
            "features_rendered": len(feats),
            "size_px": [W, H],
            "dof": bool(dof),
            "base_dem": bool(has_base_dem),
        }

        if project_points:
            from qgis.core import QgsPointXY
            src_crs = QgsCoordinateReferenceSystem(points_crs or "EPSG:4326")
            tr_pts = QgsCoordinateTransform(src_crs, lyr.crs(), QgsProject.instance()) if (src_crs.isValid() and src_crs != lyr.crs()) else None
            out_pts = []
            for pspec in project_points:
                px_in, py_in = float(pspec["x"]), float(pspec["y"])
                pt_obj = tr_pts.transform(QgsPointXY(px_in, py_in)) if tr_pts else QgsPointXY(px_in, py_in)
                lx, ly = float(pt_obj.x()), float(pt_obj.y())
                if "z" in pspec and pspec["z"] is not None:
                    zn_p = _col_z(float(pspec["z"]))
                    zb_p = float(_sample_base_dem_vec(np.array([lx]), np.array([ly]))[0][0]) if has_base_dem else 0.0
                    z_tot = zb_p + zn_p
                else:
                    near_c = min(centroids, key=lambda c: (c[0] - lx) ** 2 + (c[1] - ly) ** 2)
                    near_d2 = (near_c[0] - lx) ** 2 + (near_c[1] - ly) ** 2
                    if near_d2 <= (span * 0.03) ** 2:
                        z_tot = near_c[3] + _col_z(near_c[2])
                    else:
                        z_tot = float(_sample_base_dem_vec(np.array([lx]), np.array([ly]))[0][0]) if has_base_dem else 0.0
                sx, sy, _ = _proj(lx, ly, z_tot)
                out_pts.append({
                    "name": str(pspec.get("name", "")),
                    "px": [round(sx, 1), round(sy, 1)],
                    "norm": [round(sx / W, 5), round(sy / H, 5)],
                    "in_frame": bool(0 <= sx <= W and 0 <= sy <= H),
                })
            res["projected_points"] = out_pts
        return res

    # Mode == "terrain": 3D oblique DEM block diagram with lighting presets, floating shadow & vector overlays
    from osgeo import gdal
    dlyr = _layer(layer)
    if not isinstance(dlyr, QgsRasterLayer):
        raise ValueError(f"Mode 'terrain' requires a DEM raster layer, got '{dlyr.name()}'.")
    ds = gdal.Open(dlyr.source().split("|")[0], gdal.GA_ReadOnly)
    band1 = ds.GetRasterBand(1)
    nodata = band1.GetNoDataValue()
    dem_raw = band1.ReadAsArray().astype(np.float32)
    gt = ds.GetGeoTransform()
    ds = None
    if nodata is not None:
        dem_raw = np.where(dem_raw == nodata, np.nan, dem_raw)

    from scipy.ndimage import gaussian_filter
    oh, ow = dem_raw.shape
    step = max(1, int(max(oh, ow) / 520))
    dem = dem_raw[::step, ::step]
    valid_vals = dem[np.isfinite(dem)]
    med = float(np.median(valid_vals)) if valid_vals.size else 0.0
    dem = np.nan_to_num(dem, nan=med)
    # Silky smooth micro-relief pre-filter (eliminates jagged teeth on steep coastal cliffs)
    dem_smooth = gaussian_filter(dem.astype(np.float32), sigma=0.75)
    sea_thr = float(sea_level if sea_level is not None else 0.5)
    is_sea = dem <= sea_thr
    dem = np.where(is_sea & bool(sea_color or sea_cutout or water_ripples), np.minimum(dem, sea_thr), dem_smooth)
    gh, gw = dem.shape

    ext = dlyr.extent()
    ew = max(ext.width(), 1e-9)
    eh = max(ext.height(), 1e-9)
    if dlyr.crs().isGeographic():
        mid_lat = math.radians(ext.center().y())
        ew_m = ew * 111320.0 * max(math.cos(mid_lat), 0.15)
        eh_m = eh * 110540.0
    else:
        ew_m, eh_m = ew, eh
    aspect = max(0.45, min(2.4, ew_m / max(eh_m, 1e-6)))
    ax_s = aspect / max(1.0, aspect)
    ay_s = 1.0 / max(1.0, aspect)

    cell_x = (abs(gt[1]) or 30.0) * step
    cell_y = (abs(gt[5]) or 30.0) * step
    if dlyr.crs().isGeographic():
        mid_lat = math.radians(ext.center().y())
        cell_x *= 111320.0 * max(math.cos(mid_lat), 0.15)
        cell_y *= 110540.0

    lp = str(lighting_preset or "daylight").strip().lower()
    if lp == "twilight":
        az_l, alt_l, ambient_base, light_gain = 305.0, 18.0, 0.24, 0.72
        tint_mul = (0.76, 0.84, 1.08)
    elif lp == "abyssal":
        az_l, alt_l, ambient_base, light_gain = 315.0, 26.0, 0.22, 0.82
        tint_mul = (0.86, 0.96, 1.06)
    elif lp == "desert":
        az_l, alt_l, ambient_base, light_gain = 300.0, 25.0, 0.32, 0.76
        tint_mul = (1.04, 0.99, 0.92)
    elif lp == "alpine":
        az_l, alt_l, ambient_base, light_gain = 315.0, 32.0, 0.34, 0.74
        tint_mul = (0.98, 1.00, 1.04)
    else:
        az_l, alt_l, ambient_base, light_gain = 315.0, 30.0, 0.28, 0.72
        tint_mul = (1.0, 1.0, 1.0)

    cast = _raymarch_cast_shadow(dem, cell_x, cell_y, azimuth_deg=az_l, altitude_deg=alt_l, z_factor=z_exaggeration, steps=36)
    ao = _compute_ao(dem, z_factor=z_exaggeration)
    gy, gx = np.gradient(dem * float(z_exaggeration), cell_y, cell_x)
    norm = np.sqrt(gx * gx + gy * gy + 1.0)
    a_r, e_r = math.radians(az_l), math.radians(alt_l)
    lx_v, ly_v, lz_v = math.sin(a_r) * math.cos(e_r), math.cos(a_r) * math.cos(e_r), math.sin(e_r)
    lam = np.clip((-gx * lx_v + gy * ly_v + lz_v) / norm, 0.0, 1.0)
    light = np.clip(ambient_base + light_gain * lam * (0.45 + 0.55 * cast) * (0.55 + 0.45 * ao), 0.14, 1.08)

    # Normalize geometric mesh height separately from lighting z_exaggeration so high relief multipliers
    # (e.g. 12x bathymetry) produce rich shadows without exploding the 3D slab vertically off the canvas.
    valid_dem = dem[np.isfinite(dem)]
    if valid_dem.size:
        z_min = float(np.percentile(valid_dem, 1.5))
        z_max = max(float(np.percentile(valid_dem, 98.5)), z_min + 1.0)
    else:
        z_min, z_max = 0.0, 1.0
    zn = np.clip((dem - z_min) / (z_max - z_min), 0.0, 1.0)
    mesh_z_gain = 0.16 * max(0.35, min(float(z_exaggeration), 2.2) * 0.68)

    if stops and len(stops) >= 2:
        st_sorted = sorted(stops, key=lambda s: float(s.get("frac", 0.0)))
        stops_v = np.array([float(s.get("frac", 0.0)) for s in st_sorted], dtype=np.float32)
        cols = [_hex_rgb(s.get("color", "#cccccc")) for s in st_sorted]
        stops_r = np.array([c[0] for c in cols], dtype=np.float32)
        stops_g = np.array([c[1] for c in cols], dtype=np.float32)
        stops_b = np.array([c[2] for c in cols], dtype=np.float32)
    elif lp == "twilight":
        stops_v = np.array([0.0, 0.18, 0.45, 0.78, 1.0], dtype=np.float32)
        stops_r = np.array([18, 34, 58, 92, 138], dtype=np.float32)
        stops_g = np.array([32, 52, 74, 108, 146], dtype=np.float32)
        stops_b = np.array([58, 86, 108, 138, 174], dtype=np.float32)
    elif lp == "abyssal":
        stops_v = np.array([0.0, 0.28, 0.58, 0.82, 1.0], dtype=np.float32)
        stops_r = np.array([16, 36, 74, 134, 198], dtype=np.float32)
        stops_g = np.array([46, 78, 118, 168, 212], dtype=np.float32)
        stops_b = np.array([76, 114, 152, 194, 216], dtype=np.float32)
    elif lp == "desert":
        stops_v = np.array([0.0, 0.30, 0.58, 0.78, 1.0], dtype=np.float32)
        stops_r = np.array([92, 152, 194, 214, 172], dtype=np.float32)
        stops_g = np.array([138, 174, 182, 192, 136], dtype=np.float32)
        stops_b = np.array([166, 178, 158, 154, 102], dtype=np.float32)
    elif lp == "alpine":
        stops_v = np.array([0.0, 0.22, 0.50, 0.78, 1.0], dtype=np.float32)
        stops_r = np.array([168, 194, 214, 206, 232], dtype=np.float32)
        stops_g = np.array([186, 204, 202, 190, 232], dtype=np.float32)
        stops_b = np.array([170, 178, 164, 168, 236], dtype=np.float32)
    else:
        stops_v = np.array([0.0, 0.25, 0.50, 0.78, 1.0], dtype=np.float32)
        stops_r = np.array([218, 212, 232, 198, 148], dtype=np.float32)
        stops_g = np.array([224, 214, 198, 138, 86], dtype=np.float32)
        stops_b = np.array([202, 178, 142, 98, 68], dtype=np.float32)

    tex_r = np.interp(zn, stops_v, stops_r) * tint_mul[0]
    tex_g = np.interp(zn, stops_v, stops_g) * tint_mul[1]
    tex_b = np.interp(zn, stops_v, stops_b) * tint_mul[2]

    # Optional flat sea tint for pixels <= sea_level (keeps coastlines razor crisp)
    if sea_color and not sea_cutout:
        sc_rgb = _hex_rgb(sea_color)
        tex_r = np.where(is_sea, float(sc_rgb[0]), tex_r)
        tex_g = np.where(is_sea, float(sc_rgb[1]), tex_g)
        tex_b = np.where(is_sea, float(sc_rgb[2]), tex_b)
        light = np.where(is_sea, 0.94, light)
        zn = np.where(is_sea, 0.0, zn)

    # Real 3D point-light terrain relighting from overlay_layers Point layers specifying light_radius
    if overlay_layers:
        lon_g = np.linspace(ext.xMinimum(), ext.xMaximum(), gw, dtype=np.float32)[None, :]
        lat_g = np.linspace(ext.yMaximum(), ext.yMinimum(), gh, dtype=np.float32)[:, None]
        for ov in overlay_layers:
            if not isinstance(ov, dict) or not ov.get("layer") or not ov.get("light_radius"):
                continue
            try:
                olyr = _layer(ov["layer"])
            except Exception as exc:
                LOGGER.debug(f"Skipping 3D point-light layer {ov.get('layer')!r}: {exc}")
                olyr = None
            if olyr is None or not isinstance(olyr, QgsVectorLayer) or olyr.geometryType() != Qgis.GeometryType.Point:
                continue
            lr = max(1e-5, float(ov["light_radius"]))
            lint = float(ov.get("light_intensity", 1.25))
            lrgb = _hex_rgb(ov.get("light_color", "#ffbe5c"))
            o_tr = QgsCoordinateTransform(olyr.crs(), dlyr.crs(), QgsProject.instance()) if olyr.crs() != dlyr.crs() else None
            fire_acc = np.zeros((gh, gw), dtype=np.float32)
            for oft in olyr.getFeatures():
                og = QgsGeometry(oft.geometry())
                if og.isNull() or og.isEmpty():
                    continue
                if o_tr:
                    og.transform(o_tr)
                pts_l = og.asMultiPoint() if og.isMultipart() else [og.asPoint()]
                for pl_pt in pts_l:
                    dx_l = lon_g - float(pl_pt.x())
                    dy_l = lat_g - float(pl_pt.y())
                    d2_l = (dx_l * dx_l + dy_l * dy_l) / (lr * lr)
                    falloff = np.exp(-d2_l * 2.4)
                    # Modulate slightly by terrain facing direction toward point light
                    dist_l = np.sqrt(dx_l * dx_l + dy_l * dy_l) + 1e-6
                    facing = np.clip(((-gx * (-dx_l / dist_l)) + (gy * (dy_l / dist_l)) + 0.65) / norm, 0.25, 1.0)
                    fire_acc += falloff * facing * lint
            fire_acc = np.clip(fire_acc, 0.0, 1.8)
            tex_r = np.clip(tex_r + fire_acc * lrgb[0] * 0.72, 0, 255)
            tex_g = np.clip(tex_g + fire_acc * lrgb[1] * 0.56, 0, 255)
            tex_b = np.clip(tex_b + fire_acc * lrgb[2] * 0.26, 0, 255)
            light = np.clip(light + fire_acc * 0.42, 0.14, 1.25)
    if texture_layer:
        try:
            tlyr = _layer(texture_layer)
            t_src = tlyr.source().split("|")[0]
            wds = gdal.Warp(
                "", t_src, format="MEM",
                outputBounds=[ext.xMinimum(), ext.yMinimum(), ext.xMaximum(), ext.yMaximum()],
                width=gw, height=gh,
                dstSRS=dlyr.crs().toWkt(),
                resampleAlg="bilinear",
            )
            if wds and wds.RasterCount >= 3:
                tr = wds.GetRasterBand(1).ReadAsArray().astype(np.float32)
                tg = wds.GetRasterBand(2).ReadAsArray().astype(np.float32)
                tb = wds.GetRasterBand(3).ReadAsArray().astype(np.float32)
                if tr.shape == dem.shape:
                    if wds.RasterCount >= 4:
                        ta = wds.GetRasterBand(4).ReadAsArray().astype(np.float32) / 255.0
                        tex_r = tex_r * (1.0 - ta) + tr * ta
                        tex_g = tex_g * (1.0 - ta) + tg * ta
                        tex_b = tex_b * (1.0 - ta) + tb * ta
                    else:
                        mask_nz = (tr + tg + tb) > 2.0
                        tex_r = np.where(mask_nz, tr, tex_r)
                        tex_g = np.where(mask_nz, tg, tex_g)
                        tex_b = np.where(mask_nz, tb, tex_b)
            wds = None
        except Exception as exc:
            LOGGER.debug(f"Skipping terrain texture_layer warp: {exc}")

    if water_ripples and np.any(is_sea) and np.any(~is_sea):
        from scipy.ndimage import distance_transform_edt
        dist_sea = distance_transform_edt(is_sea)
        rip_gap = max(5.0, min(gh, gw) / 22.0)
        rip_mod = np.mod(dist_sea, rip_gap)
        is_rip = is_sea & (dist_sea > 1.8) & (dist_sea < rip_gap * 6.5) & (rip_mod < 1.15)
        rip_fade = np.clip(1.0 - dist_sea / (rip_gap * 6.5), 0.15, 0.72)
        rip_col = (210.0, 228.0, 238.0) if lp == "twilight" else (72.0, 118.0, 126.0)
        tex_r = np.where(is_rip, tex_r * (1.0 - rip_fade * 0.55) + rip_col[0] * (rip_fade * 0.55), tex_r)
        tex_g = np.where(is_rip, tex_g * (1.0 - rip_fade * 0.55) + rip_col[1] * (rip_fade * 0.55), tex_g)
        tex_b = np.where(is_rip, tex_b * (1.0 - rip_fade * 0.55) + rip_col[2] * (rip_fade * 0.55), tex_b)

    u_g = np.linspace(-0.5 * ax_s, 0.5 * ax_s, gw)
    v_g = np.linspace(0.5 * ay_s, -0.5 * ay_s, gh)
    U, V = np.meshgrid(u_g, v_g)
    RX = U * cos_h - V * sin_h
    RY = U * sin_h + V * cos_h
    Z_N = zn * mesh_z_gain
    DEPTH = 2.5 - RY * cos_p
    PERSP = (2.15 * zf) / np.maximum(DEPTH, 0.5)
    SX = W * 0.5 + RX * (W * 0.80) * PERSP
    SY = H * cy_frac - (RY * sin_p + Z_N * cos_p) * (W * 0.80) * PERSP
    SY_BASE = H * cy_frac - (RY * sin_p - 0.032 * cos_p) * (W * 0.80) * PERSP

    # Optional soft drop shadow under floating cutaway slab
    if float_shadow and not full_bleed:
        fs_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fs_draw = ImageDraw.Draw(fs_layer, "RGBA")
        off_y = max(12.0, H * 0.025)
        if sea_cutout:
            # Cast shadow directly under landmass cells only
            for r in range(0, gh - 1, 2):
                for c in range(0, gw - 1, 2):
                    if not is_sea[r, c]:
                        fs_draw.polygon([
                            (float(SX[r, c]), float(SY_BASE[r, c]) + off_y),
                            (float(SX[r, min(gw - 1, c + 2)]), float(SY_BASE[r, min(gw - 1, c + 2)]) + off_y),
                            (float(SX[min(gh - 1, r + 2), min(gw - 1, c + 2)]), float(SY_BASE[min(gh - 1, r + 2), min(gw - 1, c + 2)]) + off_y),
                            (float(SX[min(gh - 1, r + 2), c]), float(SY_BASE[min(gh - 1, r + 2), c]) + off_y),
                        ], fill=(42, 52, 66, 62))
        else:
            corners = [
                (float(SX[0, 0]), float(SY_BASE[0, 0]) + off_y),
                (float(SX[0, gw - 1]), float(SY_BASE[0, gw - 1]) + off_y),
                (float(SX[gh - 1, gw - 1]), float(SY_BASE[gh - 1, gw - 1]) + off_y),
                (float(SX[gh - 1, 0]), float(SY_BASE[gh - 1, 0]) + off_y),
            ]
            fs_draw.polygon(corners, fill=(38, 46, 58, 72))
        fs_layer = fs_layer.filter(ImageFilter.GaussianBlur(radius=max(10, W // 75)))
        img = Image.alpha_composite(img.convert("RGBA"), fs_layer).convert("RGB")

    draw = ImageDraw.Draw(img, "RGB")
    p_rgb = _hex_rgb(plinth_color)
    p_dark = _shade_rgb(p_rgb, 0.78)
    if not sea_cutout and not full_bleed:
        for r in range(gh - 1):
            for c_edge in (0, gw - 1):
                draw.polygon([
                    (float(SX[r, c_edge]), float(SY[r, c_edge])),
                    (float(SX[r + 1, c_edge]), float(SY[r + 1, c_edge])),
                    (float(SX[r + 1, c_edge]), float(SY_BASE[r + 1, c_edge])),
                    (float(SX[r, c_edge]), float(SY_BASE[r, c_edge])),
                ], fill=p_dark)

    quads = []
    for r in range(gh - 1):
        for c in range(gw - 1):
            if sea_cutout and is_sea[r, c] and is_sea[r, c + 1] and is_sea[r + 1, c] and is_sea[r + 1, c + 1]:
                continue
            d_avg = float(DEPTH[r, c] + DEPTH[r, c + 1] + DEPTH[r + 1, c + 1] + DEPTH[r + 1, c]) * 0.25
            quads.append((d_avg, r, c))
    quads.sort(key=lambda t: t[0])

    for _, r, c in quads:
        lf = float(light[r, c])
        col = (
            max(0, min(255, int(tex_r[r, c] * lf))),
            max(0, min(255, int(tex_g[r, c] * lf))),
            max(0, min(255, int(tex_b[r, c] * lf))),
        )
        poly = [
            (float(SX[r, c]), float(SY[r, c])),
            (float(SX[r, c + 1]), float(SY[r, c + 1])),
            (float(SX[r + 1, c + 1]), float(SY[r + 1, c + 1])),
            (float(SX[r + 1, c]), float(SY[r + 1, c])),
        ]
        draw.polygon(poly, fill=col)
        if sea_cutout and (r + 1 < gh and is_sea[r + 1, c]):
            draw.polygon([
                (float(SX[r + 1, c]), float(SY[r + 1, c])),
                (float(SX[r + 1, c + 1]), float(SY[r + 1, c + 1])),
                (float(SX[r + 1, c + 1]), float(SY_BASE[r + 1, c + 1])),
                (float(SX[r + 1, c]), float(SY_BASE[r + 1, c])),
            ], fill=p_dark)

    if not sea_cutout and not full_bleed:
        front_r = (gh - 1) if cos_h >= 0 else 0
        for c in range(gw - 1):
            draw.polygon([
                (float(SX[front_r, c]), float(SY[front_r, c])),
                (float(SX[front_r, c + 1]), float(SY[front_r, c + 1])),
                (float(SX[front_r, c + 1]), float(SY_BASE[front_r, c + 1])),
                (float(SX[front_r, c]), float(SY_BASE[front_r, c])),
            ], fill=p_rgb)

    # Optional translucent curled ice-blue ocean peel sheets flanking outer left & right rift margins
    if ocean_peel_flanks:
        peel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        pd = ImageDraw.Draw(peel, "RGBA")
        # Smooth organic wave curves strictly tucked near the outer edges so the rift stays unobstructed
        l_edge = [(W * (0.14 + 0.04 * math.sin(t * math.pi * 1.6)), H * t) for t in np.linspace(0.0, 1.0, 32)]
        r_edge = [(W * (0.86 - 0.04 * math.sin(t * math.pi * 1.6)), H * t) for t in np.linspace(0.0, 1.0, 32)]
        l_poly = [(0, 0)] + l_edge + [(0, H)]
        r_poly = [(W, 0)] + r_edge + [(W, H)]
        pd.polygon(l_poly, fill=(176, 214, 232, 118))
        pd.polygon(r_poly, fill=(176, 214, 232, 118))
        pd.line(l_edge, fill=(235, 248, 255, 125), width=max(2, W // 300))
        pd.line(r_edge, fill=(235, 248, 255, 125), width=max(2, W // 300))
        peel = peel.filter(ImageFilter.GaussianBlur(radius=max(6, W // 130)))
        img = Image.alpha_composite(img.convert("RGBA"), peel).convert("RGB")

    def _proj_terrain(lx, ly, z_add_norm=0.0):
        u_p = (((lx - ext.xMinimum()) / ew) - 0.5) * ax_s
        v_p = (((ly - ext.yMinimum()) / eh) - 0.5) * ay_s
        ci = max(0, min(gw - 1, int(round(((lx - ext.xMinimum()) / ew) * (gw - 1)))))
        ri = max(0, min(gh - 1, int(round((1.0 - (ly - ext.yMinimum()) / eh) * (gh - 1)))))
        z_val = float(dem[ri, ci])
        zn_p = max(0.0, min(1.0, (z_val - z_min) / (z_max - z_min))) * mesh_z_gain + z_add_norm
        rx_p = u_p * cos_h - v_p * sin_h
        ry_p = u_p * sin_h + v_p * cos_h
        depth_p = 2.5 - ry_p * cos_p
        persp_p = (2.15 * zf) / max(depth_p, 0.5)
        sx = W * 0.5 + rx_p * (W * 0.80) * persp_p
        sy = H * cy_frac - (ry_p * sin_p + zn_p * cos_p) * (W * 0.80) * persp_p
        return sx, sy, (lx - ext.xMinimum()) / ew - 0.5, (ly - ext.yMinimum()) / eh - 0.5

    # Optional vector overlays draped on terrain (glowing arcs, beacon pools, extruded fault walls)
    if overlay_layers:
        glow_buf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow_buf, "RGBA")
        core_buf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(core_buf, "RGBA")
        dens_step = max(ew / max(gw, 1), eh / max(gh, 1)) * 0.75

        for ov in overlay_layers:
            if not isinstance(ov, dict) or not ov.get("layer"):
                continue
            try:
                olyr = _layer(ov["layer"])
            except Exception as exc:
                LOGGER.debug(f"Skipping 3D overlay layer {ov.get('layer')!r}: {exc}")
                olyr = None
            if olyr is None or not isinstance(olyr, QgsVectorLayer):
                continue
            o_tr = QgsCoordinateTransform(olyr.crs(), dlyr.crs(), QgsProject.instance()) if olyr.crs() != dlyr.crs() else None
            o_rgb = _hex_rgb(ov.get("color", "#f97316"))
            gl_rgb = _hex_rgb(ov.get("glow_color", ov.get("color", "#f97316")))
            o_alpha = int(max(0.0, min(1.0, float(ov.get("opacity", 0.95)))) * 255)
            o_w = max(1, int(round(float(ov.get("width", 2.5)))))
            use_glow = bool(ov.get("glow", False))
            ext_h = float(ov.get("extrude_height", 0.0) or 0.0)
            pt_sz = max(2.0, float(ov.get("point_size", 6.0)))
            pin_style = str(ov.get("pin_style") or "").strip().lower()
            pin_hf = ov.get("pin_height_field")
            pin_lf = ov.get("pin_label_field")
            pin_hs = float(ov.get("pin_height_scale", 0.04) or 0.04)
            pin_font = None
            if pin_lf:
                import os as _os
                from PIL import ImageFont as _IF
                for _fp in (
                    "/usr/share/fonts/google-droid-sans-fonts/DroidSans-Bold.ttf",
                    "/usr/share/fonts/google-carlito-fonts/Carlito-Bold.ttf",
                    "/usr/share/fonts/adwaita-mono-fonts/AdwaitaMono-Bold.ttf",
                    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                ):
                    if _os.path.isfile(_fp):
                        pin_font = _IF.truetype(_fp, max(12, W // 115))
                        break
                if pin_font is None:
                    pin_font = _IF.load_default()
            ogt = olyr.geometryType()

            for oft in olyr.getFeatures():
                og = QgsGeometry(oft.geometry())
                if og.isNull() or og.isEmpty():
                    continue
                if o_tr:
                    og.transform(o_tr)
                if ogt == Qgis.GeometryType.Line:
                    og = og.densifyByDistance(dens_step)
                    lines = og.asMultiPolyline() if og.isMultipart() else [og.asPolyline()]
                    for ln in lines:
                        pts_base = []
                        pts_top = []
                        for lp_pt in ln:
                            if not (-0.52 <= (lp_pt.x() - ext.xMinimum()) / ew - 0.5 <= 0.52 and -0.52 <= (lp_pt.y() - ext.yMinimum()) / eh - 0.5 <= 0.52):
                                continue
                            sx_b, sy_b, _, _ = _proj_terrain(lp_pt.x(), lp_pt.y(), 0.002)
                            pts_base.append((sx_b, sy_b))
                            if ext_h > 0:
                                sx_t, sy_t, _, _ = _proj_terrain(lp_pt.x(), lp_pt.y(), 0.002 + ext_h)
                                pts_top.append((sx_t, sy_t))
                        if len(pts_base) < 2:
                            continue
                        if ext_h > 0 and len(pts_top) == len(pts_base):
                            for k in range(len(pts_base) - 1):
                                wall = [pts_base[k], pts_base[k + 1], pts_top[k + 1], pts_top[k]]
                                if use_glow:
                                    gdraw.polygon(wall, fill=(*gl_rgb, 115))
                                cdraw.polygon(wall, fill=(*o_rgb, min(230, o_alpha)))
                            if use_glow:
                                gdraw.line(pts_top, fill=(*gl_rgb, 180), width=max(3, o_w * 2))
                            cdraw.line(pts_top, fill=(255, 232, 210, min(245, o_alpha)), width=max(1, o_w))
                        else:
                            if use_glow:
                                gdraw.line(pts_base, fill=(*gl_rgb, 95), width=max(4, o_w * 4))
                                gdraw.line(pts_base, fill=(*gl_rgb, 150), width=max(2, o_w * 2))
                            cdraw.line(pts_base, fill=(*o_rgb, o_alpha), width=o_w)
                elif ogt == Qgis.GeometryType.Point:
                    pts_p = og.asMultiPoint() if og.isMultipart() else [og.asPoint()]
                    h_val = 1.0
                    if pin_hf and pin_hf in olyr.fields().names() and oft[pin_hf] is not None:
                        try:
                            h_val = max(0.35, min(2.4, float(oft[pin_hf])))
                        except Exception:
                            h_val = 1.0
                    lbl_txt = str(oft[pin_lf]) if (pin_lf and pin_lf in olyr.fields().names() and oft[pin_lf] is not None) else ""
                    for pp_pt in pts_p:
                        sx_p, sy_p, up_p, vp_p = _proj_terrain(pp_pt.x(), pp_pt.y(), 0.004)
                        if not (-0.52 <= up_p <= 0.52 and -0.52 <= vp_p <= 0.52):
                            continue
                        if pin_style == "monolith":
                            sx_t, sy_t, _, _ = _proj_terrain(pp_pt.x(), pp_pt.y(), 0.004 + pin_hs * h_val)
                            mw = max(3.0, pt_sz * 0.55)
                            mh_top = min(sy_p - 6.0, sy_t)
                            gdraw.polygon([(sx_p, sy_p), (sx_p + mw * 2.2, sy_p - mw * 0.5), (sx_p + mw * 3.8, sy_p - mw * 1.4), (sx_p + mw, sy_p + mw * 0.6)], fill=(40, 35, 30, 80))
                            cdraw.polygon([(sx_p - mw, mh_top), (sx_p, mh_top + mw * 0.4), (sx_p, sy_p + mw * 0.3), (sx_p - mw, sy_p)], fill=(*o_rgb, o_alpha))
                            cdraw.polygon([(sx_p, mh_top + mw * 0.4), (sx_p + mw, mh_top), (sx_p + mw, sy_p), (sx_p, sy_p + mw * 0.3)], fill=(*_shade_rgb(o_rgb, 0.72), o_alpha))
                            cdraw.polygon([(sx_p - mw, mh_top), (sx_p, mh_top - mw * 0.4), (sx_p + mw, mh_top), (sx_p, mh_top + mw * 0.4)], fill=(*_shade_rgb(o_rgb, 1.15), o_alpha))
                        elif pin_style == "lollipop":
                            sx_t, sy_t, _, _ = _proj_terrain(pp_pt.x(), pp_pt.y(), 0.004 + pin_hs * h_val)
                            top_y_l = min(sy_p - 12.0, sy_t)
                            cdraw.line([(sx_p, sy_p), (sx_p, top_y_l)], fill=(45, 42, 38, 215), width=max(2, W // 750))
                            rh = max(4.0, pt_sz * 0.85)
                            cdraw.ellipse((sx_p - rh, top_y_l - rh, sx_p + rh, top_y_l + rh), fill=(*o_rgb, 245), outline=(255, 255, 255, 235), width=1)
                            if lbl_txt and pin_font:
                                cdraw.text((sx_p, top_y_l - rh - 4), lbl_txt, fill=(32, 30, 28, 245), font=pin_font, anchor="ms")
                        elif pin_style == "flame":
                            if use_glow:
                                for mult, al in ((6.2, 46), (3.8, 95), (2.1, 165)):
                                    r_g = pt_sz * mult
                                    gdraw.ellipse((sx_p - r_g, sy_p - r_g - pt_sz * 0.6, sx_p + r_g, sy_p + r_g - pt_sz * 0.6), fill=(*gl_rgb, al))
                            fw = pt_sz * 0.95
                            fh = pt_sz * 2.5
                            flame_poly = [(sx_p, sy_p - fh), (sx_p + fw, sy_p - fh * 0.35), (sx_p + fw * 0.65, sy_p + pt_sz * 0.25), (sx_p, sy_p + pt_sz * 0.5), (sx_p - fw * 0.65, sy_p + pt_sz * 0.25), (sx_p - fw, sy_p - fh * 0.35)]
                            cdraw.polygon(flame_poly, fill=(*o_rgb, 245))
                            cdraw.ellipse((sx_p - fw * 0.48, sy_p - fh * 0.48, sx_p + fw * 0.48, sy_p + pt_sz * 0.2), fill=(255, 250, 224, 250))
                        else:
                            if use_glow:
                                for mult, al in ((5.5, 42), (3.4, 88), (1.9, 155)):
                                    r_g = pt_sz * mult
                                    gdraw.ellipse((sx_p - r_g, sy_p - r_g, sx_p + r_g, sy_p + r_g), fill=(*gl_rgb, al))
                            cdraw.ellipse((sx_p - pt_sz, sy_p - pt_sz, sx_p + pt_sz, sy_p + pt_sz), fill=(*o_rgb, o_alpha))
                            cdraw.ellipse((sx_p - pt_sz * 0.45, sy_p - pt_sz * 0.45, sx_p + pt_sz * 0.45, sy_p + pt_sz * 0.45), fill=(255, 248, 224, 245))

        glow_buf = glow_buf.filter(ImageFilter.GaussianBlur(radius=max(3, W // 180)))
        rgba_img = Image.alpha_composite(img.convert("RGBA"), glow_buf)
        rgba_img = Image.alpha_composite(rgba_img, core_buf)
        img = rgba_img.convert("RGB")

    img = _apply_photoreal_post(img, focus_y=float(focus_y if focus_y is not None else 0.54))
    img.save(out_file, "PNG")
    res = {
        "mode": "terrain",
        "path": out_file,
        "grid": [gw, gh],
        "size_px": [W, H],
        "dof": bool(dof),
        "lighting_preset": lp,
    }

    if project_points:
        from qgis.core import QgsPointXY
        src_crs = QgsCoordinateReferenceSystem(points_crs or "EPSG:4326")
        tr_pts = QgsCoordinateTransform(src_crs, dlyr.crs(), QgsProject.instance()) if (src_crs.isValid() and src_crs != dlyr.crs()) else None
        out_pts = []
        for pspec in project_points:
            px_in, py_in = float(pspec["x"]), float(pspec["y"])
            pt_obj = tr_pts.transform(QgsPointXY(px_in, py_in)) if tr_pts else QgsPointXY(px_in, py_in)
            lx, ly = float(pt_obj.x()), float(pt_obj.y())
            if "z" in pspec and pspec["z"] is not None:
                u_p = (((lx - ext.xMinimum()) / ew) - 0.5) * ax_s
                v_p = (((ly - ext.yMinimum()) / eh) - 0.5) * ay_s
                zn_p = max(0.0, min(1.0, (float(pspec["z"]) - z_min) / (z_max - z_min))) * mesh_z_gain
                rx_p = u_p * cos_h - v_p * sin_h
                ry_p = u_p * sin_h + v_p * cos_h
                depth_p = 2.5 - ry_p * cos_p
                persp_p = (2.15 * zf) / max(depth_p, 0.5)
                sx = W * 0.5 + rx_p * (W * 0.80) * persp_p
                sy = H * cy_frac - (ry_p * sin_p + zn_p * cos_p) * (W * 0.80) * persp_p
            else:
                sx, sy, _, _ = _proj_terrain(lx, ly, 0.0)
            out_pts.append({
                "name": str(pspec.get("name", "")),
                "px": [round(sx, 1), round(sy, 1)],
                "norm": [round(sx / W, 5), round(sy / H, 5)],
                "in_frame": bool(0 <= sx <= W and 0 <= sy <= H),
            })
        res["projected_points"] = out_pts
    return res


# ---------------------------------------------------------------- Oguzhan Kose portfolio primitives
@tool(
    "Apply multi-layer luminous glow/bloom symbology to a Point or Line vector layer "
    "(bioluminescent deep-sea records, glowing night venues, hilltop beacons, sunset mosques, "
    "additive shipping corridors, or tropical cyclone tracks). Optionally sets additive/screen blend mode.",
    {
        "layer": S("string", "Point or Line vector layer name or id"),
        "color": S("string", "glow hue, e.g. '#38bdf8' (bioluminescent cyan), '#f59e0b' (amber beacon), '#fb7185' (neon rose)"),
        "core_color": S("string", "bright center core colour, default '#ffffff'"),
        "size": S("number", "core point size or line width mm, default 1.6"),
        "glow_spread": S("number", "outer halo multiplier, default 4.2"),
        "rings": S("integer", "number of concentric soft bloom rings (2..5), default 3"),
        "opacity": S("number", "overall layer opacity 0..1, default 0.92"),
        "blend_mode": S("string", "optional layer blend mode, e.g. 'addition', 'screen', or 'normal' (default 'screen')"),
    },
)
def style_glow(
    layer,
    color="#38bdf8",
    core_color="#ffffff",
    size=1.6,
    glow_spread=4.2,
    rings=3,
    opacity=0.92,
    blend_mode="screen",
):
    lyr = _layer(layer)
    if not isinstance(lyr, QgsVectorLayer):
        raise ValueError(f"Layer '{lyr.name()}' is not a vector layer.")
    gtype = lyr.geometryType()
    n_rings = max(2, min(5, int(rings or 3)))
    base_sz = max(0.2, float(size or 1.6))
    spread = max(1.5, float(glow_spread or 4.2))
    gc = QColor(color)
    cc = QColor(core_color or "#ffffff")

    if gtype == Qgis.GeometryType.Point:
        sym = QgsMarkerSymbol()
        sym.deleteSymbolLayer(0)
        for i in range(n_rings, 0, -1):
            t = i / float(n_rings)
            r_sz = base_sz * (1.0 + (spread - 1.0) * t)
            alpha = int(round(255 * (0.09 + 0.24 * (1.0 - t))))
            sl = QgsSimpleMarkerSymbolLayer.create({
                "name": "circle",
                "color": f"{gc.red()},{gc.green()},{gc.blue()},{alpha}",
                "outline_style": "no",
                "size": f"{r_sz:.2f}",
            })
            sym.appendSymbolLayer(sl)
        core = QgsSimpleMarkerSymbolLayer.create({
            "name": "circle",
            "color": f"{cc.red()},{cc.green()},{cc.blue()},245",
            "outline_color": f"{gc.red()},{gc.green()},{gc.blue()},220",
            "outline_width": f"{base_sz * 0.22:.2f}",
            "size": f"{base_sz:.2f}",
        })
        sym.appendSymbolLayer(core)
    elif gtype == Qgis.GeometryType.Line:
        sym = QgsLineSymbol()
        sym.deleteSymbolLayer(0)
        for i in range(n_rings, 0, -1):
            t = i / float(n_rings)
            w = base_sz * (1.0 + (spread - 1.0) * t)
            alpha = int(round(255 * (0.08 + 0.22 * (1.0 - t))))
            sl = QgsSimpleLineSymbolLayer(QColor(gc.red(), gc.green(), gc.blue(), alpha), w)
            sl.setPenCapStyle(Qt.PenCapStyle.RoundCap)
            sl.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
            sym.appendSymbolLayer(sl)
        core = QgsSimpleLineSymbolLayer(QColor(cc.red(), cc.green(), cc.blue(), 235), max(0.18, base_sz * 0.45))
        core.setPenCapStyle(Qt.PenCapStyle.RoundCap)
        core.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
        sym.appendSymbolLayer(core)
    else:
        raise ValueError(f"style_glow supports Point and Line layers, got '{lyr.name()}'.")

    lyr.setRenderer(QgsSingleSymbolRenderer(sym))
    if opacity is not None:
        lyr.setOpacity(max(0.0, min(1.0, float(opacity))))
    if blend_mode:
        lyr.setBlendMode(resolve_blend_mode(blend_mode))
    lyr.triggerRepaint()
    _iface().layerTreeView().refreshLayerSymbology(lyr.id())
    return {"layer": lyr.name(), "color": color, "rings": n_rings, "blend_mode": blend_mode}


@tool(
    "Style a Point or Line layer with Flannery perceptual proportional symbol scaling "
    "(e.g. power-capacity ink circles, fireball energy circles, or tonnage-scaled flow lines) "
    "using QGIS data-defined size/width expressions.",
    {
        "layer": S("string", "Point or Line vector layer name or id"),
        "field": S("string", "numeric attribute controlling symbol size/width"),
        "min_size": S("number", "minimum symbol size/width mm, default 1.5"),
        "max_size": S("number", "maximum symbol size/width mm, default 14.0"),
        "exponent": S("number", "perceptual scaling exponent (0.57 = Flannery area perception, 0.5 = mathematical area, 1.0 = linear), default 0.57"),
        "color": S("string", "fill/stroke colour, default '#111827'"),
        "outline_color": S("string", "outline colour, default '#f7f5ef'"),
        "outline_width": S("number", "outline width mm, default 0.35"),
        "hollow": S("boolean", "render as crisp hollow rings instead of solid filled circles, default false"),
        "opacity": S("number", "0..1, default 0.85"),
    },
)
def style_proportional(
    layer,
    field,
    min_size=1.5,
    max_size=14.0,
    exponent=0.57,
    color="#111827",
    outline_color="#f7f5ef",
    outline_width=0.35,
    hollow=False,
    opacity=0.85,
):
    from qgis.core import QgsProperty, QgsSymbolLayer

    lyr = _layer(layer)
    if not isinstance(lyr, QgsVectorLayer):
        raise ValueError(f"Layer '{lyr.name()}' is not a vector layer.")
    idx = lyr.fields().indexFromName(field)
    if idx < 0:
        raise ValueError(f"Field {field!r} not found in '{lyr.name()}'.")

    vals = []
    for ft in lyr.getFeatures():
        v = ft[field]
        if v is not None:
            try:
                fv = float(v)
                if not math.isnan(fv) and not math.isinf(fv):
                    vals.append(fv)
            except Exception as exc:
                LOGGER.debug(f"Skipping non-numeric value {v!r} in field {field!r}: {exc}")
    if not vals:
        raise ValueError(f"Field {field!r} has no numeric values in '{lyr.name()}'.")
    vmin, vmax = min(vals), max(vals)
    if vmax <= vmin:
        vmax = vmin + 1.0

    expr = (
        f"scale_exp(coalesce(\"{field}\", {vmin}), {vmin}, {vmax}, "
        f"{float(min_size)}, {float(max_size)}, {float(exponent)})"
    )
    gtype = lyr.geometryType()
    if gtype == Qgis.GeometryType.Point:
        props = {
            "name": "circle",
            "color": "0,0,0,0" if hollow else QColor(color).name(),
            "outline_color": QColor(color if hollow else outline_color).name(),
            "outline_width": str(float(outline_width or 0.45)),
            "size": str(float(min_size)),
        }
        sl = QgsSimpleMarkerSymbolLayer.create(props)
        sl.setDataDefinedProperty(QgsSymbolLayer.Property.PropertySize, QgsProperty.fromExpression(expr))
        sym = QgsMarkerSymbol([sl])
    elif gtype == Qgis.GeometryType.Line:
        sl = QgsSimpleLineSymbolLayer(QColor(color), float(min_size))
        sl.setPenCapStyle(Qt.PenCapStyle.RoundCap)
        sl.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
        sl.setDataDefinedProperty(QgsSymbolLayer.Property.PropertyStrokeWidth, QgsProperty.fromExpression(expr))
        sym = QgsLineSymbol([sl])
    else:
        raise ValueError(f"style_proportional supports Point and Line layers, got '{lyr.name()}'.")

    sym.setOpacity(max(0.0, min(1.0, float(opacity))))
    lyr.setRenderer(QgsSingleSymbolRenderer(sym))
    lyr.triggerRepaint()
    _iface().layerTreeView().refreshLayerSymbology(lyr.id())
    return {"layer": lyr.name(), "field": field, "min_val": vmin, "max_val": vmax, "expression": expr}


@tool(
    "Generate a hexagonal binning grid (for 2D hex choropleths like Istanbul Rainfall or 3D extruded "
    "hex columns like 50 Years of Urbanization) over a target extent or boundary polygon, with optional "
    "automatic aggregation of point counts/sums OR raster zonal mean/sum into each hexagon.",
    {
        "output_name": S("string", "name for the output hexagon layer, default 'hexbin_grid'"),
        "hex_size": S("number", "hexagon spacing in project CRS units (e.g. 500 or 1000 meters in UTM)"),
        "extent_layer": S("string", "layer defining the grid extent"),
        "bbox": S("array", "optional [xmin, ymin, xmax, ymax] in project CRS (or WGS84)", items={"type": "number"}),
        "clip_layer": S("string", "optional polygon boundary to clip hexagons cleanly to coastline/border"),
        "point_layer": S("string", "optional point layer to count (and optionally sum point_value_field) per hexagon"),
        "point_value_field": S("string", "optional numeric field on point_layer to sum/average per hexagon"),
        "raster_layer": S("string", "optional raster layer to aggregate (mean & sum) into each hexagon via zonal stats"),
        "drop_empty": S("boolean", "when point_layer is given, drop hexagons with 0 points, default true"),
    },
)
def create_hexbin_grid(
    output_name="hexbin_grid",
    hex_size=1000.0,
    extent_layer=None,
    bbox=None,
    clip_layer=None,
    point_layer=None,
    point_value_field=None,
    raster_layer=None,
    drop_empty=True,
):
    import processing
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsSpatialIndex
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    p = QgsProject.instance()
    crs = p.crs()
    ext = None
    if bbox:
        b = QgsRectangle(*[float(v) for v in bbox])
        if not crs.isGeographic() and abs(b.xMinimum()) <= 180 and abs(b.xMaximum()) <= 180 and abs(b.yMinimum()) <= 90 and abs(b.yMaximum()) <= 90:
            ext = _safe_transform_extent(b, QgsCoordinateReferenceSystem("EPSG:4326"), crs, p)
        else:
            ext = b
    elif extent_layer:
        el = _layer(extent_layer)
        ext = _safe_transform_extent(el.extent(), el.crs(), crs, p)
    elif clip_layer:
        cl = _layer(clip_layer)
        ext = _safe_transform_extent(cl.extent(), cl.crs(), crs, p)
    elif point_layer:
        pl = _layer(point_layer)
        ext = _safe_transform_extent(pl.extent(), pl.crs(), crs, p)
    elif raster_layer:
        rl = _layer(raster_layer)
        ext = _safe_transform_extent(rl.extent(), rl.crs(), crs, p)
    if not _is_valid_extent(ext):
        raise ValueError("Provide extent_layer, bbox, clip_layer, point_layer, or raster_layer for create_hexbin_grid.")

    ext_str = f"{ext.xMinimum()},{ext.xMaximum()},{ext.yMinimum()},{ext.yMaximum()} [{crs.authid() or crs.toProj()}]"
    raw_hex = _project_scratch_file(f"{output_name}_raw", ".gpkg")
    processing.run("native:creategrid", {
        "TYPE": 4,  # Hexagon
        "EXTENT": ext_str,
        "HSPACING": float(hex_size),
        "VSPACING": float(hex_size),
        "HOVERLAY": 0.0,
        "VOVERLAY": 0.0,
        "CRS": crs,
        "OUTPUT": raw_hex,
    })

    cur_path = raw_hex
    if clip_layer:
        clipped_path = _project_scratch_file(f"{output_name}_clip", ".gpkg")
        processing.run("native:clip", {
            "INPUT": cur_path,
            "OVERLAY": _layer(clip_layer),
            "OUTPUT": clipped_path,
        })
        cur_path = clipped_path

    if raster_layer:
        zonal_path = _project_scratch_file(f"{output_name}_zonal", ".gpkg")
        processing.run("native:zonalstatisticsfb", {
            "INPUT": cur_path,
            "INPUT_RASTER": _layer(raster_layer),
            "RASTER_BAND": 1,
            "COLUMN_PREFIX": "val_",
            "STATISTICS": [2, 1],  # Mean, Sum
            "OUTPUT": zonal_path,
        })
        cur_path = zonal_path

    add_vector_layer(cur_path, name=output_name)
    hex_lyr = _layer(output_name)

    if point_layer:
        plyr = _layer(point_layer)
        tr = QgsCoordinateTransform(plyr.crs(), hex_lyr.crs(), p) if plyr.crs() != hex_lyr.crs() else None
        pts_data = []
        pt_index = QgsSpatialIndex()
        for pid, pft in enumerate(plyr.getFeatures()):
            g = pft.geometry()
            if g.isNull() or g.isEmpty():
                continue
            pt = g.centroid().asPoint()
            if tr:
                try:
                    pt = tr.transform(pt)
                except Exception as exc:
                    LOGGER.debug(f"Skipping out-of-range hexbin point transform on feature {pft.id()}: {exc}")
                    pt = None
            if pt is None:
                continue
            val = 1.0
            if point_value_field and pft[point_value_field] is not None:
                try:
                    val = float(pft[point_value_field])
                except Exception:  # nosec B110
                    val = 0.0
            idx_id = len(pts_data)
            pts_data.append((pt, val))
            tmp_f = QgsFeature(idx_id)
            tmp_f.setGeometry(QgsGeometry.fromPointXY(pt))
            pt_index.addFeature(tmp_f)

        hex_lyr.startEditing()
        new_fields = [QgsField("pt_count", QMetaType.Type.Int)]
        if point_value_field:
            new_fields.append(QgsField("val_sum", QMetaType.Type.Double))
        hex_lyr.dataProvider().addAttributes(new_fields)
        hex_lyr.updateFields()
        idx_cnt = hex_lyr.fields().indexFromName("pt_count")
        idx_sum = hex_lyr.fields().indexFromName("val_sum") if point_value_field else -1

        to_del = []
        for hft in hex_lyr.getFeatures():
            hg = hft.geometry()
            hb = hg.boundingBox()
            cnt = 0
            vsum = 0.0
            for cid in pt_index.intersects(hb):
                pt, val = pts_data[cid]
                if hg.contains(QgsGeometry.fromPointXY(pt)):
                    cnt += 1
                    vsum += val
            if drop_empty and cnt == 0:
                to_del.append(hft.id())
            else:
                hex_lyr.changeAttributeValue(hft.id(), idx_cnt, cnt)
                if idx_sum >= 0:
                    hex_lyr.changeAttributeValue(hft.id(), idx_sum, round(vsum, 3))
        if to_del:
            hex_lyr.deleteFeatures(to_del)
        hex_lyr.commitChanges()

    return {
        "layer": hex_lyr.name(),
        "hex_size": float(hex_size),
        "feature_count": hex_lyr.featureCount(),
        "fields": hex_lyr.fields().names(),
    }


@tool(
    "Create smooth curved Bezier flow arcs OR tightly bundled Catmull-Rom spline ropes passing through "
    "choke waypoints (e.g. braided shipping streams squeezing through the 700 m Bosphorus strait). "
    "Auto-loads as a LineString layer ready for style_proportional, style_rule_based, or style_glow.",
    {
        "layer_name": S("string", "output line layer name, default 'flow_lines'"),
        "flows": S(
            "array",
            "list of flow dicts: {from: [x, y], to: [x, y], waypoints?: [[x,y],...], weight?, category?, label?, curvature?}",
            items={"type": "object"},
        ),
        "mode": S("string", "'bezier' (default) | 'bundled' (Catmull-Rom silk bundles pinched through waypoints)"),
        "waypoints": S("array", "shared ordered [[x, y], ...] choke-point waypoints when mode='bundled'", items={"type": "array"}),
        "spread": S("number", "open-end lateral jitter spread for mode='bundled' (default 0.35)"),
        "strands": S("integer", "total bundled strands generated when mode='bundled' with shared waypoints (default 80)"),
        "crs": S("string", "CRS of coordinates, default 'EPSG:4326'"),
        "segments": S("integer", "curve smoothness vertices per arc, default 36"),
    },
)
def create_flow_lines(layer_name="flow_lines", flows=None, mode="bezier", waypoints=None, spread=0.35, strands=80, crs="EPSG:4326", segments=36):
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    if not flows and not (str(mode).lower() == "bundled" and waypoints and len(waypoints) >= 2):
        raise ValueError("flows must be a non-empty list of {from: [x, y], to: [x, y], ...} dicts (or supply waypoints for mode='bundled').")

    def _catmull_rom(ctrl_pts, n_sub=12):
        ext = [ctrl_pts[0]] + list(ctrl_pts) + [ctrl_pts[-1]]
        out = []
        for i in range(1, len(ext) - 2):
            p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
            for s in range(n_sub):
                t = s / float(n_sub)
                t2, t3 = t * t, t * t * t
                x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                out.append(QgsPointXY(x, y))
        out.append(QgsPointXY(ctrl_pts[-1][0], ctrl_pts[-1][1]))
        return out

    n_seg = max(8, min(120, int(segments or 36)))
    mem = QgsVectorLayer(f"LineString?crs={crs}", layer_name, "memory")
    dp = mem.dataProvider()
    dp.addAttributes([
        QgsField("weight", QMetaType.Type.Double),
        QgsField("category", QMetaType.Type.QString),
        QgsField("label", QMetaType.Type.QString),
    ])
    mem.updateFields()

    feats = []
    if str(mode or "bezier").strip().lower() == "bundled":
        n_sub = max(6, int(n_seg / max(1, len(waypoints or (flows[0].get("waypoints", []) if flows else [])) or 3)))
        if waypoints and len(waypoints) >= 2 and not flows:
            n_st = max(4, int(strands or 80))
            sp = float(spread or 0.35)
            n_wp = len(waypoints)
            for si in range(n_st):
                t = (si / float(max(1, n_st - 1))) - 0.5
                ctrl = []
                for wi, wp in enumerate(waypoints):
                    # Pinch tightly at interior choke waypoints (0.04x..0.12x) and fan gracefully at ends
                    pinch = 1.0 if wi in (0, n_wp - 1) else (0.06 if (0 < wi < n_wp - 1 and abs(wi - n_wp // 2) <= 1) else 0.35)
                    dx_w = (waypoints[min(n_wp - 1, wi + 1)][0] - waypoints[max(0, wi - 1)][0])
                    dy_w = (waypoints[min(n_wp - 1, wi + 1)][1] - waypoints[max(0, wi - 1)][1])
                    dl = math.hypot(dx_w, dy_w) or 1.0
                    nx, ny = -dy_w / dl, dx_w / dl
                    off = t * sp * pinch
                    ctrl.append((float(wp[0]) + nx * off, float(wp[1]) + ny * off))
                ft = QgsFeature(mem.fields())
                ft.setGeometry(QgsGeometry.fromPolylineXY(_catmull_rom(ctrl, n_sub=n_sub)))
                ft["weight"] = 2.0 if (si % 3 != 0) else 1.2
                ft["category"] = "primary" if (si % 3 != 0) else "secondary"
                ft["label"] = f"strand_{si}"
                feats.append(ft)
        else:
            for item in flows:
                wps = item.get("waypoints") or waypoints or []
                p0 = item.get("from") or item.get("origin")
                p1 = item.get("to") or item.get("dest") or item.get("destination")
                ctrl = []
                if p0:
                    ctrl.append((float(p0[0]), float(p0[1])))
                for wp in wps:
                    ctrl.append((float(wp[0]), float(wp[1])))
                if p1:
                    ctrl.append((float(p1[0]), float(p1[1])))
                if len(ctrl) < 2:
                    continue
                ft = QgsFeature(mem.fields())
                ft.setGeometry(QgsGeometry.fromPolylineXY(_catmull_rom(ctrl, n_sub=n_sub)))
                ft["weight"] = float(item.get("weight", 1.0))
                ft["category"] = str(item.get("category", ""))
                ft["label"] = str(item.get("label", ""))
                feats.append(ft)
    else:
        for item in flows:
            p0 = item.get("from") or item.get("origin")
            p1 = item.get("to") or item.get("dest") or item.get("destination")
            if not p0 or not p1 or len(p0) < 2 or len(p1) < 2:
                continue
            x0, y0 = float(p0[0]), float(p0[1])
            x1, y1 = float(p1[0]), float(p1[1])
            dx, dy = x1 - x0, y1 - y0
            curv = float(item.get("curvature", 0.22))
            cx = (x0 + x1) * 0.5 - dy * curv
            cy = (y0 + y1) * 0.5 + dx * curv

            pts = []
            for k in range(n_seg + 1):
                t = k / float(n_seg)
                mt = 1.0 - t
                bx = mt * mt * x0 + 2.0 * mt * t * cx + t * t * x1
                by = mt * mt * y0 + 2.0 * mt * t * cy + t * t * y1
                pts.append(QgsPointXY(bx, by))

            ft = QgsFeature(mem.fields())
            ft.setGeometry(QgsGeometry.fromPolylineXY(pts))
            ft["weight"] = float(item.get("weight", 1.0))
            ft["category"] = str(item.get("category", ""))
            ft["label"] = str(item.get("label", ""))
            feats.append(ft)

    dp.addFeatures(feats)
    mem.updateExtents()

    out_gpkg = _project_scratch_file(layer_name, ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = layer_name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, QgsProject.instance().transformContext(), opts)
    add_vector_layer(out_gpkg, name=layer_name)
    return {"layer": layer_name, "flows_created": len(feats), "crs": crs}


# ---------------------------------------------------------------- custom non-standard mathematical projections
_GOODE_NORTH_LOBES = (
    (-180.0, -40.0, -100.0),
    (-40.0, 180.0, 30.0),
)
_GOODE_SOUTH_LOBES = (
    (-180.0, -100.0, -160.0),
    (-100.0, -20.0, -60.0),
    (-20.0, 80.0, 20.0),
    (80.0, 180.0, 140.0),
)
# 3-lobe orange-peel Miller projection cut at 170°W, 25°W, 100°E (Meteorites NULL layout)
_MILLER_PEEL_LOBES = (
    (-170.0, -25.0, -97.5),
    (-25.0, 100.0, 37.5),
    (100.0, 190.0, 145.0),
)


def _miller_peel_xy(lon_deg, lat_deg, c_lon_deg):
    """Single-lobe orange-peel Miller cylindrical (|lat|<=40° straight, >40° tapered to V-cracks)."""
    R = 6371000.0
    d_lo = float(lon_deg) - float(c_lon_deg)
    if d_lo > 180.0:
        d_lo -= 360.0
    elif d_lo < -180.0:
        d_lo += 360.0
    lam = math.radians(d_lo)
    lam_c = math.radians(float(c_lon_deg))
    la = max(-86.0, min(86.0, float(lat_deg)))
    phi = math.radians(la)
    y = 1.25 * math.log(math.tan(math.pi * 0.25 + 0.4 * phi))
    if abs(la) <= 40.0:
        taper = 1.0
    else:
        t_p = (abs(la) - 40.0) / 46.0
        taper = max(0.06, 1.0 - 0.88 * (t_p ** 1.15))
    return R * (lam_c + lam * taper), R * y


def _miller_peel_select_lobe(lon_deg):
    lo_w = float(lon_deg)
    if lo_w < -170.0:
        lo_w += 360.0
    for lo, hi, c in _MILLER_PEEL_LOBES:
        if lo <= lo_w <= hi:
            return lo, hi, c
    return _MILLER_PEEL_LOBES[-1]


def _mollweide_theta(phi):
    """Solve 2*theta + sin(2*theta) = pi*sin(phi) via Newton iteration."""
    if abs(phi) >= math.pi * 0.5 - 1e-9:
        return math.copysign(math.pi * 0.5, phi)
    target = math.pi * math.sin(phi)
    th = phi
    for _ in range(10):
        d = (2.0 * th + math.sin(2.0 * th) - target) / max(2.0 + 2.0 * math.cos(2.0 * th), 1e-8)
        th -= d
        if abs(d) < 1e-9:
            break
    return th


def _goode_lobe_xy(lon_deg, lat_deg, c_lon_deg):
    """Single-lobe Interrupted Goode Homolosine (Sinusoidal <= 40.733°, Mollweide above)."""
    R = 6371000.0
    lam = math.radians(float(lon_deg) - float(c_lon_deg))
    lam_c = math.radians(float(c_lon_deg))
    phi = math.radians(max(-89.9, min(89.9, float(lat_deg))))
    phi_join = math.radians(40.73661)
    if abs(phi) <= phi_join:
        return R * (lam_c + lam * math.cos(phi)), R * phi
    th = _mollweide_theta(phi)
    y_off = math.copysign(0.05280352745, phi)
    x = lam_c + (2.0 * math.sqrt(2.0) / math.pi) * lam * math.cos(th)
    y = math.sqrt(2.0) * math.sin(th) - y_off
    return R * x, R * y


def _goode_select_lobe(lon_deg, lat_deg):
    lobes = _GOODE_NORTH_LOBES if lat_deg >= 0.0 else _GOODE_SOUTH_LOBES
    for lo, hi, c in lobes:
        if lo <= lon_deg <= hi:
            return lo, hi, c
    return lobes[-1]


def _equal_earth_xy(lon_deg, lat_deg, lon_0=0.0):
    """Analytic Equal Earth (Savric et al. 2018) at arbitrary central meridian lon_0."""
    R = 6371000.0
    A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
    dlon = ((float(lon_deg) - float(lon_0) + 180.0) % 360.0) - 180.0
    lam = math.radians(dlon)
    phi = math.radians(max(-89.95, min(89.95, float(lat_deg))))
    sin_th = (math.sqrt(3.0) * 0.5) * math.sin(phi)
    th = math.asin(max(-1.0, min(1.0, sin_th)))
    t2 = th * th
    t6 = t2 * t2 * t2
    x = (2.0 * math.sqrt(3.0) * lam * math.cos(th)) / (3.0 * (9.0 * A4 * t6 * t2 + 7.0 * A3 * t6 + 3.0 * A2 * t2 + A1))
    y = th * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))
    return R * x, R * y


def _ortho_hemi_xy(lon_deg, lat_deg, lon_0=0.0, lat_0=0.0):
    """Orthographic hemisphere projection returning (x, y, cos_c visibility)."""
    R = 6371000.0
    lam = math.radians(float(lon_deg))
    lam0 = math.radians(float(lon_0))
    phi = math.radians(max(-89.95, min(89.95, float(lat_deg))))
    phi0 = math.radians(max(-89.95, min(89.95, float(lat_0))))
    dlam = lam - lam0
    cos_c = math.sin(phi0) * math.sin(phi) + math.cos(phi0) * math.cos(phi) * math.cos(dlam)
    x = math.cos(phi) * math.sin(dlam)
    y = math.cos(phi0) * math.sin(phi) - math.sin(phi0) * math.cos(phi) * math.cos(dlam)
    return R * x, R * y, cos_c


def _custom_project_xy(lon_deg, lat_deg, projection, lon_0=0.0, lat_0=0.0):
    """Map WGS84 (lon_deg, lat_deg) -> custom planar (x, y) in meters (R = 6,371,000 m)."""
    R = 6371000.0
    dlon = ((float(lon_deg) - float(lon_0) + 180.0) % 360.0) - 180.0
    lam = math.radians(dlon)
    phi = math.radians(max(-89.9, min(89.9, float(lat_deg))))
    p = str(projection or "berghaus_star").strip().lower()

    if p == "equal_earth":
        return _equal_earth_xy(lon_deg, lat_deg, lon_0=lon_0)

    if p == "goode_interrupted":
        _, _, c_lon = _goode_select_lobe(dlon, float(lat_deg))
        return _goode_lobe_xy(dlon, float(lat_deg), c_lon)

    if p == "miller_peel_3lobe":
        _, _, c_lon = _miller_peel_select_lobe(float(lon_deg))
        return _miller_peel_xy(float(lon_deg), float(lat_deg), c_lon)

    if p == "orthographic_hemi":
        x, y, _ = _ortho_hemi_xy(lon_deg, lat_deg, lon_0=lon_0, lat_0=lat_0)
        return x, y

    if p == "berghaus_star":
        rho = (math.pi * 0.5) - phi
        if phi >= 0.0:
            return R * rho * math.sin(lam), -R * rho * math.cos(lam)
        sec = int(math.floor((dlon + 180.0) / 72.0)) % 5
        lam_c = math.radians(-144.0 + sec * 72.0)
        t = (-phi) / (math.pi * 0.5)
        tip_r = math.pi * 1.18
        r_eq = math.pi * 0.5
        x_eq, y_eq = r_eq * math.sin(lam), -r_eq * math.cos(lam)
        x_tip, y_tip = tip_r * math.sin(lam_c), -tip_r * math.cos(lam_c)
        return R * (x_eq * (1.0 - t) + x_tip * t), R * (y_eq * (1.0 - t) + y_tip * t)

    if p == "armadillo":
        tilt = math.radians(20.0)
        x = (1.0 + math.cos(phi)) * math.sin(lam * 0.5)
        y = ((1.0 + math.sin(tilt) - math.cos(tilt)) * 0.5
             + math.sin(phi) * math.cos(tilt)
             - (1.0 + math.cos(phi)) * math.sin(tilt) * math.cos(lam * 0.5))
        return R * x * 1.35, R * y * 1.35

    if p == "heart_cordiform":
        rho = max(1e-5, (math.pi * 0.5) - phi)
        theta = (lam * math.cos(phi)) / rho
        return R * rho * math.sin(theta), -R * rho * math.cos(theta)

    if p == "polyhedral_diamond":
        s = math.sin(phi)
        y = s * (math.pi * 0.5)
        x = (lam / math.pi) * (math.pi * 0.5 - abs(y)) * 1.85
        return R * x, R * y

    # Default / "authagraph_approx": oblique polyhedral-style unfolding evocative of Narukawa layout
    # (Antarctica far left, Americas upper-left, Eurasia central-right, Australia far right)
    obl = math.radians(-38.0)
    sin_p2 = math.sin(phi) * math.cos(obl) - math.cos(phi) * math.sin(obl) * math.cos(lam)
    phi2 = math.asin(max(-1.0, min(1.0, sin_p2)))
    lam2 = math.atan2(
        math.cos(phi) * math.sin(lam),
        math.sin(phi) * math.sin(obl) + math.cos(phi) * math.cos(obl) * math.cos(lam),
    )
    x = lam2 * (1.0 - 0.12 * (phi2 / (math.pi * 0.5)) ** 2) * 1.15
    y = math.sin(phi2) * (math.pi * 0.62)
    return R * x, R * y


@tool(
    "Warp any vector layer (and optionally generate a matching custom graticule and outer ocean silhouette frame) "
    "into a bespoke non-standard or analytical world projection: "
    "'equal_earth' (analytical Equal Earth at any lon_0), "
    "'goode_interrupted' (6-lobe Interrupted Goode Homolosine with clean lobe clipping), "
    "'miller_peel_3lobe' (3-lobe orange-peel Miller cut at 170°W/25°W/100°E with tapered polar V-cracks), "
    "'orthographic_hemi' (clean clipped orthographic globe hemisphere centered at lon_0, lat_0), "
    "'authagraph_approx' (rectangular polyhedral-inspired unfolding), "
    "'berghaus_star' (5-pointed azimuthal star world map), "
    "'armadillo' (Erwin Raisz curved 3D torus-slice world map), "
    "'heart_cordiform' (Stab-Werner heart-shaped world map), or "
    "'polyhedral_diamond' (rhombic diamond unfolding).",
    {
        "projection": S("string", "'equal_earth' | 'goode_interrupted' | 'miller_peel_3lobe' | 'orthographic_hemi' | 'authagraph_approx' | 'berghaus_star' | 'armadillo' | 'heart_cordiform' | 'polyhedral_diamond'"),
        "layer": S("string", "optional input vector layer to warp (omit to generate only the custom graticule/frame)"),
        "output_name": S("string", "output warped layer name"),
        "lon_0": S("number", "central meridian degrees (e.g. 140 for Pacific/AuthaGraph, 65 for Indian Ocean), default 0"),
        "lat_0": S("number", "central latitude degrees (used by orthographic_hemi), default 0"),
        "include_graticule": S("boolean", "also create a matching custom curved graticule layer, default true"),
        "include_ocean_frame": S("boolean", "also create a curved outer ocean silhouette polygon layer (ocean_frame_<proj>), default false"),
        "graticule_step_lon": S("number", "graticule meridian interval degrees, default 30"),
        "graticule_step_lat": S("number", "graticule parallel interval degrees, default 15"),
    },
)
def reproject_custom_projection(
    projection="berghaus_star",
    layer=None,
    output_name=None,
    lon_0=0.0,
    lat_0=0.0,
    include_graticule=True,
    include_ocean_frame=False,
    graticule_step_lon=30.0,
    graticule_step_lat=15.0,
):
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    p_key = str(projection or "berghaus_star").strip().lower()
    p_inst = QgsProject.instance()
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    created = {}

    def _warp_pt(x_deg, y_deg, c_lon_override=None):
        if p_key == "goode_interrupted" and c_lon_override is not None:
            return _goode_lobe_xy(x_deg, y_deg, c_lon_override)
        return _custom_project_xy(x_deg, y_deg, p_key, lon_0=lon_0, lat_0=lat_0)

    def _warp_ring(ring_pts, c_lon_override=None):
        return [QgsPointXY(*_warp_pt(pt.x(), pt.y(), c_lon_override=c_lon_override)) for pt in ring_pts]

    if layer:
        src = _layer(layer)
        if not isinstance(src, QgsVectorLayer):
            raise ValueError(f"Layer '{src.name()}' is not a vector layer.")
        tr_to_wgs = QgsCoordinateTransform(src.crs(), wgs84, p_inst) if src.crs() != wgs84 else None
        gtype = src.geometryType()
        gstr = {
            Qgis.GeometryType.Point: "MultiPoint",
            Qgis.GeometryType.Line: "MultiLineString",
            Qgis.GeometryType.Polygon: "MultiPolygon",
        }.get(gtype, "MultiPolygon")

        out_nm = output_name or f"{src.name()}_{p_key}"
        mem = QgsVectorLayer(f"{gstr}?crs=EPSG:3857", out_nm, "memory")
        dp = mem.dataProvider()
        dp.addAttributes(list(src.fields()))
        mem.updateFields()

        all_goode_lobes = [
            (lo, hi, 0.0, 90.0, c) for lo, hi, c in _GOODE_NORTH_LOBES
        ] + [
            (lo, hi, -90.0, 0.0, c) for lo, hi, c in _GOODE_SOUTH_LOBES
        ]

        new_feats = []
        for ft in src.getFeatures():
            g = QgsGeometry(ft.geometry())
            if g.isNull() or g.isEmpty():
                continue
            if tr_to_wgs:
                g.transform(tr_to_wgs)

            if p_key == "miller_peel_3lobe":
                if gtype == Qgis.GeometryType.Point:
                    pts = g.asMultiPoint() if g.isMultipart() else [g.asPoint()]
                    wpts = []
                    for pt in pts:
                        _, _, c_l = _miller_peel_select_lobe(float(pt.x()))
                        wpts.append(QgsPointXY(*_miller_peel_xy(float(pt.x()), float(pt.y()), c_l)))
                    if not wpts:
                        continue
                    wg = QgsGeometry.fromMultiPointXY(wpts)
                elif gtype == Qgis.GeometryType.Line:
                    g = g.densifyByDistance(2.5)
                    lines = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
                    wlines = []
                    for ln in lines:
                        seg, prev_c = [], None
                        for pt in ln:
                            _, _, c_l = _miller_peel_select_lobe(float(pt.x()))
                            wx, wy = _miller_peel_xy(float(pt.x()), float(pt.y()), c_l)
                            if prev_c is not None and (c_l != prev_c or math.hypot(wx - seg[-1].x(), wy - seg[-1].y()) > 4.2e6):
                                if len(seg) >= 2:
                                    wlines.append(seg)
                                seg = []
                            seg.append(QgsPointXY(wx, wy))
                            prev_c = c_l
                        if len(seg) >= 2:
                            wlines.append(seg)
                    if not wlines:
                        continue
                    wg = QgsGeometry.fromMultiPolylineXY(wlines)
                else:
                    wpolys = []
                    for lo, hi, c_l in _MILLER_PEEL_LOBES:
                        clips = []
                        if hi > 180.0:
                            clips.append(QgsGeometry.fromRect(QgsRectangle(lo + 0.01, -86.0, 179.99, 86.0)))
                            clips.append(QgsGeometry.fromRect(QgsRectangle(-179.99, -86.0, hi - 360.0 - 0.01, 86.0)))
                        else:
                            clips.append(QgsGeometry.fromRect(QgsRectangle(lo + 0.01, -86.0, hi - 0.01, 86.0)))
                        for clip_box in clips:
                            inter = g.intersection(clip_box)
                            if inter.isNull() or inter.isEmpty():
                                continue
                            inter = inter.densifyByDistance(2.5)
                            if inter.type() != Qgis.GeometryType.Polygon:
                                continue
                            polys = inter.asMultiPolygon() if inter.isMultipart() else [inter.asPolygon()]
                            for poly in polys:
                                wrings = []
                                for r in poly:
                                    if len(r) < 4:
                                        continue
                                    wr = [QgsPointXY(*_miller_peel_xy(float(pt.x()), float(pt.y()), c_l)) for pt in r]
                                    if max(math.hypot(wr[i + 1].x() - wr[i].x(), wr[i + 1].y() - wr[i].y()) for i in range(len(wr) - 1)) <= 4.5e6:
                                        wrings.append(wr)
                                if wrings:
                                    wpolys.append(wrings)
                    if not wpolys:
                        continue
                    wg = QgsGeometry.fromMultiPolygonXY(wpolys)
            elif p_key == "goode_interrupted":
                if gtype == Qgis.GeometryType.Point:
                    pts = g.asMultiPoint() if g.isMultipart() else [g.asPoint()]
                    wpts = []
                    for pt in pts:
                        dlon = ((float(pt.x()) - float(lon_0) + 180.0) % 360.0) - 180.0
                        _, _, c_l = _goode_select_lobe(dlon, float(pt.y()))
                        wpts.append(QgsPointXY(*_goode_lobe_xy(dlon, float(pt.y()), c_l)))
                    if not wpts:
                        continue
                    wg = QgsGeometry.fromMultiPointXY(wpts)
                elif gtype == Qgis.GeometryType.Line:
                    g = g.densifyByDistance(2.5)
                    lines = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
                    wlines = []
                    for ln in lines:
                        if len(ln) < 2:
                            continue
                        seg = []
                        prev_c = None
                        for pt in ln:
                            dlon = ((float(pt.x()) - float(lon_0) + 180.0) % 360.0) - 180.0
                            _, _, c_l = _goode_select_lobe(dlon, float(pt.y()))
                            wx, wy = _goode_lobe_xy(dlon, float(pt.y()), c_l)
                            if prev_c is not None and (c_l != prev_c or math.hypot(wx - seg[-1].x(), wy - seg[-1].y()) > 3.2e6):
                                if len(seg) >= 2:
                                    wlines.append(seg)
                                seg = []
                            seg.append(QgsPointXY(wx, wy))
                            prev_c = c_l
                        if len(seg) >= 2:
                            wlines.append(seg)
                    if not wlines:
                        continue
                    wg = QgsGeometry.fromMultiPolylineXY(wlines)
                else:
                    wpolys = []
                    for lo, hi, la0, la1, c_l in all_goode_lobes:
                        clip_box = QgsGeometry.fromRect(QgsRectangle(lo + float(lon_0) + 0.01, la0, hi + float(lon_0) - 0.01, la1))
                        inter = g.intersection(clip_box)
                        if inter.isNull() or inter.isEmpty():
                            continue
                        inter = inter.densifyByDistance(2.5)
                        if inter.type() != Qgis.GeometryType.Polygon:
                            continue
                        polys = inter.asMultiPolygon() if inter.isMultipart() else [inter.asPolygon()]
                        for poly in polys:
                            wrings = []
                            for r in poly:
                                if len(r) < 4:
                                    continue
                                wr = [QgsPointXY(*_goode_lobe_xy(((float(pt.x()) - float(lon_0) + 180.0) % 360.0) - 180.0, float(pt.y()), c_l)) for pt in r]
                                max_jump = max(math.hypot(wr[i + 1].x() - wr[i].x(), wr[i + 1].y() - wr[i].y()) for i in range(len(wr) - 1))
                                if max_jump <= 3.2e6:
                                    wrings.append(wr)
                            if wrings:
                                wpolys.append(wrings)
                    if not wpolys:
                        continue
                    wg = QgsGeometry.fromMultiPolygonXY(wpolys)
            elif p_key == "orthographic_hemi":
                g = g.densifyByDistance(2.5)
                if gtype == Qgis.GeometryType.Point:
                    pts = g.asMultiPoint() if g.isMultipart() else [g.asPoint()]
                    wpts = []
                    for pt in pts:
                        wx, wy, vis = _ortho_hemi_xy(pt.x(), pt.y(), lon_0=lon_0, lat_0=lat_0)
                        if vis >= 0.02:
                            wpts.append(QgsPointXY(wx, wy))
                    if not wpts:
                        continue
                    wg = QgsGeometry.fromMultiPointXY(wpts)
                elif gtype == Qgis.GeometryType.Line:
                    lines = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
                    wlines = []
                    for ln in lines:
                        seg = []
                        for pt in ln:
                            wx, wy, vis = _ortho_hemi_xy(pt.x(), pt.y(), lon_0=lon_0, lat_0=lat_0)
                            if vis >= 0.02:
                                seg.append(QgsPointXY(wx, wy))
                            else:
                                if len(seg) >= 2:
                                    wlines.append(seg)
                                seg = []
                        if len(seg) >= 2:
                            wlines.append(seg)
                    if not wlines:
                        continue
                    wg = QgsGeometry.fromMultiPolylineXY(wlines)
                else:
                    polys = g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]
                    wpolys = []
                    for poly in polys:
                        wrings = []
                        for r in poly:
                            vis_pts = [_ortho_hemi_xy(pt.x(), pt.y(), lon_0=lon_0, lat_0=lat_0) for pt in r]
                            if not any(v >= 0.02 for _, _, v in vis_pts):
                                continue
                            # Clamp back-hemisphere vertices to horizon circle so visible land caps stay solid
                            R = 6371000.0
                            clamped = []
                            for wx, wy, vis in vis_pts:
                                if vis >= 0.02:
                                    clamped.append(QgsPointXY(wx, wy))
                                else:
                                    d = math.hypot(wx, wy) or 1.0
                                    clamped.append(QgsPointXY(wx / d * R * 0.999, wy / d * R * 0.999))
                            if len(clamped) >= 4:
                                if clamped[0] != clamped[-1]:
                                    clamped.append(clamped[0])
                                wrings.append(clamped)
                        if wrings:
                            wpolys.append(wrings)
                    if not wpolys:
                        continue
                    wg = QgsGeometry.fromMultiPolygonXY(wpolys)
            else:
                g = g.densifyByDistance(2.5)
                if gtype == Qgis.GeometryType.Point:
                    pts = g.asMultiPoint() if g.isMultipart() else [g.asPoint()]
                    wg = QgsGeometry.fromMultiPointXY(_warp_ring(pts))
                elif gtype == Qgis.GeometryType.Line:
                    lines = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
                    wg = QgsGeometry.fromMultiPolylineXY([_warp_ring(ln) for ln in lines if len(ln) >= 2])
                else:
                    polys = g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]
                    wpolys = []
                    for poly in polys:
                        wrings = []
                        for r in poly:
                            if len(r) < 4:
                                continue
                            wr = _warp_ring(r)
                            if p_key in ("berghaus_star", "equal_earth", "polyhedral_diamond", "heart_cordiform", "armadillo", "authagraph_approx"):
                                max_jump = max(
                                    math.hypot(wr[i + 1].x() - wr[i].x(), wr[i + 1].y() - wr[i].y())
                                    for i in range(len(wr) - 1)
                                )
                                limit = 8.5e6 if p_key == "berghaus_star" else 1.2e7
                                if max_jump > limit:
                                    continue
                            wrings.append(wr)
                        if wrings:
                            wpolys.append(wrings)
                    if not wpolys:
                        continue
                    wg = QgsGeometry.fromMultiPolygonXY(wpolys)

            nft = QgsFeature(mem.fields())
            nft.setAttributes(ft.attributes())
            nft.setGeometry(wg)
            new_feats.append(nft)

        dp.addFeatures(new_feats)
        mem.updateExtents()
        gpkg = _project_scratch_file(out_nm, ".gpkg")
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = out_nm
        QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, p_inst.transformContext(), opts)
        add_vector_layer(gpkg, name=out_nm)
        created["warped_layer"] = out_nm
        created["features_warped"] = len(new_feats)

    if include_ocean_frame:
        fr_nm = f"ocean_frame_{p_key}"
        fmem = QgsVectorLayer("Polygon?crs=EPSG:3857", fr_nm, "memory")
        fdp = fmem.dataProvider()
        fdp.addAttributes([QgsField("name", QMetaType.Type.QString)])
        fmem.updateFields()
        ffeats = []
        if p_key == "orthographic_hemi":
            R = 6371000.0
            ring = [QgsPointXY(R * math.cos(math.radians(a)), R * math.sin(math.radians(a))) for a in range(0, 361, 2)]
            ft = QgsFeature(fmem.fields()); ft.setGeometry(QgsGeometry.fromPolygonXY([ring])); ft["name"] = "hemi"; ffeats.append(ft)
        elif p_key == "miller_peel_3lobe":
            for idx_l, (lo, hi, c_l) in enumerate(_MILLER_PEEL_LOBES):
                lats_up = list(range(-85, 86, 3))
                lats_dn = list(range(85, -86, -3))
                pts = ([QgsPointXY(*_miller_peel_xy(lo + (hi - lo) * k / 20.0, -85.0, c_l)) for k in range(21)]
                       + [QgsPointXY(*_miller_peel_xy(hi, la_v, c_l)) for la_v in lats_up[1:]]
                       + [QgsPointXY(*_miller_peel_xy(hi - (hi - lo) * k / 20.0, 85.0, c_l)) for k in range(1, 21)]
                       + [QgsPointXY(*_miller_peel_xy(lo, la_v, c_l)) for la_v in lats_dn[1:]])
                ft = QgsFeature(fmem.fields()); ft.setGeometry(QgsGeometry.fromPolygonXY([pts])); ft["name"] = f"L{idx_l}"; ffeats.append(ft)
        elif p_key == "goode_interrupted":
            for idx_l, (lo, hi, c_l) in enumerate(_GOODE_NORTH_LOBES):
                pts = ([QgsPointXY(*_goode_lobe_xy(lo + (hi - lo) * k / 20.0, 0.0, c_l)) for k in range(21)]
                       + [QgsPointXY(*_goode_lobe_xy(hi, 89.5 * k / 30.0, c_l)) for k in range(1, 31)]
                       + [QgsPointXY(*_goode_lobe_xy(hi - (hi - lo) * k / 10.0, 89.5, c_l)) for k in range(1, 11)]
                       + [QgsPointXY(*_goode_lobe_xy(lo, 89.5 - 89.5 * k / 30.0, c_l)) for k in range(1, 31)])
                ft = QgsFeature(fmem.fields()); ft.setGeometry(QgsGeometry.fromPolygonXY([pts])); ft["name"] = f"N{idx_l}"; ffeats.append(ft)
            for idx_l, (lo, hi, c_l) in enumerate(_GOODE_SOUTH_LOBES):
                pts = ([QgsPointXY(*_goode_lobe_xy(lo + (hi - lo) * k / 20.0, 0.0, c_l)) for k in range(21)]
                       + [QgsPointXY(*_goode_lobe_xy(hi, -89.5 * k / 30.0, c_l)) for k in range(1, 31)]
                       + [QgsPointXY(*_goode_lobe_xy(hi - (hi - lo) * k / 10.0, -89.5, c_l)) for k in range(1, 11)]
                       + [QgsPointXY(*_goode_lobe_xy(lo, -89.5 + 89.5 * k / 30.0, c_l)) for k in range(1, 31)])
                ft = QgsFeature(fmem.fields()); ft.setGeometry(QgsGeometry.fromPolygonXY([pts])); ft["name"] = f"S{idx_l}"; ffeats.append(ft)
        else:
            ring = []
            for lat_i in range(-89, 90, 2):
                ring.append(QgsPointXY(*_custom_project_xy(lon_0 + 179.9, lat_i, p_key, lon_0=lon_0, lat_0=lat_0)))
            for lon_i in range(178, -180, -4):
                ring.append(QgsPointXY(*_custom_project_xy(lon_0 + lon_i, 89.0, p_key, lon_0=lon_0, lat_0=lat_0)))
            for lat_i in range(89, -90, -2):
                ring.append(QgsPointXY(*_custom_project_xy(lon_0 - 179.9, lat_i, p_key, lon_0=lon_0, lat_0=lat_0)))
            for lon_i in range(-178, 180, 4):
                ring.append(QgsPointXY(*_custom_project_xy(lon_0 + lon_i, -89.0, p_key, lon_0=lon_0, lat_0=lat_0)))
            if ring:
                ring.append(ring[0])
                ft = QgsFeature(fmem.fields()); ft.setGeometry(QgsGeometry.fromPolygonXY([ring])); ft["name"] = p_key; ffeats.append(ft)
        fdp.addFeatures(ffeats)
        fmem.updateExtents()
        fgpkg = _project_scratch_file(fr_nm, ".gpkg")
        opts = QgsVectorFileWriter.SaveVectorOptions(); opts.driverName = "GPKG"; opts.layerName = fr_nm
        QgsVectorFileWriter.writeAsVectorFormatV3(fmem, fgpkg, p_inst.transformContext(), opts)
        add_vector_layer(fgpkg, name=fr_nm)
        created["ocean_frame_layer"] = fr_nm

    if include_graticule:
        grat_nm = f"graticule_{p_key}"
        gmem = QgsVectorLayer("LineString?crs=EPSG:3857", grat_nm, "memory")
        gdp = gmem.dataProvider()
        gdp.addAttributes([QgsField("kind", QMetaType.Type.QString), QgsField("deg", QMetaType.Type.Double)])
        gmem.updateFields()
        gfeats = []

        step_lon = max(5.0, float(graticule_step_lon or 30.0))
        step_lat = max(5.0, float(graticule_step_lat or 15.0))
        if p_key == "miller_peel_3lobe":
            for lo, hi, c_l in _MILLER_PEEL_LOBES:
                lon_v = lo
                while lon_v <= hi + 1e-6:
                    pts = [QgsPointXY(*_miller_peel_xy(lon_v, lat_i, c_l)) for lat_i in range(-84, 85, 3)]
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(pts)); ft["kind"] = "meridian"; ft["deg"] = lon_v; gfeats.append(ft)
                    lon_v += step_lon
                lat_v = -60.0
                while lat_v <= 60.0 + 1e-6:
                    pts = [QgsPointXY(*_miller_peel_xy(lo + (hi - lo) * k / 24.0, lat_v, c_l)) for k in range(25)]
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(pts)); ft["kind"] = "parallel"; ft["deg"] = lat_v; gfeats.append(ft)
                    lat_v += step_lat
        elif p_key == "goode_interrupted":
            for lo, hi, c_l in _GOODE_NORTH_LOBES:
                lon_v = lo
                while lon_v <= hi + 1e-6:
                    pts = [QgsPointXY(*_goode_lobe_xy(lon_v, lat_i, c_l)) for lat_i in range(0, 88, 3)]
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(pts)); ft["kind"] = "meridian"; ft["deg"] = lon_v; gfeats.append(ft)
                    lon_v += step_lon
                lat_v = 0.0
                while lat_v <= 75.0 + 1e-6:
                    pts = [QgsPointXY(*_goode_lobe_xy(lo + (hi - lo) * k / 24.0, lat_v, c_l)) for k in range(25)]
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(pts)); ft["kind"] = "parallel"; ft["deg"] = lat_v; gfeats.append(ft)
                    lat_v += step_lat
            for lo, hi, c_l in _GOODE_SOUTH_LOBES:
                lon_v = lo
                while lon_v <= hi + 1e-6:
                    pts = [QgsPointXY(*_goode_lobe_xy(lon_v, lat_i, c_l)) for lat_i in range(-87, 1, 3)]
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(pts)); ft["kind"] = "meridian"; ft["deg"] = lon_v; gfeats.append(ft)
                    lon_v += step_lon
                lat_v = -75.0
                while lat_v <= 0.0 + 1e-6:
                    pts = [QgsPointXY(*_goode_lobe_xy(lo + (hi - lo) * k / 24.0, lat_v, c_l)) for k in range(25)]
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(pts)); ft["kind"] = "parallel"; ft["deg"] = lat_v; gfeats.append(ft)
                    lat_v += step_lat
        elif p_key == "orthographic_hemi":
            lon_v = -180.0
            while lon_v < 180.0:
                seg = []
                for lat_i in range(-88, 89, 3):
                    wx, wy, vis = _ortho_hemi_xy(lon_v, lat_i, lon_0=lon_0, lat_0=lat_0)
                    if vis >= 0.0:
                        seg.append(QgsPointXY(wx, wy))
                    else:
                        if len(seg) >= 2:
                            ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(seg)); ft["kind"] = "meridian"; ft["deg"] = lon_v; gfeats.append(ft)
                        seg = []
                if len(seg) >= 2:
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(seg)); ft["kind"] = "meridian"; ft["deg"] = lon_v; gfeats.append(ft)
                lon_v += step_lon
            lat_v = -75.0
            while lat_v <= 75.0 + 1e-6:
                seg = []
                for lon_i in range(-180, 181, 3):
                    wx, wy, vis = _ortho_hemi_xy(lon_i, lat_v, lon_0=lon_0, lat_0=lat_0)
                    if vis >= 0.0:
                        seg.append(QgsPointXY(wx, wy))
                    else:
                        if len(seg) >= 2:
                            ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(seg)); ft["kind"] = "parallel"; ft["deg"] = lat_v; gfeats.append(ft)
                        seg = []
                if len(seg) >= 2:
                    ft = QgsFeature(gmem.fields()); ft.setGeometry(QgsGeometry.fromPolylineXY(seg)); ft["kind"] = "parallel"; ft["deg"] = lat_v; gfeats.append(ft)
                lat_v += step_lat
        else:
            lon_v = -180.0
            while lon_v <= 180.0 + 1e-6:
                pts = [QgsPointXY(*_custom_project_xy(lon_v + float(lon_0), lat_i, p_key, lon_0=lon_0, lat_0=lat_0))
                       for lat_i in range(-85, 86, 3)]
                ft = QgsFeature(gmem.fields())
                ft.setGeometry(QgsGeometry.fromPolylineXY(pts))
                ft["kind"] = "meridian"
                ft["deg"] = lon_v
                gfeats.append(ft)
                lon_v += step_lon
            lat_v = -75.0
            while lat_v <= 75.0 + 1e-6:
                if p_key == "berghaus_star" and lat_v < 0:
                    for sec in range(5):
                        l0 = -180.0 + sec * 72.0 + 0.5
                        l1 = -180.0 + (sec + 1) * 72.0 - 0.5
                        pts = [QgsPointXY(*_custom_project_xy(l0 + (l1 - l0) * k / 24.0 + float(lon_0), lat_v, p_key, lon_0=lon_0, lat_0=lat_0))
                               for k in range(25)]
                        ft = QgsFeature(gmem.fields())
                        ft.setGeometry(QgsGeometry.fromPolylineXY(pts))
                        ft["kind"] = "parallel"
                        ft["deg"] = lat_v
                        gfeats.append(ft)
                else:
                    pts = [QgsPointXY(*_custom_project_xy(-179.5 + 359.0 * k / 120.0 + float(lon_0), lat_v, p_key, lon_0=lon_0, lat_0=lat_0))
                           for k in range(121)]
                    ft = QgsFeature(gmem.fields())
                    ft.setGeometry(QgsGeometry.fromPolylineXY(pts))
                    ft["kind"] = "parallel"
                    ft["deg"] = lat_v
                    gfeats.append(ft)
                lat_v += step_lat

        gdp.addFeatures(gfeats)
        gmem.updateExtents()
        ggpkg = _project_scratch_file(grat_nm, ".gpkg")
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = grat_nm
        QgsVectorFileWriter.writeAsVectorFormatV3(gmem, ggpkg, p_inst.transformContext(), opts)
        add_vector_layer(ggpkg, name=grat_nm)
        created["graticule_layer"] = grat_nm

    created["projection"] = p_key
    created["lon_0"] = float(lon_0)
    created["lat_0"] = float(lat_0)
    return created


# ---------------------------------------------------------------- specialized stylistic geometry generators
@tool(
    "Generate concentric fading outward coastal ripple rings (ukiyo-e / vintage Japanese sea-contour style, "
    "e.g. Tsunami Monuments of Northeast Japan) around a land/island polygon layer and auto-style them "
    "with graduated fading teal-slate strokes.",
    {
        "land_layer": S("string", "land polygon layer name or id"),
        "output_name": S("string", "output line layer name, default 'coastal_ripples'"),
        "distances": S("array", "ascending buffer distances (meters if projected, degrees if geographic)", items={"type": "number"}),
        "color": S("string", "stroke colour, default '#4a7c82'"),
        "crs": S("string", "optional target CRS authid (defaults to project CRS)"),
    },
)
def create_coastal_ripples(land_layer, output_name="coastal_ripples", distances=None, color="#4a7c82", crs=None):
    import processing
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    lyr = _layer(land_layer)
    if not isinstance(lyr, QgsVectorLayer) or lyr.geometryType() != Qgis.GeometryType.Polygon:
        raise ValueError(f"create_coastal_ripples requires a Polygon layer, got '{lyr.name()}'.")
    p_inst = QgsProject.instance()
    target_crs = QgsCoordinateReferenceSystem(crs) if crs else p_inst.crs()
    if distances:
        dists = [float(d) for d in distances]
    elif target_crs.isGeographic():
        dists = [0.015, 0.035, 0.065, 0.105, 0.155]
    else:
        dists = [1500.0, 3500.0, 6500.0, 10500.0, 15500.0]

    # Reproject temporarily if land CRS != target CRS
    work_src = lyr
    if lyr.crs() != target_crs:
        rep_path = _project_scratch_file(f"{output_name}_src_rep", ".gpkg")
        processing.run("native:reprojectlayer", {"INPUT": lyr, "TARGET_CRS": target_crs, "OUTPUT": rep_path})
        work_src = QgsVectorLayer(rep_path, "tmp_rep", "ogr")

    diss_path = _project_scratch_file(f"{output_name}_diss", ".gpkg")
    processing.run("native:dissolve", {"INPUT": work_src, "OUTPUT": diss_path})

    mem = QgsVectorLayer(f"MultiLineString?crs={target_crs.authid() or target_crs.toProj()}", output_name, "memory")
    dp = mem.dataProvider()
    dp.addAttributes([QgsField("ring_idx", QMetaType.Type.Int), QgsField("dist", QMetaType.Type.Double)])
    mem.updateFields()

    feats = []
    for idx, d in enumerate(dists, start=1):
        buf = processing.run("native:buffer", {
            "INPUT": diss_path,
            "DISTANCE": d,
            "SEGMENTS": 12,
            "DISSOLVE": True,
            "OUTPUT": "TEMPORARY_OUTPUT",
        })["OUTPUT"]
        lines = processing.run("native:polygonstolines", {
            "INPUT": buf,
            "OUTPUT": "TEMPORARY_OUTPUT",
        })["OUTPUT"]
        for lft in lines.getFeatures():
            lg = lft.geometry()
            if lg.isNull() or lg.isEmpty():
                continue
            nft = QgsFeature(mem.fields())
            nft.setGeometry(QgsGeometry(lg))
            nft["ring_idx"] = idx
            nft["dist"] = float(d)
            feats.append(nft)

    dp.addFeatures(feats)
    mem.updateExtents()
    out_gpkg = _project_scratch_file(output_name, ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions(); opts.driverName = "GPKG"; opts.layerName = output_name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, p_inst.transformContext(), opts)
    add_vector_layer(out_gpkg, name=output_name)
    out_lyr = _layer(output_name)

    # Graduated fading ocean ripple rules
    n_r = max(1, len(dists))
    rules = []
    for idx in range(1, n_r + 1):
        t = (idx - 1) / max(1, n_r - 1)
        rules.append({
            "label": f"Ripple {idx}",
            "filter": f'"ring_idx" = {idx}',
            "color": color,
            "width": round(0.42 - 0.18 * t, 2),
            "opacity": round(0.62 - 0.42 * t, 2),
        })
    style_rule_based(output_name, rules)
    return {"layer": out_lyr.name(), "rings": len(dists), "features": len(feats), "distances": dists}


@tool(
    "Generate stylized track data-ribbons from a LineString GPS/route layer "
    "(e.g. 'Four Laps of a 5 km Enduro Loop'): "
    "'perpendicular_bars' emits outward normal intensity/heart-rate/slope spoke bars along the route; "
    "'offset_laps' creates concentric parallel offset lap polylines; "
    "'enduro_rings' creates the complete radial poster geometry (concentric dashed speed rings, "
    "4 wavy lap-speed curves modulated across the rings, and outward HR bars starting cleanly outside the rings).",
    {
        "track_layer": S("string", "LineString vector layer name or id"),
        "output_name": S("string", "output layer name, default 'track_ribbons'"),
        "mode": S("string", "'perpendicular_bars' | 'offset_laps' | 'enduro_rings', default 'perpendicular_bars'"),
        "value_field": S("string", "optional numeric attribute controlling spoke length (defaults to uniform/sinusoidal segment index)"),
        "max_length": S("number", "max bar length in layer CRS units, default 180.0"),
        "spacing": S("number", "sample spacing along route in layer CRS units, default 35.0"),
        "side": S("string", "'outside' | 'inside' | 'both', default 'outside'"),
        "lap_offsets": S("array", "offset distances for mode='offset_laps', e.g. [-18, -6, 6, 18]", items={"type": "number"}),
        "ring_offsets": S("array", "concentric speed-ring offsets for mode='enduro_rings', default [55,110,165,220,275]", items={"type": "number"}),
        "hr_base_offset": S("number", "starting outward distance for HR bars in mode='enduro_rings', default 310.0"),
        "hr_max_length": S("number", "max HR bar length in mode='enduro_rings', default 240.0"),
    },
)
def create_track_ribbons(
    track_layer,
    output_name="track_ribbons",
    mode="perpendicular_bars",
    value_field=None,
    max_length=180.0,
    spacing=35.0,
    side="outside",
    lap_offsets=None,
    ring_offsets=None,
    hr_base_offset=310.0,
    hr_max_length=240.0,
):
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    lyr = _layer(track_layer)
    if not isinstance(lyr, QgsVectorLayer) or lyr.geometryType() != Qgis.GeometryType.Line:
        raise ValueError(f"create_track_ribbons requires a LineString layer, got '{lyr.name()}'.")
    p_inst = QgsProject.instance()
    crs_str = lyr.crs().authid() or lyr.crs().toProj() or "EPSG:4326"
    m_key = str(mode or "perpendicular_bars").strip().lower()

    mem = QgsVectorLayer(f"LineString?crs={crs_str}", output_name, "memory")
    dp = mem.dataProvider()
    dp.addAttributes([
        QgsField("src_id", QMetaType.Type.Int),
        QgsField("lap_idx", QMetaType.Type.Int),
        QgsField("val", QMetaType.Type.Double),
        QgsField("dist_m", QMetaType.Type.Double),
        QgsField("kind", QMetaType.Type.QString),
        QgsField("hr_cls", QMetaType.Type.Int),
    ])
    mem.updateFields()

    feats = []
    if m_key == "enduro_rings":
        # Merge loop features into one smooth continuous path for outward radial normals
        all_pts = []
        all_vals = []
        for ft in lyr.getFeatures():
            g = ft.geometry()
            if g.isNull() or g.isEmpty():
                continue
            lns = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
            v_f = 0.5
            if value_field and value_field in lyr.fields().names() and ft[value_field] is not None:
                try:
                    v_f = float(ft[value_field])
                except Exception:
                    v_f = 0.5
            for ln in lns:
                for p in ln:
                    if not all_pts or math.hypot(p.x() - all_pts[-1].x(), p.y() - all_pts[-1].y()) > 1e-4:
                        all_pts.append(p)
                        all_vals.append(v_f)
        if len(all_pts) < 4:
            raise ValueError("enduro_rings requires a closed loop with at least 4 vertices.")
        loop_geom = QgsGeometry.fromPolylineXY(all_pts)
        total_l = loop_geom.length()
        c_pt = loop_geom.boundingBox().center()
        r_offs = [float(o) for o in (ring_offsets or [55.0, 110.0, 165.0, 220.0, 275.0])]
        r_min, r_max = min(r_offs), max(r_offs)
        hr_base = float(hr_base_offset or (r_max + 35.0))
        hr_max = float(hr_max_length or 240.0)
        step = max(1e-3, float(spacing or 22.0))

        def _out_normal(d_pos):
            pt = loop_geom.interpolate(d_pos).asPoint()
            p0 = loop_geom.interpolate(max(0.0, d_pos - step * 0.4)).asPoint()
            p1 = loop_geom.interpolate(min(total_l, d_pos + step * 0.4)).asPoint()
            tx, ty = p1.x() - p0.x(), p1.y() - p0.y()
            tl = math.hypot(tx, ty) or 1.0
            nx, ny = -ty / tl, tx / tl
            if nx * (pt.x() - c_pt.x()) + ny * (pt.y() - c_pt.y()) < 0:
                nx, ny = -nx, -ny
            return pt, nx, ny

        # Sample ring perimeter evenly
        n_samp = max(48, int(round(total_l / step)))
        samples = [_out_normal(total_l * i / n_samp) for i in range(n_samp)]
        # 1. Concentric dashed speed rings (kind='speed_ring')
        for ri, off in enumerate(r_offs, start=1):
            rpts = [QgsPointXY(pt.x() + nx * off, pt.y() + ny * off) for pt, nx, ny in samples]
            rpts.append(rpts[0])
            nf = QgsFeature(mem.fields()); nf.setGeometry(QgsGeometry.fromPolylineXY(rpts))
            nf["src_id"] = ri; nf["lap_idx"] = ri; nf["val"] = float(off); nf["dist_m"] = float(ri * 10); nf["kind"] = "speed_ring"; nf["hr_cls"] = 0
            feats.append(nf)
        # 2. 4 wavy lap-speed curves modulated radially across the speed rings (kind='lap_speed')
        for li in range(1, 5):
            phase = li * 0.85
            lpts = []
            for i, (pt, nx, ny) in enumerate(samples):
                u = (2.0 * math.pi * i) / n_samp
                mod = 0.50 + 0.34 * math.sin(u * 2.0 + phase) + 0.14 * math.cos(u * 5.0 - phase * 0.7)
                mod = max(0.08, min(0.95, mod - (li - 1) * 0.04))
                off_l = r_min + mod * (r_max - r_min)
                lpts.append(QgsPointXY(pt.x() + nx * off_l, pt.y() + ny * off_l))
            lpts.append(lpts[0])
            nf = QgsFeature(mem.fields()); nf.setGeometry(QgsGeometry.fromPolylineXY(lpts))
            nf["src_id"] = li; nf["lap_idx"] = li; nf["val"] = round(50.0 - li * 5.0, 1); nf["dist_m"] = float(total_l); nf["kind"] = "lap_speed"; nf["hr_cls"] = 0
            feats.append(nf)
        # 3. Outward radial HR bars starting cleanly outside the speed rings (kind='hr_bar')
        vmin = min(all_vals) if all_vals else 0.0
        vmax = max(all_vals) if all_vals else 1.0
        vspan = max(vmax - vmin, 1e-6)
        for i, (pt, nx, ny) in enumerate(samples):
            u = (2.0 * math.pi * i) / n_samp
            idx_v = min(len(all_vals) - 1, int(round(i * (len(all_vals) - 1) / max(1, n_samp - 1))))
            base_n = (all_vals[idx_v] - vmin) / vspan
            hr_n = max(0.14, min(1.0, 0.42 * base_n + 0.58 * (0.5 + 0.36 * math.sin(u * 3.0 - 0.6) + 0.16 * math.cos(u * 7.0 + 0.4))))
            blen = hr_max * hr_n
            p0_h = QgsPointXY(pt.x() + nx * hr_base, pt.y() + ny * hr_base)
            p1_h = QgsPointXY(pt.x() + nx * (hr_base + blen), pt.y() + ny * (hr_base + blen))
            nf = QgsFeature(mem.fields()); nf.setGeometry(QgsGeometry.fromPolylineXY([p0_h, p1_h]))
            nf["src_id"] = i; nf["lap_idx"] = 1; nf["val"] = round(hr_n, 3); nf["dist_m"] = round(total_l * i / n_samp, 1)
            nf["kind"] = "hr_bar"; nf["hr_cls"] = min(4, max(0, int(hr_n * 5)))
            feats.append(nf)
    elif m_key == "offset_laps":
        offs = [float(o) for o in (lap_offsets or [-18.0, -6.0, 6.0, 18.0])]
        for ft in lyr.getFeatures():
            g = ft.geometry()
            if g.isNull() or g.isEmpty():
                continue
            v_f = 1.0
            if value_field and value_field in lyr.fields().names() and ft[value_field] is not None:
                try:
                    v_f = float(ft[value_field])
                except Exception:
                    v_f = 1.0
            for li, off in enumerate(offs, start=1):
                og = g.offsetCurve(off, 8, Qgis.JoinStyle.Round, 2.0)
                if og.isNull() or og.isEmpty():
                    continue
                lns = og.asMultiPolyline() if og.isMultipart() else [og.asPolyline()]
                for ln in lns:
                    if len(ln) < 2:
                        continue
                    nf = QgsFeature(mem.fields())
                    nf.setGeometry(QgsGeometry.fromPolylineXY(ln))
                    nf["src_id"] = int(ft.id())
                    nf["lap_idx"] = li
                    nf["val"] = v_f
                    nf["dist_m"] = float(off)
                    nf["kind"] = "offset_lap"
                    nf["hr_cls"] = 0
                    feats.append(nf)
    else:
        # Compute global centroid to orient "outside" normal reliably for closed loops
        c_pt = lyr.extent().center()
        all_f = list(lyr.getFeatures())
        vals_raw = []
        if value_field and value_field in lyr.fields().names():
            for ft in all_f:
                if ft[value_field] is not None:
                    try:
                        vals_raw.append(float(ft[value_field]))
                    except Exception as exc:
                        LOGGER.debug(f"Skipping non-numeric value {ft[value_field]!r} in {value_field!r}: {exc}")
        vmin = min(vals_raw) if vals_raw else 0.0
        vmax = max(vals_raw) if vals_raw else 1.0
        vspan = max(vmax - vmin, 1e-6)
        step = max(1e-6, float(spacing or 35.0))
        mlen = max(1e-6, float(max_length or 180.0))
        side_k = str(side or "outside").strip().lower()

        for ft in all_f:
            g = ft.geometry()
            if g.isNull() or g.isEmpty():
                continue
            total_l = g.length()
            if total_l <= 0:
                continue
            base_v = 0.65
            if value_field and value_field in lyr.fields().names() and ft[value_field] is not None:
                try:
                    base_v = max(0.1, min(1.0, (float(ft[value_field]) - vmin) / vspan))
                except Exception:
                    base_v = 0.65
            d = 0.0
            while d <= total_l:
                pt = g.interpolate(d).asPoint()
                d_prev = max(0.0, d - step * 0.25)
                d_next = min(total_l, d + step * 0.25)
                p0 = g.interpolate(d_prev).asPoint()
                p1 = g.interpolate(d_next).asPoint()
                tx, ty = p1.x() - p0.x(), p1.y() - p0.y()
                tl = math.hypot(tx, ty) or 1.0
                nx, ny = -ty / tl, tx / tl
                # Ensure normal points outward relative to loop centroid
                if side_k in ("outside", "inside"):
                    out_dot = nx * (pt.x() - c_pt.x()) + ny * (pt.y() - c_pt.y())
                    if (side_k == "outside" and out_dot < 0) or (side_k == "inside" and out_dot > 0):
                        nx, ny = -nx, -ny
                bar_l = mlen * base_v
                p_start = QgsPointXY(pt.x() - nx * bar_l, pt.y() - ny * bar_l) if side_k == "both" else QgsPointXY(pt.x(), pt.y())
                p_end = QgsPointXY(pt.x() + nx * bar_l, pt.y() + ny * bar_l)
                nf = QgsFeature(mem.fields())
                nf.setGeometry(QgsGeometry.fromPolylineXY([p_start, p_end]))
                nf["src_id"] = int(ft.id())
                nf["lap_idx"] = 1
                nf["val"] = round(base_v, 3)
                nf["dist_m"] = round(d, 1)
                nf["kind"] = "bar"
                nf["hr_cls"] = min(4, max(0, int(base_v * 5)))
                feats.append(nf)
                d += step

    dp.addFeatures(feats)
    mem.updateExtents()
    out_gpkg = _project_scratch_file(output_name, ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions(); opts.driverName = "GPKG"; opts.layerName = output_name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, p_inst.transformContext(), opts)
    add_vector_layer(out_gpkg, name=output_name)
    return {"layer": output_name, "mode": m_key, "features": len(feats)}


@tool(
    "Translate every LineString/MultiLineString track so its first vertex starts at origin (0, 0) "
    "(e.g. 'Tropical Cyclones Bend Away from the Equator'). Adds orig_lon, orig_lat, hemisphere ('N'|'S'), "
    "and max_dist attributes.",
    {
        "track_layer": S("string", "LineString vector layer name or id"),
        "output_name": S("string", "output normalized layer name, default 'normalized_tracks'"),
    },
)
def normalize_tracks_to_origin(track_layer, output_name="normalized_tracks"):
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    lyr = _layer(track_layer)
    if not isinstance(lyr, QgsVectorLayer) or lyr.geometryType() != Qgis.GeometryType.Line:
        raise ValueError(f"normalize_tracks_to_origin requires a LineString layer, got '{lyr.name()}'.")
    p_inst = QgsProject.instance()
    crs_str = lyr.crs().authid() or lyr.crs().toProj() or "EPSG:4326"
    mem = QgsVectorLayer(f"MultiLineString?crs={crs_str}", output_name, "memory")
    dp = mem.dataProvider()
    keep_fields = [f for f in lyr.fields() if f.name().lower() != "fid"]
    keep_idxs = [i for i, f in enumerate(lyr.fields()) if f.name().lower() != "fid"]
    dp.addAttributes(keep_fields + [
        QgsField("orig_lon", QMetaType.Type.Double),
        QgsField("orig_lat", QMetaType.Type.Double),
        QgsField("hemisphere", QMetaType.Type.QString),
        QgsField("max_dist", QMetaType.Type.Double),
    ])
    mem.updateFields()

    feats = []
    for ft in lyr.getFeatures():
        g = ft.geometry()
        if g.isNull() or g.isEmpty():
            continue
        lines = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
        lines = [ln for ln in lines if len(ln) >= 2]
        if not lines:
            continue
        x0, y0 = float(lines[0][0].x()), float(lines[0][0].y())
        shifted = []
        max_d = 0.0
        for ln in lines:
            sln = []
            for pt in ln:
                dx, dy = float(pt.x()) - x0, float(pt.y()) - y0
                # Skip antimeridian jump artifacts
                if sln and abs(dx - sln[-1].x()) > 120.0 and lyr.crs().isGeographic():
                    if len(sln) >= 2:
                        shifted.append(sln)
                    sln = []
                    continue
                sln.append(QgsPointXY(dx, dy))
                max_d = max(max_d, math.hypot(dx, dy))
            if len(sln) >= 2:
                shifted.append(sln)
        if not shifted:
            continue
        nf = QgsFeature(mem.fields())
        nf.setGeometry(QgsGeometry.fromMultiPolylineXY(shifted))
        src_vals = ft.attributes()
        nf.setAttributes([src_vals[i] for i in keep_idxs] + [round(x0, 3), round(y0, 3), "N" if y0 >= 0.0 else "S", round(max_d, 3)])
        feats.append(nf)

    dp.addFeatures(feats)
    mem.updateExtents()
    out_gpkg = _project_scratch_file(output_name, ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions(); opts.driverName = "GPKG"; opts.layerName = output_name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, p_inst.transformContext(), opts)
    add_vector_layer(out_gpkg, name=output_name)
    return {"layer": output_name, "tracks_normalized": len(feats)}


@tool(
    "Create geographically anchored concentric dual-ring radial cycle polygon glyphs "
    "(e.g. 'The Lynx Follows' predator-prey 10-year Hudson Bay cycles) from either a point layer "
    "with JSON array attributes or an explicit regions list. Auto-styles with crisp categorized rings.",
    {
        "point_layer": S("string", "optional point layer name/id containing JSON array fields"),
        "output_name": S("string", "output polygon layer name, default 'radial_glyphs'"),
        "outer_series_field": S("string", "field holding JSON array of outer ring values (when using point_layer)"),
        "inner_series_field": S("string", "field holding JSON array of inner ring values (when using point_layer)"),
        "radius": S("number", "outer glyph radius in project CRS units, default 220000.0"),
        "regions": S("array", "optional explicit list [{name, x, y, outer: [...], inner: [...]}]", items={"type": "object"}),
        "regions_crs": S("string", "CRS of explicit regions coordinates, default 'EPSG:4326'"),
        "outer_color": S("string", "outer ring colour, default '#174e4f'"),
        "inner_color": S("string", "inner ring colour, default '#7ab5ac'"),
        "disc_color": S("string", "backing disc fill colour, default '#f7f8f4'"),
        "style": S("string", "'spiky' (default polygon vertices) | 'smooth_band' (120-vertex organic teardrop annular clock)", ),
    },
)
def create_radial_glyphs(
    point_layer=None,
    output_name="radial_glyphs",
    outer_series_field=None,
    inner_series_field=None,
    radius=220000.0,
    regions=None,
    regions_crs="EPSG:4326",
    outer_color="#174e4f",
    inner_color="#7ab5ac",
    disc_color="#f7f8f4",
    style="spiky",
):
    import json as _json
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    p_inst = QgsProject.instance()
    target_crs = p_inst.crs()
    entries = []
    if regions:
        r_crs = QgsCoordinateReferenceSystem(regions_crs or "EPSG:4326")
        tr = QgsCoordinateTransform(r_crs, target_crs, p_inst) if (r_crs.isValid() and r_crs != target_crs) else None
        for r in regions:
            pt = QgsPointXY(float(r["x"]), float(r["y"]))
            if tr:
                pt = tr.transform(pt)
            entries.append((str(r.get("name", "")), pt.x(), pt.y(), list(r.get("outer", [])), list(r.get("inner", []))))
    elif point_layer:
        plyr = _layer(point_layer)
        tr = QgsCoordinateTransform(plyr.crs(), target_crs, p_inst) if plyr.crs() != target_crs else None
        for ft in plyr.getFeatures():
            g = ft.geometry()
            if g.isNull() or g.isEmpty():
                continue
            pt = g.centroid().asPoint()
            if tr:
                pt = tr.transform(pt)
            ov = _json.loads(ft[outer_series_field]) if (outer_series_field and isinstance(ft[outer_series_field], str)) else list(ft[outer_series_field] or [])
            iv = _json.loads(ft[inner_series_field]) if (inner_series_field and isinstance(ft[inner_series_field], str)) else list(ft[inner_series_field] or [])
            nm = str(ft["name"]) if "name" in plyr.fields().names() else str(ft.id())
            entries.append((nm, pt.x(), pt.y(), ov, iv))
    else:
        raise ValueError("Provide either regions=[...] or point_layer=...")

    R = max(1e-3, float(radius or 220000.0))
    mem = QgsVectorLayer(f"Polygon?crs={target_crs.authid() or target_crs.toProj()}", output_name, "memory")
    dp = mem.dataProvider()
    dp.addAttributes([QgsField("region", QMetaType.Type.QString), QgsField("part", QMetaType.Type.QString)])
    mem.updateFields()

    feats = []
    s_key = str(style or "spiky").strip().lower()
    for nm, cx, cy, ov, iv in entries:
        if s_key == "smooth_band":
            # 120-vertex smooth annular teardrop band matching 'The Lynx Follows' clock glyphs
            n_v = 120
            def _interp_cycle(vals, theta_frac):
                if not vals:
                    return 0.5
                m = len(vals)
                vmax = max(float(v) for v in vals) or 1.0
                pos = (theta_frac % 1.0) * m
                i0 = int(math.floor(pos)) % m
                i1 = (i0 + 1) % m
                ft_w = pos - math.floor(pos)
                # Smoothstep blend
                ft_w = ft_w * ft_w * (3.0 - 2.0 * ft_w)
                return ((1.0 - ft_w) * max(0.0, float(vals[i0])) + ft_w * max(0.0, float(vals[i1]))) / vmax

            disc_ring = [QgsPointXY(cx + R * 0.70 * math.cos(math.radians(a)), cy + R * 0.70 * math.sin(math.radians(a))) for a in range(0, 361, 3)]
            fd = QgsFeature(mem.fields()); fd.setGeometry(QgsGeometry.fromPolygonXY([disc_ring])); fd["region"] = nm; fd["part"] = "disc"; feats.append(fd)

            if ov:
                out_pts = []
                in_hole = []
                for k in range(n_v):
                    frac = k / float(n_v)
                    ang = math.radians(90.0 - 360.0 * frac)
                    vv = _interp_cycle(ov, frac)
                    rr = R * (0.78 + 0.38 * (vv ** 1.6))
                    out_pts.append(QgsPointXY(cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
                    in_hole.append(QgsPointXY(cx + R * 0.68 * math.cos(ang), cy + R * 0.68 * math.sin(ang)))
                out_pts.append(out_pts[0])
                in_hole.reverse(); in_hole.append(in_hole[0])
                fo = QgsFeature(mem.fields()); fo.setGeometry(QgsGeometry.fromPolygonXY([out_pts, in_hole])); fo["region"] = nm; fo["part"] = "outer_ring"; feats.append(fo)

            if iv:
                in_pts = []
                in_core = []
                for k in range(n_v):
                    frac = k / float(n_v)
                    ang = math.radians(90.0 - 360.0 * frac)
                    vv = _interp_cycle(iv, frac)
                    rr = R * (0.44 + 0.22 * (vv ** 1.4))
                    in_pts.append(QgsPointXY(cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
                    in_core.append(QgsPointXY(cx + R * 0.36 * math.cos(ang), cy + R * 0.36 * math.sin(ang)))
                in_pts.append(in_pts[0])
                in_core.reverse(); in_core.append(in_core[0])
                fi = QgsFeature(mem.fields()); fi.setGeometry(QgsGeometry.fromPolygonXY([in_pts, in_core])); fi["region"] = nm; fi["part"] = "inner_ring"; feats.append(fi)
            continue

        # 1. Backing circle disc
        disc_ring = [QgsPointXY(cx + R * 1.05 * math.cos(math.radians(a)), cy + R * 1.05 * math.sin(math.radians(a))) for a in range(0, 361, 6)]
        fd = QgsFeature(mem.fields()); fd.setGeometry(QgsGeometry.fromPolygonXY([disc_ring])); fd["region"] = nm; fd["part"] = "disc"; feats.append(fd)

        # 2. Outer radial cycle ring
        if ov:
            n = len(ov)
            omax = max(float(v) for v in ov) or 1.0
            or_pts = []
            for i, v in enumerate(ov):
                ang = math.radians(90.0 - 360.0 * i / n)
                rr = R * (0.58 + 0.42 * (max(0.0, float(v)) / omax))
                or_pts.append(QgsPointXY(cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
            or_pts.append(or_pts[0])
            in_hole = [QgsPointXY(cx + R * 0.54 * math.cos(math.radians(a)), cy + R * 0.54 * math.sin(math.radians(a))) for a in range(360, -1, -9)]
            fo = QgsFeature(mem.fields()); fo.setGeometry(QgsGeometry.fromPolygonXY([or_pts, in_hole])); fo["region"] = nm; fo["part"] = "outer_ring"; feats.append(fo)

        # 3. Inner radial cycle ring
        if iv:
            n = len(iv)
            imax = max(float(v) for v in iv) or 1.0
            ir_pts = []
            for i, v in enumerate(iv):
                ang = math.radians(90.0 - 360.0 * i / n)
                rr = R * (0.18 + 0.34 * (max(0.0, float(v)) / imax))
                ir_pts.append(QgsPointXY(cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
            ir_pts.append(ir_pts[0])
            fi = QgsFeature(mem.fields()); fi.setGeometry(QgsGeometry.fromPolygonXY([ir_pts])); fi["region"] = nm; fi["part"] = "inner_ring"; feats.append(fi)

    dp.addFeatures(feats)
    mem.updateExtents()
    out_gpkg = _project_scratch_file(output_name, ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions(); opts.driverName = "GPKG"; opts.layerName = output_name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, p_inst.transformContext(), opts)
    add_vector_layer(out_gpkg, name=output_name)
    style_rule_based(output_name, [
        {"label": "Disc", "filter": '"part" = \'disc\'', "color": disc_color, "outline_color": "#2f5f5e", "outline_width": 0.35},
        {"label": "Outer cycle", "filter": '"part" = \'outer_ring\'', "color": outer_color, "outline_color": outer_color, "outline_width": 0.15, "opacity": 0.88},
        {"label": "Inner cycle", "filter": '"part" = \'inner_ring\'', "color": inner_color, "outline_color": "#174e4f", "outline_width": 0.18, "opacity": 0.85},
    ])
    return {"layer": output_name, "glyphs": len(entries), "features": len(feats)}


@tool(
    "Warp any WGS84 raster (e.g. Natural Earth HYP_50M_SR_W shaded relief) into a bespoke non-standard "
    "world projection ('authagraph_approx', 'berghaus_star', 'goode_interrupted', 'armadillo', "
    "'heart_cordiform', 'polyhedral_diamond', 'equal_earth') with optional land masking and soft drop shadow "
    "composited onto a clean background. Loads the georeferenced RGBA GeoTIFF into QGIS (EPSG:3857).",
    {
        "raster_layer": S("string", "input WGS84 raster layer name or id"),
        "projection": S("string", "'authagraph_approx' | 'berghaus_star' | 'goode_interrupted' | 'armadillo' | 'heart_cordiform' | 'polyhedral_diamond' | 'equal_earth'"),
        "output_name": S("string", "output raster layer name, default 'warped_raster'"),
        "lon_0": S("number", "central meridian degrees, default 15.0"),
        "lat_0": S("number", "central latitude degrees, default 0.0"),
        "width_px": S("integer", "output width px, default 1800"),
        "height_px": S("integer", "output height px, default 950"),
        "land_mask_layer": S("string", "optional polygon land layer to mask oceans transparent"),
        "drop_shadow": S("boolean", "add soft SE drop shadow behind floating continents, default true"),
        "background": S("string", "background fill colour, default '#ffffff'"),
    },
)
def warp_raster_custom_projection(
    raster_layer,
    projection="authagraph_approx",
    output_name="warped_raster",
    lon_0=15.0,
    lat_0=0.0,
    width_px=1800,
    height_px=950,
    land_mask_layer=None,
    drop_shadow=True,
    background="#ffffff",
):
    import numpy as np
    from PIL import Image, ImageFilter
    from osgeo import gdal, osr
    from .tools import _project_scratch_file, add_raster_layer

    rlyr = _layer(raster_layer)
    if not isinstance(rlyr, QgsRasterLayer):
        raise ValueError(f"Layer '{rlyr.name()}' is not a raster layer.")
    src_path = rlyr.source().split("|")[0]
    ds = gdal.Open(src_path, gdal.GA_ReadOnly)
    if ds is None:
        raise ValueError(f"Cannot open raster {src_path!r}.")

    # Downsample source cleanly for ultra-fast forward splatting (~1080x540)
    sh, sw = ds.RasterYSize, ds.RasterXSize
    tgt_sw = min(sw, 1080)
    tgt_sh = min(sh, 540)
    nb = min(3, ds.RasterCount)
    bands = [ds.GetRasterBand(b + 1).ReadAsArray(buf_xsize=tgt_sw, buf_ysize=tgt_sh) for b in range(nb)]
    if nb == 1:
        rgb = np.stack([bands[0], bands[0], bands[0]], axis=-1).astype(np.uint8)
    else:
        rgb = np.stack(bands[:3], axis=-1).astype(np.uint8)
    gt = ds.GetGeoTransform()
    ds = None

    lons = gt[0] + (np.arange(tgt_sw) + 0.5) * (gt[1] * sw / float(tgt_sw))
    lats = gt[3] + (np.arange(tgt_sh) + 0.5) * (gt[5] * sh / float(tgt_sh))
    # Optional land mask rasterization into (tgt_sh, tgt_sw)
    land_mask = np.ones((tgt_sh, tgt_sw), dtype=bool)
    if land_mask_layer:
        l_lyr = _layer(land_mask_layer)
        vds = gdal.OpenEx(l_lyr.source().split("|")[0], gdal.OF_VECTOR)
        if vds is not None:
            mem_r = gdal.GetDriverByName("MEM").Create("", tgt_sw, tgt_sh, 1, gdal.GDT_Byte)
            mem_r.SetGeoTransform([gt[0], gt[1] * sw / float(tgt_sw), 0.0, gt[3], 0.0, gt[5] * sh / float(tgt_sh)])
            srs_w = osr.SpatialReference(); srs_w.ImportFromEPSG(4326)
            mem_r.SetProjection(srs_w.ExportToWkt())
            mem_r.GetRasterBand(1).Fill(0)
            gdal.RasterizeLayer(mem_r, [1], vds.GetLayer(0), burn_values=[1])
            land_mask = mem_r.GetRasterBand(1).ReadAsArray() > 0
            mem_r = None
            vds = None

    p_key = str(projection or "authagraph_approx").strip().lower()
    xs_out = np.zeros((tgt_sh, tgt_sw), dtype=np.float32)
    ys_out = np.zeros((tgt_sh, tgt_sw), dtype=np.float32)
    for ri in range(tgt_sh):
        lat_v = float(lats[ri])
        for ci in range(tgt_sw):
            if not land_mask[ri, ci]:
                xs_out[ri, ci] = np.nan
                ys_out[ri, ci] = np.nan
                continue
            px, py = _custom_project_xy(float(lons[ci]), lat_v, p_key, lon_0=lon_0, lat_0=lat_0)
            xs_out[ri, ci] = px
            ys_out[ri, ci] = py

    valid = np.isfinite(xs_out) & np.isfinite(ys_out)
    if not np.any(valid):
        raise ValueError("warp_raster_custom_projection produced zero valid pixels.")
    x_min, x_max = float(np.min(xs_out[valid])), float(np.max(xs_out[valid]))
    y_min, y_max = float(np.min(ys_out[valid])), float(np.max(ys_out[valid]))
    pad_x = (x_max - x_min) * 0.04
    pad_y = (y_max - y_min) * 0.06
    x_min -= pad_x; x_max += pad_x
    y_min -= pad_y; y_max += pad_y

    W = max(400, int(width_px or 1800))
    H = max(250, int(height_px or 950))
    canvas_rgb = np.zeros((H, W, 3), dtype=np.uint8)
    canvas_a = np.zeros((H, W), dtype=np.uint8)

    ix = np.clip(((xs_out[valid] - x_min) / max(x_max - x_min, 1.0) * (W - 1)).astype(np.int32), 0, W - 1)
    iy = np.clip(((y_max - ys_out[valid]) / max(y_max - y_min, 1.0) * (H - 1)).astype(np.int32), 0, H - 1)
    cols_v = rgb[valid]
    # 2x2 micro-splat fills sparse stretched pixels cleanly without seams
    for dy_s in (0, 1, -1):
        for dx_s in (0, 1, -1):
            xx = np.clip(ix + dx_s, 0, W - 1)
            yy = np.clip(iy + dy_s, 0, H - 1)
            if dx_s == 0 and dy_s == 0:
                canvas_rgb[yy, xx] = cols_v
                canvas_a[yy, xx] = 255
            else:
                empty = canvas_a[yy, xx] == 0
                canvas_rgb[yy[empty], xx[empty]] = cols_v[empty]
                canvas_a[yy[empty], xx[empty]] = 255

    fg = Image.fromarray(np.dstack([canvas_rgb, canvas_a]), mode="RGBA")
    bg_c = QColor(background or "#ffffff")
    bg_img = Image.new("RGBA", (W, H), (bg_c.red(), bg_c.green(), bg_c.blue(), 255))
    if drop_shadow:
        alpha_ch = fg.split()[3]
        sh_alpha = alpha_ch.filter(ImageFilter.GaussianBlur(radius=max(6, W // 140)))
        sh_arr = np.asarray(sh_alpha, dtype=np.float32) * 0.42
        sh_layer = Image.new("RGBA", (W, H), (28, 34, 42, 0))
        sh_layer.putalpha(Image.fromarray(np.clip(sh_arr, 0, 255).astype(np.uint8)))
        bg_img.alpha_composite(sh_layer, dest=(max(4, W // 180), max(5, H // 110)))
    bg_img.alpha_composite(fg)
    final_rgb = np.asarray(bg_img.convert("RGB"), dtype=np.uint8)

    out_tif = _project_scratch_file(output_name, ".tif")
    od = gdal.GetDriverByName("GTiff").Create(out_tif, W, H, 3, gdal.GDT_Byte, ["COMPRESS=DEFLATE"])
    od.SetGeoTransform([x_min, (x_max - x_min) / W, 0.0, y_max, 0.0, -(y_max - y_min) / H])
    srs_m = osr.SpatialReference(); srs_m.ImportFromEPSG(3857)
    od.SetProjection(srs_m.ExportToWkt())
    for b_i in range(3):
        od.GetRasterBand(b_i + 1).WriteArray(final_rgb[:, :, b_i])
    od.FlushCache(); od = None
    add_raster_layer(out_tif, name=output_name)
    return {"layer": output_name, "path": out_tif, "projection": p_key, "size_px": [W, H]}


@tool(
    "Build a true vector curved lat-lon grid polygon layer projected into ANY CRS (including Spilhaus ESRI:54099) "
    "so gridded ocean/climate data (NOAA SST anomaly, El Nino, sea-ice masks) renders as crisp discrete bordered "
    "quads instead of blurry smooth rasters. Automatically merges cells longitudinally near the poles and drops "
    "seam-crossing wrap edges (> max_edge_m). Optionally auto-styles with discrete rule-based colour stops.",
    {
        "raster_layer": S("string", "optional source WGS84 raster layer to sample cell values from"),
        "output_name": S("string", "output polygon layer name, default 'graticule_grid'"),
        "step_deg": S("number", "base cell size in degrees (e.g. 1.5 or 2.0), default 2.0"),
        "polar_merge_lat": S("number", "latitude magnitude above which cells merge 2x east-west (4x above 80°), default 70.0"),
        "target_crs": S("string", "target CRS (e.g. 'ESRI:54099'); defaults to project CRS"),
        "skip_nodata": S("boolean", "omit land/NoData cells when raster_layer is provided, default true"),
        "sea_ice_lat_n": S("number", "optional northern latitude threshold to flag sea_ice=1 (e.g. 76)"),
        "sea_ice_lat_s": S("number", "optional southern latitude threshold to flag sea_ice=1 (e.g. -65)"),
        "max_edge_m": S("number", "maximum projected edge length in meters before dropping seam-wrap cell, default 2500000"),
        "stops": S("array", "optional discrete colour stops [{max, color, label}] for automatic rule-based styling", items={"type": "object"}),
        "border_color": S("string", "quad border stroke colour, default '#d8d2c6'"),
        "border_width": S("number", "quad border width mm, default 0.10"),
    },
)
def create_projected_graticule_grid(
    raster_layer=None,
    output_name="graticule_grid",
    step_deg=2.0,
    polar_merge_lat=70.0,
    target_crs=None,
    skip_nodata=True,
    sea_ice_lat_n=None,
    sea_ice_lat_s=None,
    max_edge_m=2500000.0,
    stops=None,
    border_color="#d8d2c6",
    border_width=0.10,
):
    import numpy as np
    from osgeo import gdal
    from pyproj import Transformer
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    p_inst = QgsProject.instance()
    tgt_crs_str = str(target_crs or p_inst.crs().authid() or p_inst.crs().toProj() or "EPSG:4326")
    tr = Transformer.from_crs("EPSG:4326", tgt_crs_str, always_xy=True)

    arr = None
    gt = None
    sh = sw = 0
    is_0_360 = False
    if raster_layer:
        rlyr = _layer(raster_layer)
        ds = gdal.Open(rlyr.source().split("|")[0], gdal.GA_ReadOnly)
        if ds is None:
            raise ValueError(f"Cannot open raster layer '{raster_layer}'.")
        band = ds.GetRasterBand(1)
        nd = band.GetNoDataValue()
        arr = band.ReadAsArray().astype(np.float32)
        if nd is not None:
            arr = np.where(arr == nd, np.nan, arr)
        gt = ds.GetGeoTransform()
        sh, sw = arr.shape
        is_0_360 = gt[0] >= -0.5 and (gt[0] + sw * gt[1]) > 181.0
        ds = None

    def _sample(lon_c, lat_c):
        if arr is None:
            return 0.0
        lo = (lon_c % 360.0) if is_0_360 else (((lon_c + 180.0) % 360.0) - 180.0)
        fx = (lo - gt[0]) / gt[1] - 0.5
        fy = (lat_c - gt[3]) / gt[5] - 0.5
        ci = int(round(fx)) % sw
        ri = max(0, min(sh - 1, int(round(fy))))
        v = float(arr[ri, ci])
        return v if math.isfinite(v) and v > -900.0 else float("nan")

    st = max(0.5, float(step_deg or 2.0))
    p_lat = abs(float(polar_merge_lat if polar_merge_lat is not None else 70.0))
    max_e = max(50000.0, float(max_edge_m or 2500000.0))

    mem = QgsVectorLayer(f"Polygon?crs={tgt_crs_str}", output_name, "memory")
    dp = mem.dataProvider()
    dp.addAttributes([
        QgsField("val", QMetaType.Type.Double),
        QgsField("lat", QMetaType.Type.Double),
        QgsField("lon", QMetaType.Type.Double),
        QgsField("sea_ice", QMetaType.Type.Int),
    ])
    mem.updateFields()

    feats = []
    lat0 = -86.0
    while lat0 < 86.0 - 1e-6:
        lat1 = min(86.0, lat0 + st)
        lat_c = (lat0 + lat1) * 0.5
        mul = 4 if abs(lat_c) >= 80.0 else (2 if abs(lat_c) >= p_lat else 1)
        dlon = st * mul
        lon0 = -180.0
        while lon0 < 180.0 - 1e-6:
            lon1 = min(180.0, lon0 + dlon)
            lon_c = (lon0 + lon1) * 0.5
            v = _sample(lon_c, lat_c)
            is_ice = 0
            if sea_ice_lat_n is not None and lat_c >= float(sea_ice_lat_n):
                is_ice = 1
            elif sea_ice_lat_s is not None and lat_c <= float(sea_ice_lat_s):
                is_ice = 1
            if skip_nodata and arr is not None and not math.isfinite(v) and not is_ice:
                lon0 += dlon
                continue
            lon_m = (lon0 + lon1) * 0.5
            lat_m = (lat0 + lat1) * 0.5
            ring_ll = [
                (lon0, lat0), (lon_m, lat0), (lon1, lat0),
                (lon1, lat_m), (lon1, lat1), (lon_m, lat1),
                (lon0, lat1), (lon0, lat_m), (lon0, lat0),
            ]
            xs_p, ys_p = tr.transform([p[0] for p in ring_ll], [p[1] for p in ring_ll])
            if not all(math.isfinite(x) and math.isfinite(y) for x, y in zip(xs_p, ys_p)):
                lon0 += dlon
                continue
            edge_ok = True
            for k in range(len(xs_p) - 1):
                if math.hypot(xs_p[k + 1] - xs_p[k], ys_p[k + 1] - ys_p[k]) > max_e:
                    edge_ok = False
                    break
            if edge_ok:
                ft = QgsFeature(mem.fields())
                ft.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in zip(xs_p, ys_p)]]))
                ft["val"] = round(v, 3) if math.isfinite(v) else None
                ft["lat"] = round(lat_c, 2)
                ft["lon"] = round(lon_c, 2)
                ft["sea_ice"] = is_ice
                feats.append(ft)
            lon0 += dlon
        lat0 += st

    dp.addFeatures(feats)
    mem.updateExtents()
    out_gpkg = _project_scratch_file(output_name, ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = output_name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, p_inst.transformContext(), opts)
    add_vector_layer(out_gpkg, name=output_name)

    if stops:
        rules = []
        if sea_ice_lat_n is not None or sea_ice_lat_s is not None:
            rules.append({
                "label": "Sea ice",
                "filter": '"sea_ice" = 1',
                "color": "#b6cfd8",
                "outline_color": "#9ab7c2",
                "outline_width": float(border_width or 0.08),
            })
        prev_m = None
        for idx, s in enumerate(stops):
            col = str(s.get("color", "#f3efe4"))
            lbl = str(s.get("label") or f"Class {idx + 1}")
            mx = s.get("max")
            if mx is None or idx == len(stops) - 1:
                rules.append({
                    "label": lbl, "else_rule": True,
                    "color": col, "outline_color": border_color, "outline_width": float(border_width or 0.10),
                })
            else:
                flt = f'"val" <= {float(mx)}' if prev_m is None else f'"val" > {float(prev_m)} AND "val" <= {float(mx)}'
                rules.append({
                    "label": lbl, "filter": flt,
                    "color": col, "outline_color": border_color, "outline_width": float(border_width or 0.10),
                })
                prev_m = float(mx)
        style_rule_based(output_name, rules)

    return {"layer": output_name, "cells": len(feats), "crs": tgt_crs_str, "path": out_gpkg}


@tool(
    "Generate progressive motion-fade track segments OR braided maritime shipping ropes: "
    "'motion_fade' splits every LineString in track_layer into n_bins progressive segments "
    "(prog_bin=1..n_bins, prog_frac=0..1) so tracks fade faintly at genesis and brighten along travel; "
    "'braided_rope' builds hair-fine Catmull-Rom bundles with per-waypoint spreads, helical choke twisting "
    "(twist_idx), and asymmetric bulging outer fringes (bulge_idx, jitter) like Ukraine's Grain Corridor.",
    {
        "layer_name": S("string", "output layer name, default 'tapered_tracks'"),
        "mode": S("string", "'motion_fade' | 'braided_rope', default 'motion_fade'"),
        "track_layer": S("string", "input LineString layer (required for mode='motion_fade')"),
        "n_bins": S("integer", "progressive segments per track for motion_fade, default 5"),
        "waypoints": S("array", "ordered [[x, y], ...] control waypoints for mode='braided_rope'", items={"type": "array"}),
        "spreads": S("array", "per-waypoint lateral width matching len(waypoints) for mode='braided_rope'", items={"type": "number"}),
        "strands": S("integer", "number of braided curves, default 240"),
        "twist_idx": S("integer", "waypoint index around which strands perform a helical braid twist"),
        "bulge_idx": S("integer", "waypoint index where secondary (long-wait) strands push outward in an organic fringe"),
        "jitter": S("number", "sinusoidal organic wander amplitude for braided strands, default 0.0"),
        "crs": S("string", "CRS for braided_rope waypoints, default 'EPSG:4326'"),
        "segments": S("integer", "curve resolution, default 60"),
    },
)
def create_tapered_tracks(
    layer_name="tapered_tracks",
    mode="motion_fade",
    track_layer=None,
    n_bins=5,
    waypoints=None,
    spreads=None,
    strands=240,
    twist_idx=None,
    bulge_idx=None,
    jitter=0.0,
    crs="EPSG:4326",
    segments=60,
):
    from qgis.core import QgsField, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QMetaType
    from .tools import _project_scratch_file, add_vector_layer

    p_inst = QgsProject.instance()
    m_key = str(mode or "motion_fade").strip().lower()

    if m_key == "motion_fade":
        if not track_layer:
            raise ValueError("track_layer is required for mode='motion_fade'.")
        src = _layer(track_layer)
        crs_str = src.crs().authid() or src.crs().toProj() or "EPSG:4326"
        mem = QgsVectorLayer(f"LineString?crs={crs_str}", layer_name, "memory")
        dp = mem.dataProvider()
        keep_fields = [f for f in src.fields() if f.name().lower() != "fid"]
        keep_idxs = [i for i, f in enumerate(src.fields()) if f.name().lower() != "fid"]
        dp.addAttributes(keep_fields + [
            QgsField("prog_bin", QMetaType.Type.Int),
            QgsField("prog_frac", QMetaType.Type.Double),
        ])
        mem.updateFields()
        nb = max(2, min(12, int(n_bins or 5)))
        feats = []
        for ft in src.getFeatures():
            g = ft.geometry()
            if g.isNull() or g.isEmpty():
                continue
            lines = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
            for ln in lines:
                n_p = len(ln)
                if n_p < 2:
                    continue
                for bi in range(nb):
                    i0 = int(math.floor(bi * (n_p - 1) / float(nb)))
                    i1 = int(math.ceil((bi + 1) * (n_p - 1) / float(nb)))
                    i1 = min(n_p - 1, max(i0 + 1, i1))
                    sub = ln[i0:i1 + 1]
                    if len(sub) < 2:
                        continue
                    nf = QgsFeature(mem.fields())
                    nf.setGeometry(QgsGeometry.fromPolylineXY(sub))
                    src_vals = ft.attributes()
                    nf.setAttributes([src_vals[i] for i in keep_idxs] + [bi + 1, round((bi + 0.5) / float(nb), 3)])
                    feats.append(nf)
        dp.addFeatures(feats)
        mem.updateExtents()
        out_gpkg = _project_scratch_file(layer_name, ".gpkg")
        opts = QgsVectorFileWriter.SaveVectorOptions(); opts.driverName = "GPKG"; opts.layerName = layer_name
        QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, p_inst.transformContext(), opts)
        add_vector_layer(out_gpkg, name=layer_name)
        return {"layer": layer_name, "mode": m_key, "segments_created": len(feats), "n_bins": nb}

    # mode == "braided_rope"
    if not waypoints or len(waypoints) < 2:
        raise ValueError("waypoints ([[x,y], ...], len>=2) required for mode='braided_rope'.")
    n_wp = len(waypoints)
    sp_list = list(spreads) if (spreads and len(spreads) == n_wp) else [0.25] * n_wp
    n_st = max(12, int(strands or 240))
    n_sub = max(6, int(max(12, int(segments or 60)) / max(1, n_wp - 1)))
    jit = float(jitter or 0.0)

    def _catmull_rom(ctrl_pts, sub_n):
        ext = [ctrl_pts[0]] + list(ctrl_pts) + [ctrl_pts[-1]]
        out = []
        for i in range(1, len(ext) - 2):
            p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
            for s in range(sub_n):
                t = s / float(sub_n)
                t2, t3 = t * t, t * t * t
                x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                out.append(QgsPointXY(x, y))
        out.append(QgsPointXY(ctrl_pts[-1][0], ctrl_pts[-1][1]))
        return out

    mem = QgsVectorLayer(f"LineString?crs={crs}", layer_name, "memory")
    dp = mem.dataProvider()
    dp.addAttributes([
        QgsField("strand_idx", QMetaType.Type.Int),
        QgsField("category", QMetaType.Type.QString),
        QgsField("wait_days", QMetaType.Type.Double),
        QgsField("weight", QMetaType.Type.Double),
    ])
    mem.updateFields()

    feats = []
    for si in range(n_st):
        t0 = (si / float(max(1, n_st - 1))) - 0.5
        # Deterministic pseudo-random per strand for organic silky hair texture
        r1 = math.sin(si * 12.9898 + 1.23) * 43758.5453
        r1 = r1 - math.floor(r1)
        r2 = math.sin(si * 78.233 + 4.56) * 19642.3491
        r2 = r2 - math.floor(r2)
        is_long = (si % 3 == 0) or (abs(t0) > 0.34 and r1 > 0.35)
        cat = "secondary" if is_long else "primary"
        wait_d = (14.0 + 14.0 * r2) if is_long else (0.5 + 8.0 * r1)
        ctrl = []
        for wi, wp in enumerate(waypoints):
            dx_w = waypoints[min(n_wp - 1, wi + 1)][0] - waypoints[max(0, wi - 1)][0]
            dy_w = waypoints[min(n_wp - 1, wi + 1)][1] - waypoints[max(0, wi - 1)][1]
            dl = math.hypot(dx_w, dy_w) or 1.0
            nx, ny = -dy_w / dl, dx_w / dl
            phase = 1.0
            if twist_idx is not None:
                dist_tw = abs(wi - int(twist_idx))
                if dist_tw <= 1:
                    phase = math.cos(float(wi - int(twist_idx)) * 1.45 + r1 * 1.2)
            # Push secondary (long-wait) strands outward into the wispy outer envelope at bulge_idx
            u = t0 * phase
            if bulge_idx is not None and wi == int(bulge_idx):
                sign_u = 1.0 if (t0 >= 0) else -1.0
                if is_long:
                    u = sign_u * (0.28 + 0.30 * r2)
                else:
                    u = t0 * 0.55
            wander = jit * math.sin(wi * 2.1 + si * 0.73) * (1.5 if is_long else 0.6)
            off = (u * float(sp_list[wi])) + wander
            ctrl.append((float(wp[0]) + nx * off, float(wp[1]) + ny * off))
        nf = QgsFeature(mem.fields())
        nf.setGeometry(QgsGeometry.fromPolylineXY(_catmull_rom(ctrl, n_sub)))
        nf["strand_idx"] = si
        nf["category"] = cat
        nf["wait_days"] = round(wait_d, 1)
        nf["weight"] = round(0.8 + 1.4 * r2, 2)
        feats.append(nf)

    dp.addFeatures(feats)
    mem.updateExtents()
    out_gpkg = _project_scratch_file(layer_name, ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions(); opts.driverName = "GPKG"; opts.layerName = layer_name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_gpkg, p_inst.transformContext(), opts)
    add_vector_layer(out_gpkg, name=layer_name)
    return {"layer": layer_name, "mode": m_key, "strands": len(feats), "crs": crs}



