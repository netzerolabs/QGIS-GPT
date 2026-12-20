"""Composable print-layout primitives and templates.

Each tool places one element (map frame, shape, text, picture, legend, scale bar,
north arrow) at explicit page coordinates in millimetres and gives it an item id,
so the agent can build any composition (posters, wayfinding signs, atlases,
dashboards) and adjust it afterwards with `list_layout_items` / `update_layout_item`.
Registered into tools.TOOLS on import.
"""
import glob
import html as _html
import math
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont
from qgis.core import (
    Qgis, QgsProject, QgsPrintLayout, QgsLayoutItemPage, QgsLayoutItemMap, QgsLayoutItemLabel,
    QgsLayoutItemLegend, QgsLayoutItemScaleBar, QgsLayoutItemPicture, QgsLayoutItemShape,
    QgsLayoutPoint, QgsLayoutSize, QgsLayoutMeasurement, QgsLayoutItemMapOverview, QgsLayoutItemMapGrid,
    QgsTextFormat, QgsTextBufferSettings, QgsTextBackgroundSettings, QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol,
    QgsSimpleMarkerSymbolLayer, QgsSvgMarkerSymbolLayer, QgsVectorLayer, QgsFeature, QgsGeometry,
    QgsPointXY, QgsField, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsRectangle,
    QgsSingleSymbolRenderer, QgsPalLayerSettings, QgsVectorLayerSimpleLabeling, QgsLegendStyle,
    QgsApplication,
)
from qgis.PyQt.QtCore import QMetaType

from .tools import (
    tool, S, LOGGER, _layer, _canvas, _safe_transform_extent, _is_valid_extent,
    _open_layout_window, _register_layout, _project_scratch_file, _set_legend_auto_update,
)

MM = Qgis.LayoutUnit.Millimeters
ALIGN_H = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
           "right": Qt.AlignmentFlag.AlignRight, "justify": Qt.AlignmentFlag.AlignJustify}
ALIGN_V = {"top": Qt.AlignmentFlag.AlignTop, "middle": Qt.AlignmentFlag.AlignVCenter,
           "bottom": Qt.AlignmentFlag.AlignBottom}

THEMES = {
    # name: (frame/background, header text, panel fill, panel text, accent, section label)
    "dark": ("#1b1d21", "#ffffff", "#f4f1e8", "#1b1d21", "#c62828", "#e0e0e0"),
    "earth": ("#4a3527", "#ffffff", "#fbf7ee", "#2b1d14", "#c62828", "#f3e9dc"),
    "light": ("#eceff1", "#263238", "#ffffff", "#263238", "#c62828", "#455a64"),
    "navy": ("#14263f", "#ffffff", "#f5f7fa", "#14263f", "#d84315", "#cfd8dc"),
}


# ---------------------------------------------------------------- helpers
def _lay(name):
    mgr = QgsProject.instance().layoutManager()
    if not name:
        layouts = mgr.printLayouts()
        if layouts:
            return layouts[0]
        raise ValueError("No layout name provided and active project has no layouts. Create one with create_blank_layout / create_layout first.")
    lay = mgr.layoutByName(str(name))
    if not lay:
        for l in mgr.printLayouts():
            if l.name().lower() == str(name).lower():
                return l
        avail = [l.name() for l in mgr.printLayouts()]
        raise ValueError(f"No layout {name!r}. Available layouts: {avail}. Create it with create_blank_layout / create_layout first.")
    _open_layout_window(lay)
    return lay


def _place(lay, item, x, y, w=None, h=None, item_id=None, rotation=0):
    lay.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(float(x), float(y), MM))
    if w is not None and h is not None:
        item.attemptResize(QgsLayoutSize(float(w), float(h), MM))
    if rotation:
        item.setItemRotation(float(rotation), True)
    if item_id:
        item.setId(str(item_id))
    return item


def _find(lay, item_id):
    it = lay.itemById(str(item_id))
    if not it:
        raise ValueError(f"No item with id {item_id!r} in layout. Use list_layout_items.")
    return it


def _map(lay, map_id=None):
    if map_id:
        it = _find(lay, map_id)
        if not isinstance(it, QgsLayoutItemMap):
            raise ValueError(f"Item {map_id!r} is not a map frame")
        return it
    maps = [i for i in lay.items() if isinstance(i, QgsLayoutItemMap)]
    if not maps:
        raise ValueError("Layout has no map frame yet. Call add_layout_map first.")
    return maps[0]


def _fmt(size=10, color="#000000", bold=False, font=None, italic=False, buffer_color=None, buffer_size=0.0, html=False, letter_spacing=None):
    fmt = QgsTextFormat()
    f = QFont(font) if font else QFont()
    f.setBold(bool(bold))
    f.setItalic(bool(italic))
    if letter_spacing is not None:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(letter_spacing))
    fmt.setFont(f)
    fmt.setSize(float(size))
    fmt.setColor(QColor(color))
    if buffer_color and buffer_size:
        b = QgsTextBufferSettings()
        b.setEnabled(True)
        b.setSize(float(buffer_size))
        b.setColor(QColor(buffer_color))
        fmt.setBuffer(b)
    if html and hasattr(fmt, "setAllowHtmlFormatting"):
        fmt.setAllowHtmlFormatting(True)
    return fmt


def _extent(extent_layer=None, bbox=None, bbox_crs=None, margin=0.05):
    p = QgsProject.instance()
    ext = None
    if bbox:
        b = QgsRectangle(*[float(v) for v in bbox])
        if bbox_crs:
            ext = _safe_transform_extent(b, QgsCoordinateReferenceSystem(bbox_crs), p.crs(), p)
        elif p.crs().isValid() and not p.crs().isGeographic() and abs(b.xMinimum()) <= 180.0 and abs(b.xMaximum()) <= 180.0 and abs(b.yMinimum()) <= 90.0 and abs(b.yMaximum()) <= 90.0:
            # Auto-transform WGS84 lon/lat bbox into projected project CRS so map never renders blank at (110m, -7m)
            ext = _safe_transform_extent(b, QgsCoordinateReferenceSystem("EPSG:4326"), p.crs(), p)
        else:
            ext = b if _is_valid_extent(b) else None
    elif extent_layer:
        try:
            lyr = _layer(extent_layer)
            ext = _safe_transform_extent(lyr.extent(), lyr.crs(), p.crs(), p)
        except Exception:
            ext = None

    if not _is_valid_extent(ext):
        c = _canvas()
        canv_ext = c.extent() if c else None
        if _is_valid_extent(canv_ext):
            ext = QgsRectangle(canv_ext)
        else:
            ext = QgsRectangle(-180, -85, 180, 85)

    if margin and _is_valid_extent(ext):
        ext.scale(1 + float(margin))
    return ext


def _svg_path(name):
    """Resolve an SVG by absolute path, or by name/relative path inside QGIS SVG search paths."""
    if not name:
        return None
    if os.path.isfile(name) or name.startswith(":/"):
        return name
    for root in QgsApplication.svgPaths():
        for cand in (os.path.join(root, name), os.path.join(root, name + ".svg")):
            if os.path.isfile(cand):
                return cand
        hits = glob.glob(os.path.join(root, "**", os.path.basename(name).removesuffix(".svg") + ".svg"), recursive=True)
        if hits:
            return hits[0]
    raise ValueError(f"SVG icon {name!r} not found. Use list_svg_icons(query) to search.")


def marker_symbol(color="#c62828", size=4.0, shape="circle", svg=None, outline_color="#ffffff",
                  outline_width=0.4, icon_background=None, icon_color="#ffffff"):
    """Marker symbol: simple shape, SVG icon, or SVG glyph on a coloured badge (wayfinding style)."""
    layers = []
    if svg and icon_background:
        bg = QgsSimpleMarkerSymbolLayer.create({"name": shape if shape in ("square", "circle") else "square",
                                                "color": QColor(icon_background).name(), "outline_color": outline_color,
                                                "outline_width": str(outline_width), "size": str(size)})
        layers.append(bg)
        ic = QgsSvgMarkerSymbolLayer(_svg_path(svg), float(size) * 0.7)
        ic.setFillColor(QColor(icon_color))
        ic.setStrokeColor(QColor(icon_color))
        layers.append(ic)
    elif svg:
        ic = QgsSvgMarkerSymbolLayer(_svg_path(svg), float(size))
        ic.setFillColor(QColor(color))
        ic.setStrokeColor(QColor(outline_color))
        layers.append(ic)
    else:
        layers.append(QgsSimpleMarkerSymbolLayer.create({"name": shape, "color": QColor(color).name(),
                                                         "outline_color": outline_color,
                                                         "outline_width": str(outline_width), "size": str(size)}))
    return QgsMarkerSymbol(layers)


# ---------------------------------------------------------------- page
@tool("Create an empty print layout (page only) to compose freely with add_layout_* tools. Replaces a layout with the same name. "
      "Use for posters, wayfinding signs, infographics, or any custom composition.",
      {"name": S("string", "layout name"), "page_size": S("string", "A4|A3|A2|A1|A0|Letter|Tabloid, or 'custom'"),
       "orientation": S("string", "landscape|portrait"),
       "width": S("number", "page width mm (only with page_size='custom')"),
       "height": S("number", "page height mm (only with page_size='custom')"),
       "background": S("string", "page colour, default white")})
def create_blank_layout(name="Map", page_size="A4", orientation="landscape", width=None, height=None, background="#ffffff"):
    p = QgsProject.instance()
    mgr = p.layoutManager()
    old = mgr.layoutByName(name)
    if old:
        mgr.removeLayout(old)
    lay = QgsPrintLayout(p)
    lay.initializeDefaults()
    lay.setName(name)
    page = lay.pageCollection().page(0)
    if str(page_size).lower() == "custom" and width and height:
        page.setPageSize(QgsLayoutSize(float(width), float(height), MM))
    else:
        ori = QgsLayoutItemPage.Orientation.Landscape if orientation == "landscape" else QgsLayoutItemPage.Orientation.Portrait
        page.setPageSize(page_size, ori)
    sym = QgsFillSymbol.createSimple({"color": QColor(background).name(), "outline_style": "no"})
    page.setPageStyleSymbol(sym)
    _register_layout(mgr, lay)
    W, H = page.pageSize().width(), page.pageSize().height()
    return {"layout": name, "page_mm": [W, H], "hint": "Origin is the top-left corner; x grows right, y grows down (mm)."}


# ---------------------------------------------------------------- elements
@tool("Add a map frame to a layout at an explicit position. Supports fixed layer sets (e.g. a key map with only basemap + boundaries), "
      "a scale or extent, an overview rectangle showing another map's extent, a configurable coordinate grid (solid/cross, inside/outside, 4-edge UTM km labels) and double-neatline frame styling.",
      {"layout": S("string", ""), "x": S("number", "mm"), "y": S("number", "mm"), "width": S("number", "mm"), "height": S("number", "mm"),
       "item_id": S("string", "unique id, e.g. 'main_map', 'key_map'"),
       "extent_layer": S("string", "fit to this layer"), "bbox": S("array", "[xmin,ymin,xmax,ymax]", items={"type": "number"}),
       "bbox_crs": S("string", "CRS of bbox, default project CRS, e.g. 'EPSG:4326'"),
       "scale": S("number", "fixed scale denominator (applied after extent)"),
       "margin": S("number", "fractional padding around extent, default 0.05"),
       "layers": S("array", "lock this map to these layers (top to bottom); default = all visible layers", items={"type": "string"}),
       "overview_of": S("string", "item id of another map whose extent is drawn as a rectangle on this map"),
       "overview_color": S("string", "overview outline colour, default '#c62828'"),
       "frame_color": S("string", "frame stroke colour, default '#333333'"), "frame_width": S("number", "mm, default 0.3; 0 = no frame"),
       "double_frame": S("boolean", "draw an outer editorial neatline around the map frame"),
       "outer_frame_gap": S("number", "gap mm between inner and outer neatline, default 1.2"),
       "outer_frame_width": S("number", "outer neatline stroke width mm, default 0.25"),
       "outer_frame_color": S("string", "outer neatline colour, defaults to frame_color"),
       "background": S("string", "map background colour"),
       "grid": S("boolean", "draw a coordinate grid"), "grid_interval": S("number", "grid interval in map units"),
       "grid_style": S("string", "cross|solid|frame_only|markers, default cross"),
       "grid_color": S("string", "grid line colour, default '#94a3b8'"),
       "grid_width": S("number", "grid line width mm, default 0.15"),
       "grid_opacity": S("number", "grid line opacity 0..1, default 0.6"),
       "grid_frame_style": S("string", "none|exterior_ticks|interior_ticks|zebra|line_border, default none"),
       "grid_annotation_position": S("string", "inside|outside, default inside"),
       "grid_annotation_sides": S("array", "edges to annotate, e.g. ['left','right','top','bottom']", items={"type": "string"}),
       "grid_annotation_format": S("string", "auto|decimal|km|dm|dms (use 'km' for UTM km edge labels like 700, 9125)"),
       "grid_font_size": S("number", "grid annotation font pt, default 6.0"),
       "grid_font_color": S("string", "grid annotation colour, default '#55504a'"),
       "grid_crs": S("string", "optional CRS authid for the grid (e.g. 'EPSG:4326' graticule on projected map)"),
       "clip_circle": S("boolean", "clip this map frame to an inscribed circle (for magnifier lenses & dual hemisphere insets)"),
       "clip_border_color": S("string", "stroke colour of the circular clip ring, default '#ffffff'"),
       "clip_border_width": S("number", "stroke width mm of the circular clip ring, default 0.6"),
       "map_crs": S("string", "optional CRS override for this map item (e.g. polar stereographic inset on a world plate)"),
       "rotation": S("number", "map rotation degrees")})
def add_layout_map(layout=None, x=0, y=0, width=100, height=100, item_id=None, extent_layer=None, bbox=None, bbox_crs=None, scale=None,
                   margin=0.05, layers=None, overview_of=None, overview_color="#c62828", frame_color="#333333",
                   frame_width=0.3, double_frame=False, outer_frame_gap=1.2, outer_frame_width=0.25, outer_frame_color=None,
                   background=None, grid=False, grid_interval=None, grid_style="cross", grid_color="#94a3b8",
                   grid_width=0.15, grid_opacity=0.6, grid_frame_style="none", grid_annotation_position="inside",
                   grid_annotation_sides=None, grid_annotation_format="auto", grid_font_size=6.0, grid_font_color="#55504a",
                   grid_crs=None, clip_circle=False, clip_border_color="#ffffff", clip_border_width=0.6,
                   map_crs=None, rotation=None, cover=False, **kwargs):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    mp = QgsLayoutItemMap(lay)
    mp.setRect(0, 0, 10, 10)
    def _crs_obj(s):
        if isinstance(s, str) and s.strip().startswith("+proj"):
            return QgsCoordinateReferenceSystem("PROJ:" + s.strip())
        return QgsCoordinateReferenceSystem(s)

    proj_crs = QgsProject.instance().crs()
    target_mc = _crs_obj(map_crs) if map_crs else proj_crs
    if not target_mc.isValid():
        target_mc = proj_crs
    mp.setCrs(target_mc)
    _place(lay, mp, x, y, width, height, item_id)
    if map_crs and bbox and bbox_crs:
        bc = _crs_obj(bbox_crs)
        ext_raw = QgsRectangle(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
        if bc.isValid() and bc != target_mc:
            ext = _safe_transform_extent(ext_raw, bc, target_mc, QgsProject.instance())
        else:
            ext = ext_raw
        if not cover and margin:
            ext.grow(max(ext.width(), ext.height()) * float(margin))
    else:
        ext = _extent(extent_layer, bbox, bbox_crs, 0.0 if cover else margin)
        if target_mc != proj_crs and _is_valid_extent(ext):
            ext = _safe_transform_extent(ext, proj_crs, target_mc, QgsProject.instance())
    if cover and _is_valid_extent(ext) and float(width) > 0 and float(height) > 0:
        f_ar = float(width) / float(height)
        e_ar = ext.width() / max(ext.height(), 1e-12)
        cx, cy = ext.center().x(), ext.center().y()
        if e_ar < f_ar:
            nw, nh = ext.width(), ext.width() / f_ar
        else:
            nh, nw = ext.height(), ext.height() * f_ar
        ext = QgsRectangle(cx - nw * 0.5, cy - nh * 0.5, cx + nw * 0.5, cy + nh * 0.5)
        mp.setExtent(ext)
    else:
        mp.zoomToExtent(ext)
    if scale:
        mp.setScale(float(scale))
    if layers:
        mp.setLayers([_layer(l) for l in layers])
        mp.setKeepLayerSet(True)
    if rotation:
        mp.setMapRotation(float(rotation))
    if clip_circle:
        mp.setFrameEnabled(False)
        clip_sh = QgsLayoutItemShape(lay)
        clip_sh.setShapeType(QgsLayoutItemShape.Shape.Ellipse)
        clip_sh.setSymbol(QgsFillSymbol.createSimple({
            "color": "0,0,0,0",
            "outline_style": "solid" if float(clip_border_width or 0) > 0 else "no",
            "outline_color": QColor(clip_border_color or "#ffffff").name(),
            "outline_width": str(float(clip_border_width or 0.6)),
            "outline_width_unit": "MM",
        }))
        _place(lay, clip_sh, x, y, width, height, f"{item_id or 'map'}_clip_circle")
        if hasattr(mp, "itemClippingSettings"):
            cs = mp.itemClippingSettings()
            cs.setSourceItem(clip_sh)
            cs.setEnabled(True)
            cs.setForceLabelsInsideClipPath(True)
            # Keep ellipse ring border cleanly on top of clipped map
            clip_sh.setZValue(mp.zValue() + 0.5)
    elif frame_width and float(frame_width) > 0:
        mp.setFrameEnabled(True)
        mp.setFrameStrokeColor(QColor(frame_color))
        mp.setFrameStrokeWidth(QgsLayoutMeasurement(float(frame_width), MM))
    if background:
        mp.setBackgroundColor(QColor(background))
    if double_frame:
        gap = float(outer_frame_gap or 1.2)
        outer = QgsLayoutItemShape(lay)
        outer.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
        outer.setSymbol(QgsFillSymbol.createSimple({
            "color": "0,0,0,0",
            "outline_style": "solid",
            "outline_color": QColor(outer_frame_color or frame_color or "#333333").name(),
            "outline_width": str(float(outer_frame_width or 0.25)),
            "outline_width_unit": "MM",
        }))
        _place(lay, outer, float(x) - gap, float(y) - gap, float(width) + 2 * gap, float(height) + 2 * gap,
               f"{item_id or 'map'}_outer_frame")
    if overview_of:
        src = _map(lay, overview_of)
        ov = QgsLayoutItemMapOverview("overview", mp)
        ov.setLinkedMap(src)
        ov.setFrameSymbol(QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": QColor(overview_color).name(),
                                                      "outline_width": "0.8"}))
        mp.overviews().addOverview(ov)
    if grid:
        g = QgsLayoutItemMapGrid("grid", mp)
        style_map = {
            "cross": QgsLayoutItemMapGrid.GridStyle.Cross,
            "solid": QgsLayoutItemMapGrid.GridStyle.Solid,
            "frame_only": QgsLayoutItemMapGrid.GridStyle.FrameAnnotationsOnly,
            "markers": QgsLayoutItemMapGrid.GridStyle.Markers,
        }
        g_st = style_map.get(str(grid_style or "cross").strip().lower(), QgsLayoutItemMapGrid.GridStyle.Cross)
        g.setStyle(g_st)
        if g_st == QgsLayoutItemMapGrid.GridStyle.Cross:
            g.setCrossLength(1.5)

        if grid_crs:
            gc = QgsCoordinateReferenceSystem(grid_crs)
            if gc.isValid():
                g.setCrs(gc)
                map_crs = gc
            else:
                map_crs = mp.crs() if hasattr(mp, "crs") and mp.crs().isValid() else QgsProject.instance().crs()
        else:
            map_crs = mp.crs() if hasattr(mp, "crs") and mp.crs().isValid() else QgsProject.instance().crs()

        grid_ext = mp.extent()
        if grid_crs and map_crs != mp.crs():
            tr_ext = _safe_transform_extent(grid_ext, mp.crs(), map_crs, QgsProject.instance())
            if _is_valid_extent(tr_ext):
                grid_ext = tr_ext

        fmt_key = str(grid_annotation_format or "auto").strip().lower()
        if map_crs.isGeographic():
            iv = float(grid_interval) if grid_interval else max(round(max(grid_ext.width(), grid_ext.height()) / 4, 3), 0.001)
            g.setIntervalX(iv)
            g.setIntervalY(iv)
            if fmt_key == "dms":
                g.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.DegreeMinuteSecond)
                g.setAnnotationPrecision(0)
            elif fmt_key == "decimal":
                g.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.Decimal)
                g.setAnnotationPrecision(2)
            else:
                g.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.DegreeMinute)
                g.setAnnotationPrecision(1)
        else:
            raw_iv = float(grid_interval) if grid_interval else max(grid_ext.width(), grid_ext.height()) / 5
            mag = 10 ** math.floor(math.log10(max(raw_iv, 1)))
            iv = max(round(raw_iv / mag) * mag, mag)
            g.setIntervalX(iv)
            g.setIntervalY(iv)
            if fmt_key == "km":
                g.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.CustomFormat)
                g.setAnnotationExpression("to_string(round(@grid_number / 1000))")
            else:
                g.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.Decimal)
                g.setAnnotationPrecision(0)

        # Optional grid frame tick style
        fs_map = {
            "none": QgsLayoutItemMapGrid.FrameStyle.NoFrame,
            "exterior_ticks": QgsLayoutItemMapGrid.FrameStyle.ExteriorTicks,
            "interior_ticks": QgsLayoutItemMapGrid.FrameStyle.InteriorTicks,
            "zebra": QgsLayoutItemMapGrid.FrameStyle.Zebra,
            "line_border": QgsLayoutItemMapGrid.FrameStyle.LineBorder,
        }
        g_fs = fs_map.get(str(grid_frame_style or "none").strip().lower(), QgsLayoutItemMapGrid.FrameStyle.NoFrame)
        g.setFrameStyle(g_fs)
        if g_fs != QgsLayoutItemMapGrid.FrameStyle.NoFrame:
            g.setFrameWidth(1.4)
            g.setFramePenSize(0.25)
            g.setFramePenColor(QColor(grid_font_color or "#55504a"))

        g.setAnnotationEnabled(True)
        g.setAnnotationTextFormat(_fmt(float(grid_font_size or 6.0), grid_font_color or "#55504a"))
        pos_enum = (
            QgsLayoutItemMapGrid.AnnotationPosition.OutsideMapFrame
            if str(grid_annotation_position or "inside").strip().lower() == "outside"
            else QgsLayoutItemMapGrid.AnnotationPosition.InsideMapFrame
        )
        sides = {str(s).strip().lower() for s in (grid_annotation_sides or ["left", "bottom"])}
        side_map = {
            "left": QgsLayoutItemMapGrid.BorderSide.Left,
            "right": QgsLayoutItemMapGrid.BorderSide.Right,
            "top": QgsLayoutItemMapGrid.BorderSide.Top,
            "bottom": QgsLayoutItemMapGrid.BorderSide.Bottom,
        }
        for s_name, s_enum in side_map.items():
            g.setAnnotationPosition(pos_enum, s_enum)
            if s_name in sides:
                g.setAnnotationDisplay(QgsLayoutItemMapGrid.DisplayMode.ShowAll, s_enum)
            else:
                g.setAnnotationDisplay(QgsLayoutItemMapGrid.DisplayMode.HideAll, s_enum)
        if pos_enum == QgsLayoutItemMapGrid.AnnotationPosition.OutsideMapFrame:
            g.setAnnotationFrameDistance(1.8 if double_frame else 1.2)
            g.setAnnotationDirection(QgsLayoutItemMapGrid.AnnotationDirection.Horizontal, QgsLayoutItemMapGrid.BorderSide.Left)
            g.setAnnotationDirection(QgsLayoutItemMapGrid.AnnotationDirection.Horizontal, QgsLayoutItemMapGrid.BorderSide.Right)
        else:
            g.setAnnotationDirection(QgsLayoutItemMapGrid.AnnotationDirection.Vertical, QgsLayoutItemMapGrid.BorderSide.Left)

        line_col = QColor(grid_color or "#94a3b8")
        line_col.setAlphaF(max(0.0, min(1.0, float(grid_opacity if grid_opacity is not None else 0.6))))
        lsym = QgsLineSymbol.createSimple({
            "color": f"{line_col.red()},{line_col.green()},{line_col.blue()},{line_col.alpha()}",
            "width": str(float(grid_width or 0.15)),
        })
        g.setLineSymbol(lsym)
        mp.grids().addGrid(g)
    lay.refresh()
    return {"item_id": mp.id() or mp.uuid(), "scale": round(mp.scale()), "extent": [ext.xMinimum(), ext.yMinimum(), ext.xMaximum(), ext.yMaximum()]}


@tool("Add a rectangle, rounded rectangle, ellipse or triangle shape (header bands, panel backgrounds, badges, dividers).",
      {"layout": S("string", ""), "x": S("number", "mm"), "y": S("number", "mm"), "width": S("number", "mm"), "height": S("number", "mm"),
       "item_id": S("string", ""), "shape": S("string", "rectangle|ellipse|triangle, default rectangle"),
       "fill": S("string", "fill colour, 'none' for transparent"), "stroke": S("string", "outline colour, 'none' for no outline"),
       "stroke_width": S("number", "mm, default 0.3"), "corner_radius": S("number", "mm, rounded corners for rectangles"),
       "opacity": S("number", "0..1"), "rotation": S("number", "clockwise rotation degrees (0, 90, 180, 270)")})
def add_layout_shape(layout=None, x=0, y=0, width=10, height=10, item_id=None, shape="rectangle", fill="#ffffff", stroke="none",
                     stroke_width=0.3, corner_radius=0, opacity=None, rotation=0, **kwargs):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    it = QgsLayoutItemShape(lay)
    kinds = {"rectangle": QgsLayoutItemShape.Shape.Rectangle, "ellipse": QgsLayoutItemShape.Shape.Ellipse,
             "triangle": QgsLayoutItemShape.Shape.Triangle}
    it.setShapeType(kinds.get(shape, QgsLayoutItemShape.Shape.Rectangle))
    props = {"color": "0,0,0,0" if fill in (None, "none") else QColor(fill).name(),
             "outline_style": "no" if stroke in (None, "none") else "solid",
             "outline_color": "#000000" if stroke in (None, "none") else QColor(stroke).name(),
             "outline_width": str(stroke_width), "outline_width_unit": "MM"}
    it.setSymbol(QgsFillSymbol.createSimple(props))
    if corner_radius:
        it.setCornerRadius(QgsLayoutMeasurement(float(corner_radius), MM))
    if opacity is not None:
        it.setItemOpacity(float(opacity))
    _place(lay, it, x, y, width, height, item_id, rotation=rotation)
    return {"item_id": it.id() or it.uuid()}


@tool("Add a text box. Supports font, size, colour, bold/italic, letter_spacing, alignment, rotation, a background fill, padding and simple inline HTML "
      "(<b>, <i>, <br>, <span style='font-size:..;color:..'>) for mixed styles such as multilingual titles.",
      {"layout": S("string", ""), "x": S("number", "mm"), "y": S("number", "mm"), "width": S("number", "mm"), "height": S("number", "mm"),
       "text": S("string", "text; may contain QGIS expressions in [% %]"), "item_id": S("string", ""),
       "size": S("number", "pt, default 10"), "color": S("string", "default '#000000'"), "font": S("string", "font family"),
       "bold": S("boolean", ""), "italic": S("boolean", ""), "letter_spacing": S("number", "pt tracking, e.g. 1.5 for tracked uppercase kickers"),
       "align": S("string", "left|center|right|justify"), "valign": S("string", "top|middle|bottom"),
       "background": S("string", "fill colour behind text"), "frame_color": S("string", "outline colour"),
       "padding": S("number", "mm, default 1"), "html": S("boolean", "allow inline HTML formatting"),
       "halo_color": S("string", "text halo colour"), "halo_size": S("number", "halo mm"),
       "opacity": S("number", "item opacity 0..1 (for translucent editorial display typography)"),
       "rotation": S("number", "clockwise rotation degrees (0, 90, 180, 270)")})
def add_layout_text(layout=None, x=0, y=0, width=50, height=10, text="", item_id=None, size=10, color="#000000", font=None, bold=False,
                    italic=False, letter_spacing=None, align="left", valign="middle", background=None, frame_color=None, padding=1.0,
                    html=False, halo_color=None, halo_size=0, opacity=None, rotation=0, **kwargs):
    if "margin_mm" in kwargs:
        padding = kwargs["margin_mm"]
    elif "margin" in kwargs:
        padding = kwargs["margin"]
    elif "padding_mm" in kwargs:
        padding = kwargs["padding_mm"]

    margin_x = float(kwargs.get("margin_x", padding))
    margin_y = float(kwargs.get("margin_y", padding))

    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    it = QgsLayoutItemLabel(lay)
    if html:
        import re as _re
        it.setMode(QgsLayoutItemLabel.Mode.ModeHtml)
        # Normalize inline px font sizes to pt so Qt ModeHtml respects proportions at print DPI
        text = _re.sub(r"font-size\s*:\s*(\d+(?:\.\d+)?)px", r"font-size:\1pt", text, flags=_re.IGNORECASE)
        base_fam = _html.escape(font or "DejaVu Sans")
        base_col = QColor(color or "#000000").name()
        base_al = align if align in ("left", "center", "right", "justify") else "left"
        base_sz = float(size or 10)
        if "<div" not in text.lower():
            text = (
                f"<div style='font-family:{base_fam},sans-serif;font-size:{base_sz}pt;"
                f"color:{base_col};text-align:{base_al};line-height:1.25;'>{text}</div>"
            )
    it.setText(text)
    it.setTextFormat(_fmt(size, color, bold, font, italic, halo_color, halo_size, html, letter_spacing=letter_spacing))
    it.setHAlign(ALIGN_H.get(align, Qt.AlignmentFlag.AlignLeft))
    it.setVAlign(ALIGN_V.get(valign, Qt.AlignmentFlag.AlignVCenter))
    it.setMarginX(margin_x)
    it.setMarginY(margin_y)
    if background:
        it.setBackgroundEnabled(True)
        it.setBackgroundColor(QColor(background))
    if frame_color:
        it.setFrameEnabled(True)
        it.setFrameStrokeColor(QColor(frame_color))
    if opacity is not None:
        it.setItemOpacity(max(0.0, min(1.0, float(opacity))))
    _place(lay, it, x, y, width, height, item_id, rotation=rotation)
    return {"item_id": it.id() or it.uuid()}


@tool("Add a picture: photo (PNG/JPG), logo, or SVG icon, from a local path or http(s) URL. Pictures keep aspect ratio inside the box.",
      {"layout": S("string", ""), "x": S("number", "mm"), "y": S("number", "mm"), "width": S("number", "mm"), "height": S("number", "mm"),
       "path": S("string", "file path, URL, or QGIS SVG name (see list_svg_icons)"), "item_id": S("string", ""),
       "fit": S("string", "zoom (keep aspect, default) | stretch | clip | zoom_resize"),
       "frame_color": S("string", "optional border colour"), "svg_fill": S("string", "fill colour for parametrised SVGs"),
       "opacity": S("number", "item opacity 0..1"),
       "rotation": S("number", "clockwise rotation degrees (0, 90, 180, 270)")})
def add_layout_picture(layout=None, x=0, y=0, width=10, height=10, path="", item_id=None, fit="zoom", frame_color=None, svg_fill=None, opacity=None, rotation=0, **kwargs):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    it = QgsLayoutItemPicture(lay)
    src = path
    if not path.startswith(("http://", "https://", ":/")) and not os.path.isfile(path):
        src = _svg_path(path)
    it.setPicturePath(src)
    modes = {"zoom": QgsLayoutItemPicture.ResizeMode.Zoom, "stretch": QgsLayoutItemPicture.ResizeMode.Stretch,
             "clip": QgsLayoutItemPicture.ResizeMode.Clip, "zoom_resize": QgsLayoutItemPicture.ResizeMode.ZoomResizeFrame}
    it.setResizeMode(modes.get(fit, QgsLayoutItemPicture.ResizeMode.Zoom))
    if svg_fill:
        it.setSvgFillColor(QColor(svg_fill))
    if frame_color:
        it.setFrameEnabled(True)
        it.setFrameStrokeColor(QColor(frame_color))
    if opacity is not None:
        it.setItemOpacity(max(0.0, min(1.0, float(opacity))))
    _place(lay, it, x, y, width, height, item_id, rotation=rotation)
    return {"item_id": it.id() or it.uuid(), "source": src}


@tool("Add a fully configurable legend: linked map, layer subset and order, title, columns, font sizes, symbol size, background and frame. "
      "Hide layer group headers for clean POI legends.",
      {"layout": S("string", ""), "x": S("number", "mm"), "y": S("number", "mm"),
       "width": S("number", "mm (optional; legend auto-sizes if omitted)"), "height": S("number", "mm (optional)"),
       "item_id": S("string", ""), "map_id": S("string", "linked map item id, default first map"),
       "title": S("string", "legend title, default 'Legend'; '' for none"),
       "layers": S("array", "only these layers, in this order", items={"type": "string"}),
       "columns": S("integer", "default 1"), "title_size": S("number", "pt, default 12"), "item_size": S("number", "pt, default 9"),
       "layer_title_size": S("number", "pt for layer headings, default 10"),
       "hide_layer_titles": S("boolean", "hide layer names, show only categories"),
       "symbol_width": S("number", "mm, default 6"), "symbol_height": S("number", "mm, default 4"),
       "text_color": S("string", ""), "background": S("string", "fill colour, 'none' for transparent"),
       "frame_color": S("string", "outline colour, 'none' for no frame"),
       "filter_by_map": S("boolean", "only show symbols visible in the map extent")})
def add_layout_legend(layout=None, x=0, y=0, width=None, height=None, item_id=None, map_id=None, title="Legend", layers=None,
                      columns=1, title_size=12, item_size=9, layer_title_size=10, hide_layer_titles=False,
                      symbol_width=6, symbol_height=4, text_color="#222222", background="#ffffff", frame_color="#999999",
                      filter_by_map=False, **kwargs):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    lg = QgsLayoutItemLegend(lay)
    lg.setTitle(title or "")
    lay.addLayoutItem(lg)
    lg.setLinkedMap(_map(lay, map_id))
    if layers:
        _set_legend_auto_update(lg, False)
        root = lg.model().rootGroup()
        root.clear()
        for n in layers:
            try:
                lyr = _layer(n)
                if lyr:
                    root.addLayer(lyr)
            except Exception as exc:
                LOGGER.debug(f"Skipping legend layer {n!r}: {exc}")
    else:
        # Auto-exclude background basemaps, hillshades, and raw grayscale tiles
        skip_terms = ("esri", "osm", "carto", "basemap", "hillshade", "xyz", "canvas", "satellite", "terrain")
        _set_legend_auto_update(lg, False)
        root = lg.model().rootGroup()
        for ch in list(root.children()):
            low = ch.name().lower() if hasattr(ch, "name") else ""
            if any(st in low for st in skip_terms):
                root.removeChildNode(ch)
        if len(root.children()) == 0:
            _set_legend_auto_update(lg, True)
            root = lg.model().rootGroup()
    if hide_layer_titles:
        from qgis.core import QgsLegendRenderer
        _set_legend_auto_update(lg, False)
        for node in root.findLayers():
            QgsLegendRenderer.setNodeLegendStyle(node, QgsLegendStyle.Style.Hidden)
        lg.updateLegend()
    lg.setColumnCount(int(columns))
    lg.setSplitLayer(int(columns) > 1)
    for style, sz, bold in ((QgsLegendStyle.Style.Title, title_size, True),
                            (QgsLegendStyle.Style.Subgroup, layer_title_size, True),
                            (QgsLegendStyle.Style.Group, layer_title_size, True),
                            (QgsLegendStyle.Style.SymbolLabel, item_size, False)):
        lg.rstyle(style).setTextFormat(_fmt(sz, text_color, bold))
    lg.setSymbolWidth(float(symbol_width))
    lg.setSymbolHeight(float(symbol_height))
    lg.setLegendFilterByMapEnabled(bool(filter_by_map))
    if background and background != "none":
        lg.setBackgroundEnabled(True)
        lg.setBackgroundColor(QColor(background))
    else:
        lg.setBackgroundEnabled(False)
    if frame_color and frame_color != "none":
        lg.setFrameEnabled(True)
        lg.setFrameStrokeColor(QColor(frame_color))
    lg.attemptMove(QgsLayoutPoint(float(x), float(y), MM))
    if width and height:
        lg.setResizeToContents(False)
        lg.attemptResize(QgsLayoutSize(float(width), float(height), MM))
    if item_id:
        lg.setId(str(item_id))
    lg.adjustBoxSize() if not (width and height) else None
    lay.refresh()
    return {"item_id": lg.id() or lg.uuid()}


@tool("Add a scale bar linked to a map frame. Choose style, units and segments, e.g. 'Stepped Line', 'Single Box', 'Double Box', 'Line Ticks Down', 'Line Ticks Up', 'Line Ticks Middle', 'Numeric'. Supports safe auto-positioning ('bottom-left', 'bottom-right', 'top-left') so the bar never spills outside the map frame.",
      {"layout": S("string", ""), "x": S("number", "mm (optional if position is given)"), "y": S("number", "mm (optional if position is given)"), "item_id": S("string", ""),
       "map_id": S("string", "linked map id, default first map"),
       "style": S("string", "'Stepped Line' | 'Single Box' | 'Double Box' | 'Line Ticks Up' | 'Line Ticks Middle' | 'Line Ticks Down' | 'Hollow' | 'Numeric'"),
       "position": S("string", "'bottom-left' | 'bottom-right' | 'top-left' | 'top-right' (auto-positions safely inside the map)"),
       "units": S("string", "m|km|mi|ft, default km (or m for large scales)"),
       "segments": S("integer", "right segments, default 2 (clean and compact)"), "units_per_segment": S("number", "e.g. 100 for 100 m steps"),
       "max_width": S("number", "maximum bar width mm, default 42"),
       "height": S("number", "bar height mm, default 2.0"), "font_size": S("number", "pt, default 6.5"),
       "color": S("string", "primary bar and text colour, default '#1e293b'"),
       "secondary_color": S("string", "alternating box fill colour, default '#ffffff'"),
       "background": S("string", "optional fill behind bar (default '#ffffff' card, or 'none')"),
       "frame_color": S("string", "optional border stroke for the background card (default 'none')")})
def add_layout_scalebar(layout=None, x=None, y=None, item_id=None, map_id=None, style="Stepped Line", position=None,
                        units=None, segments=2, units_per_segment=None, max_width=42.0, height=2.0, font_size=6.5, color="#1e293b",
                        secondary_color="#ffffff", background="#ffffff", frame_color=None, **kwargs):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    mp = _map(lay, map_id)
    sb = QgsLayoutItemScaleBar(lay)
    sb.setStyle(style or "Stepped Line")
    sb.setLinkedMap(mp)
    du = Qgis.DistanceUnit
    if not units:
        units = "m" if mp.scale() < 15000 else "km"
    umap = {"m": (du.Meters, "m"), "km": (du.Kilometers, "km"), "mi": (du.Miles, "mi"), "ft": (du.Feet, "ft")}
    unit, label = umap.get(units, (du.Kilometers, "km"))
    sb.applyDefaultSize(unit)
    sb.setUnitLabel(label)
    sb.setNumberOfSegmentsLeft(0)
    sb.setNumberOfSegments(int(segments or 2))
    if units_per_segment:
        sb.setSegmentSizeMode(Qgis.ScaleBarSegmentSizeMode.Fixed)
        sb.setUnitsPerSegment(float(units_per_segment))
    elif hasattr(sb, "setSegmentSizeMode") and hasattr(Qgis, "ScaleBarSegmentSizeMode"):
        sb.setSegmentSizeMode(Qgis.ScaleBarSegmentSizeMode.FitWidth)
        if hasattr(sb, "setMaximumBarWidth"):
            sb.setMaximumBarWidth(float(max_width or 42.0))
        if hasattr(sb, "setMinimumBarWidth"):
            sb.setMinimumBarWidth(max(18.0, float(max_width or 42.0) * 0.5))

    sb.setHeight(float(height or 2.0))
    sb.setTextFormat(_fmt(font_size or 6.5, color))
    if hasattr(sb, "setBoxContentSpace"):
        sb.setBoxContentSpace(1.2)
    if hasattr(sb, "setLabelBarSpace"):
        sb.setLabelBarSpace(1.0)

    # Sophisticated fill & line styling (distinct cartographic aesthetics)
    if hasattr(sb, "fillSymbol") and sb.fillSymbol():
        fs = sb.fillSymbol().clone()
        fs.setColor(QColor(color))
        sb.setFillSymbol(fs)
    if hasattr(sb, "alternateFillSymbol") and sb.alternateFillSymbol():
        afs = sb.alternateFillSymbol().clone()
        afs.setColor(QColor(secondary_color or "#ffffff"))
        sb.setAlternateFillSymbol(afs)
    if hasattr(sb, "lineSymbol") and sb.lineSymbol():
        ls = sb.lineSymbol().clone()
        ls.setColor(QColor(color))
        ls.setWidth(0.25)
        sb.setLineSymbol(ls)

    # Sleek card container so the scalebar never blends into background features
    if background and str(background).lower() != "none":
        sb.setBackgroundEnabled(True)
        sb.setBackgroundColor(QColor(background))
    else:
        sb.setBackgroundEnabled(False)
    if frame_color and str(frame_color).lower() != "none":
        sb.setFrameEnabled(True)
        sb.setFrameStrokeColor(QColor(frame_color))
        sb.setFrameStrokeWidth(QgsLayoutMeasurement(0.2, MM))
    else:
        sb.setFrameEnabled(False)

    lay.addLayoutItem(sb)
    sb.update()
    sb_w = sb.sizeWithUnits().width()
    sb_h = sb.sizeWithUnits().height()

    # Smart positioning & safe bounds calculation relative to linked map
    map_pos = mp.positionWithUnits()
    map_sz = mp.sizeWithUnits()
    map_x = map_pos.x()
    map_y = map_pos.y()
    map_bottom = map_y + map_sz.height()
    map_right = map_x + map_sz.width()

    pad = 5.0
    pos_choice = position or kwargs.get("anchor")
    if pos_choice == "bottom-left" or (x is None and y is None and pos_choice != "bottom-right"):
        target_x = map_x + pad
        target_y = map_bottom - sb_h - pad
    elif pos_choice == "bottom-right":
        target_x = map_right - sb_w - pad
        target_y = map_bottom - sb_h - pad
    elif pos_choice == "top-left":
        target_x = map_x + pad
        target_y = map_y + pad
    elif pos_choice == "top-right":
        target_x = map_right - sb_w - pad
        target_y = map_y + pad
    else:
        target_x = float(x) if x is not None else (map_x + pad)
        target_y = float(y) if y is not None else (map_bottom - sb_h - pad)

    # Clamp only when auto-positioned or placed inside the map frame vertically (allow explicit footer placement below map_bottom)
    if pos_choice or (map_y <= target_y <= map_bottom and map_x <= target_x <= map_right):
        if map_x <= target_x <= map_right and target_y + sb_h > map_bottom:
            target_y = max(map_y + 2.0, map_bottom - sb_h - pad)
        if map_x <= target_x <= map_right and target_x + sb_w > map_right:
            target_x = max(map_x + pad, map_right - sb_w - pad)

    sb.attemptMove(QgsLayoutPoint(target_x, target_y, MM))
    if item_id:
        sb.setId(str(item_id))
    sb.update()
    return {"item_id": sb.id() or sb.uuid(), "units": label, "style": sb.style(), "x": round(target_x, 1), "y": round(target_y, 1)}


@tool("Add a north arrow linked to a map frame (rotates with the map). Supports 'editorial_split' (crisp minimalist two-tone split triangle with custom letter 'U'/'N'), 'default', 'circle', 'simple', or an SVG path.",
      {"layout": S("string", ""), "x": S("number", "mm"), "y": S("number", "mm"), "size": S("number", "mm, default 12"),
       "item_id": S("string", ""), "map_id": S("string", "default first map"),
       "style": S("string", "'editorial_split' | 'default' | 'circle' | 'simple' | path/name of an SVG arrow"),
       "label": S("string", "north letter for editorial_split style, e.g. 'U' (Utara) or 'N' (North), default 'N'"),
       "color": S("string", "fill colour for parametrised arrows, default '#222222'")})
def add_layout_north_arrow(layout=None, x=0, y=0, size=12, item_id=None, map_id=None, style="default", label="N", color="#222222", **kwargs):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    na = QgsLayoutItemPicture(lay)
    if str(style or "").strip().lower() in ("editorial_split", "split", "editorial", "topographic"):
        letter = _html.escape(str(label or "N")[:2].upper())
        col = QColor(color or "#222222").name()
        svg_str = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 110" width="60" height="110">'
            f'<text x="30" y="20" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" '
            f'font-size="16" font-weight="700" fill="{col}">{letter}</text>'
            f'<polygon points="30,28 17,98 30,84" fill="{col}" stroke="{col}" stroke-width="1.4" stroke-linejoin="miter"/>'
            f'<polygon points="30,28 43,98 30,84" fill="#f7f5ef" stroke="{col}" stroke-width="1.4" stroke-linejoin="miter"/>'
            f'</svg>'
        )
        svg_file = _project_scratch_file(f"north_editorial_{letter.lower()}", ".svg")
        with open(svg_file, "w", encoding="utf-8") as fh:
            fh.write(svg_str)
        na.setPicturePath(svg_file)
        na.setLinkedMap(_map(lay, map_id))
        _place(lay, na, x, y, float(size) * 0.65, float(size) * 1.25, item_id)
        return {"item_id": na.id() or na.uuid(), "source": svg_file}

    presets = {"default": ":/images/north_arrows/layout_default_north_arrow.svg",
               "circle": "arrows/NorthArrow_04.svg", "simple": "arrows/NorthArrow_02.svg"}
    path = presets.get(style, style)
    try:
        na.setPicturePath(path if path.startswith(":/") else _svg_path(path))
    except ValueError:
        na.setPicturePath(presets["default"])
    na.setSvgFillColor(QColor(color))
    na.setLinkedMap(_map(lay, map_id))
    _place(lay, na, x, y, size, size * 1.3, item_id)
    return {"item_id": na.id() or na.uuid()}


# ---------------------------------------------------------------- inspect & edit
@tool("List all items in a layout with id, type, position and size (mm) and text excerpt, to plan edits or check overlaps.",
      {"layout": S("string", "")})
def list_layout_items(layout=None, **kwargs):
    target = layout or kwargs.get("layout_name") or kwargs.get("name")
    lay = _lay(target)
    page = lay.pageCollection().page(0).pageSize()
    out = []
    for it in lay.items():
        if not hasattr(it, "positionWithUnits") or not hasattr(it, "uuid"):
            continue
        if isinstance(it, QgsLayoutItemPage):
            continue
        pos, sz = it.positionWithUnits(), it.sizeWithUnits()
        d = {"id": it.id() or "", "uuid": it.uuid(), "type": type(it).__name__.replace("QgsLayoutItem", ""),
             "x": round(pos.x(), 1), "y": round(pos.y(), 1), "w": round(sz.width(), 1), "h": round(sz.height(), 1),
             "z": it.zValue(), "visible": it.isVisible()}
        if isinstance(it, QgsLayoutItemLabel):
            d["text"] = it.text()[:80]
        if isinstance(it, QgsLayoutItemMap):
            d["scale"] = round(it.scale())
        rot = round(float(it.itemRotation()), 2)
        if abs(rot) > 1e-3:
            d["rotation"] = rot
        out.append(d)
    return {"page_mm": [page.width(), page.height()], "items": sorted(out, key=lambda d: (d["y"], d["x"]))}


@tool("Move, resize, retext, restyle, rotate, reorder, hide or delete a layout item by id (or uuid). For maps also change scale/extent.",
      {"layout": S("string", ""), "item_id": S("string", "id or uuid"),
       "x": S("number", "mm"), "y": S("number", "mm"), "width": S("number", "mm"), "height": S("number", "mm"),
       "text": S("string", "new label text"), "size": S("number", "label font pt"), "color": S("string", "label text colour"),
       "background": S("string", "background colour"), "visible": S("boolean", ""), "delete": S("boolean", ""),
       "z": S("number", "stacking order (higher = on top)"), "rotation": S("number", "clockwise rotation degrees"),
       "scale": S("number", "map scale denominator"),
       "extent_layer": S("string", "map: fit to layer"), "bbox": S("array", "map: [xmin,ymin,xmax,ymax] project CRS", items={"type": "number"})})
def update_layout_item(layout=None, item_id=None, x=None, y=None, width=None, height=None, text=None, size=None, color=None,
                       background=None, visible=None, delete=False, z=None, rotation=None, scale=None, extent_layer=None, bbox=None, **kwargs):
    target = layout or kwargs.get("layout_name") or kwargs.get("name")
    lay = _lay(target)
    target_item_id = item_id or kwargs.get("id") or kwargs.get("item")
    if not target_item_id:
        raise ValueError("Missing item_id parameter.")
    it = lay.itemById(str(target_item_id)) or lay.itemByUuid(str(target_item_id))
    if not it:
        raise ValueError(f"No item {target_item_id!r}. Use list_layout_items.")
    if delete:
        lay.removeLayoutItem(it)
        return {"deleted": item_id}
    pos, sz = it.positionWithUnits(), it.sizeWithUnits()
    if x is not None or y is not None:
        it.attemptMove(QgsLayoutPoint(float(x if x is not None else pos.x()), float(y if y is not None else pos.y()), MM))
    if width is not None or height is not None:
        it.attemptResize(QgsLayoutSize(float(width if width is not None else sz.width()),
                                       float(height if height is not None else sz.height()), MM))
    if isinstance(it, QgsLayoutItemLabel):
        if text is not None:
            it.setText(text)
        if size is not None or color is not None:
            fmt = it.textFormat()
            if size is not None:
                fmt.setSize(float(size))
            if color is not None:
                fmt.setColor(QColor(color))
            it.setTextFormat(fmt)
    if isinstance(it, QgsLayoutItemMap):
        if extent_layer or bbox:
            it.zoomToExtent(_extent(extent_layer, bbox))
        if scale:
            it.setScale(float(scale))
    if background is not None:
        it.setBackgroundEnabled(background != "none")
        if background != "none":
            it.setBackgroundColor(QColor(background))
    if visible is not None:
        it.setVisibility(bool(visible))
    if z is not None:
        it.setZValue(float(z))
    if rotation is not None:
        it.setItemRotation(float(rotation), True)
    it.refresh()
    lay.refresh()
    return {"updated": item_id}


@tool("Search the SVG icon library shipped with QGIS (amenity, transport, tourist, health, religion, shopping, food...) for POI symbols "
      "and layout pictograms. Returns names usable in style_categorized categories, add_map_markers and add_layout_picture.",
      {"query": S("string", "keyword, e.g. 'bus', 'shrine', 'toilet', 'parking', 'hospital', 'info'"), "limit": S("integer", "default 30")})
def list_svg_icons(query="", limit=30):
    q = (query or "").lower()
    out = []
    for root in QgsApplication.svgPaths():
        for path in glob.glob(os.path.join(root, "**", "*.svg"), recursive=True):
            rel = os.path.relpath(path, root)
            if q in rel.lower():
                out.append(rel)
            if len(out) >= int(limit):
                return out
    return out


# ---------------------------------------------------------------- map annotations
@tool("Create a point layer of map markers from coordinates, e.g. 'You are here', numbered sightseeing spots, or POIs. "
      "Each marker can carry a label; symbol can be a shape, an SVG icon, or an icon on a coloured badge; labels can have a filled box.",
      {"name": S("string", "layer name, e.g. 'You are here'"),
       "points": S("array", "[{'x':lon,'y':lat,'label':'You are here','category':'...'}]", items={"type": "object"}),
       "crs": S("string", "CRS of the coordinates, default 'EPSG:4326'"),
       "shape": S("string", "circle|square|triangle|star|diamond|pentagon|hexagon|cross, default circle"),
       "svg": S("string", "SVG icon name/path (see list_svg_icons)"), "icon_background": S("string", "badge colour behind the SVG"),
       "color": S("string", "marker colour, default '#c62828'"), "size": S("number", "mm, default 5"),
       "label_size": S("number", "pt, default 9"), "label_color": S("string", "default '#ffffff' with box, else '#222222'"),
       "label_box": S("string", "fill colour of a box behind the label, e.g. '#c62828'"),
       "label_position": S("string", "right|left|above|below|over, default right")})
def add_map_markers(name, points, crs="EPSG:4326", shape="circle", svg=None, icon_background=None, color="#c62828",
                    size=5, label_size=9, label_color=None, label_box=None, label_position="right"):
    p = QgsProject.instance()
    vl = QgsVectorLayer(f"Point?crs={crs}", name, "memory")
    pr = vl.dataProvider()
    pr.addAttributes([QgsField("label", QMetaType.Type.QString), QgsField("category", QMetaType.Type.QString)])
    vl.updateFields()
    feats = []
    for pt in points or []:
        f = QgsFeature(vl.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(float(pt["x"]), float(pt["y"]))))
        f["label"] = str(pt.get("label", ""))
        f["category"] = str(pt.get("category", ""))
        feats.append(f)
    pr.addFeatures(feats)
    vl.updateExtents()
    vl.setRenderer(QgsSingleSymbolRenderer(marker_symbol(color, size, shape, svg, icon_background=icon_background)))
    if any(f["label"] for f in feats):
        s = QgsPalLayerSettings()
        s.fieldName = "label"
        fmt = _fmt(label_size, label_color or ("#ffffff" if label_box else "#222222"), True,
                   buffer_color=None if label_box else "#ffffff", buffer_size=0 if label_box else 0.8)
        if label_box:
            bg = QgsTextBackgroundSettings()
            bg.setEnabled(True)
            bg.setType(QgsTextBackgroundSettings.ShapeType.ShapeRectangle)
            bg.setSizeType(QgsTextBackgroundSettings.SizeType.SizeBuffer)
            bg.setSize(QgsPointXY(1.2, 0.8).toQPointF().toPoint() if False else bg.size())
            from qgis.PyQt.QtCore import QSizeF
            bg.setSize(QSizeF(1.2, 0.8))
            bg.setFillColor(QColor(label_box))
            bg.setStrokeColor(QColor("#ffffff"))
            bg.setStrokeWidth(0.3)
            fmt.setBackground(bg)
        s.setFormat(fmt)
        quad = {"right": Qgis.LabelQuadrantPosition.Right, "left": Qgis.LabelQuadrantPosition.Left,
                "above": Qgis.LabelQuadrantPosition.Above, "below": Qgis.LabelQuadrantPosition.Below,
                "over": Qgis.LabelQuadrantPosition.Over}
        s.placement = Qgis.LabelPlacement.OverPoint
        s.quadOffset = quad.get(label_position, Qgis.LabelQuadrantPosition.Right)
        s.dist = 1.5
        s.xOffset = {"right": size * 0.6, "left": -size * 0.6}.get(label_position, 0)
        s.yOffset = {"above": -size * 0.6, "below": size * 0.6}.get(label_position, 0)
        s.priority = 10
        s.displayAll = True
        vl.setLabeling(QgsVectorLayerSimpleLabeling(s))
        vl.setLabelsEnabled(True)
    p.addMapLayer(vl)
    return {"layer": vl.name(), "id": vl.id(), "features": len(feats)}


# ---------------------------------------------------------------- template: wayfinding / information sign
@tool("One-call template for a wayfinding / tourist information map (station or street sign style): coloured header band with an "
      "'i' badge, large title plus subtitle lines (e.g. translations), left legend panel, main detail map with scale bar and north "
      "arrow, optional 'You are here' marker, right column with a key (wide-area) map showing the detail extent and optional photo "
      "panels with captions, and a footer line. Every element gets an id so it can be refined with update_layout_item.",
      {"name": S("string", "layout name"), "title": S("string", "main title, e.g. 'Welcome to <City>'"),
       "subtitles": S("array", "extra title lines, e.g. translations", items={"type": "string"}),
       "main_extent_layer": S("string", "layer defining the detail map extent"),
       "main_bbox": S("array", "detail extent [xmin,ymin,xmax,ymax]", items={"type": "number"}),
       "key_extent_layer": S("string", "layer defining the key (wide area) map extent"),
       "key_bbox": S("array", "key map extent [xmin,ymin,xmax,ymax]", items={"type": "number"}),
       "bbox_crs": S("string", "CRS of the bboxes, default 'EPSG:4326'"),
       "main_layers": S("array", "lock detail map to these layers", items={"type": "string"}),
       "key_layers": S("array", "lock key map to these layers (e.g. basemap + boundaries)", items={"type": "string"}),
       "legend_layers": S("array", "layers in the legend panel (POIs first)", items={"type": "string"}),
       "you_are_here": S("array", "[x, y] in bbox_crs; adds a red 'You are here' marker", items={"type": "number"}),
       "you_are_here_label": S("string", "default 'You are here'"),
       "photos": S("array", "[{'path':'...jpg','caption':'1 Castle park'}] up to 4", items={"type": "object"}),
       "section_labels": S("object", "override headings: {'map':'Information Map','legend':'Legend','photos':'Sightseeing Spots','key':'Wide Area Map'}"),
       "footer": S("string", "bottom line, e.g. 'You are at 1-2 Main Street'"),
       "credits": S("string", "data sources line"), "theme": S("string", "dark|earth|light|navy, default dark"),
       "page_size": S("string", "default A2"), "orientation": S("string", "landscape|portrait, default landscape")})
def create_wayfinding_layout(name="Wayfinding_Map", title="Information Map", subtitles=None, main_extent_layer=None,
                             main_bbox=None, key_extent_layer=None, key_bbox=None, bbox_crs="EPSG:4326", main_layers=None,
                             key_layers=None, legend_layers=None, you_are_here=None, you_are_here_label="You are here",
                             photos=None, section_labels=None, footer="", credits="", theme="dark", page_size="A2",
                             orientation="landscape"):
    frame, head_txt, panel, panel_txt, accent, sect = THEMES.get(theme, THEMES["dark"])
    labels = {"map": "Information Map", "legend": "Legend", "photos": "Sightseeing Spots", "key": "Wide Area Map"}
    labels.update(section_labels or {})
    created = create_blank_layout(name, page_size, orientation, background=frame)
    W, H = created["page_mm"]
    u = W / 594.0                      # scale every measure to the page (designed on A2 landscape)
    m = 12 * u
    head_h = 70 * u if subtitles else 56 * u
    foot_h = 16 * u
    right_w = (W - 2 * m) * 0.36
    gap = 8 * u
    left_w = W - 2 * m - right_w - gap
    body_y = m + head_h + gap
    body_h = H - body_y - foot_h - m

    # Header: badge + title + subtitles
    badge = head_h * 0.72
    add_layout_shape(name, m, m + (head_h - badge) / 2, badge, badge, "badge", "ellipse", "#1e4e8c", "#ffffff", 1.2 * u)
    add_layout_text(name, m, m + (head_h - badge) / 2, badge, badge, "i", "badge_i", size=badge * 1.6, color="#ffffff",
                    bold=True, font="Georgia", align="center", valign="middle", padding=0)
    tx = m + badge + 10 * u
    title_w = (W - tx - m) * (0.55 if subtitles else 1.0)
    add_layout_text(name, tx, m, title_w, head_h, title, "title", size=44 * u, color=head_txt, bold=True, valign="middle")
    if subtitles:
        sx = tx + title_w + 6 * u
        add_layout_text(name, sx, m, W - sx - m, head_h, "<br>".join(subtitles), "subtitles", size=17 * u,
                        color=head_txt, html=True, valign="middle")

    # Left: section label, legend panel, main map
    lab_h = 9 * u
    add_layout_text(name, m, body_y, left_w, lab_h, labels["map"], "label_map", size=12 * u, color=sect, valign="bottom", padding=0)
    map_y = body_y + lab_h + 2 * u
    map_h = body_h - lab_h - 2 * u
    leg_w = left_w * 0.2
    add_layout_shape(name, m, map_y, leg_w, map_h, "legend_panel", fill=panel, stroke="none")
    main_x = m + leg_w
    main_w = left_w - leg_w
    add_layout_map(name, main_x, map_y, main_w, map_h, "main_map", extent_layer=main_extent_layer, bbox=main_bbox,
                   bbox_crs=bbox_crs if main_bbox else None, margin=0.02, layers=main_layers, frame_color=panel,
                   frame_width=0.6 * u, background="#f2efe6")

    # Right: photos (optional) then key map
    rx = m + left_w + gap
    ph = [p for p in (photos or []) if p.get("path")][:4]
    key_top = body_y
    if ph:
        add_layout_text(name, rx, body_y, right_w, lab_h, labels["photos"], "label_photos", size=12 * u, color=sect,
                        valign="bottom", padding=0)
        cols = 2 if len(ph) > 1 else 1
        rows = (len(ph) + cols - 1) // cols
        cell_w = (right_w - (cols - 1) * 5 * u) / cols
        cap_h = 9 * u
        cell_h = min(cell_w * 0.62, (body_h * 0.55 - lab_h) / rows - cap_h - 4 * u)
        for i, item in enumerate(ph):
            cx = rx + (i % cols) * (cell_w + 5 * u)
            cy = body_y + lab_h + 2 * u + (i // cols) * (cell_h + cap_h + 4 * u)
            add_layout_shape(name, cx, cy, cell_w, cell_h + cap_h, f"photo_bg_{i + 1}", fill=panel, stroke="none")
            add_layout_picture(name, cx + 1.5 * u, cy + 1.5 * u, cell_w - 3 * u, cell_h - 1.5 * u, item["path"],
                               f"photo_{i + 1}", fit="zoom")
            add_layout_text(name, cx + 1.5 * u, cy + cell_h, cell_w - 3 * u, cap_h, item.get("caption", ""),
                            f"photo_caption_{i + 1}", size=8.5 * u, color=panel_txt, bold=True, padding=0.5)
        key_top = body_y + lab_h + 2 * u + rows * (cell_h + cap_h + 4 * u) + 2 * u
    add_layout_text(name, rx, key_top, right_w, lab_h, labels["key"], "label_key", size=12 * u, color=sect,
                    valign="bottom", padding=0)
    ky = key_top + lab_h + 2 * u
    kh = body_y + body_h - ky
    add_layout_map(name, rx, ky, right_w, kh, "key_map", extent_layer=key_extent_layer, bbox=key_bbox,
                   bbox_crs=bbox_crs if key_bbox else None, margin=0.02, layers=key_layers, overview_of="main_map",
                   overview_color=accent, frame_color=panel, frame_width=0.6 * u, background="#f2efe6")

    # Marker after maps so it is part of both frames unless layer sets are locked
    if you_are_here:
        res = add_map_markers(you_are_here_label, [{"x": you_are_here[0], "y": you_are_here[1], "label": you_are_here_label}],
                              crs=bbox_crs, shape="triangle", color=accent, size=6 * u, label_size=11 * u,
                              label_box=accent, label_position="right")
        for mid in ("main_map", "key_map"):
            mp = _map(_lay(name), mid)
            if mp.keepLayerSet():
                mp.setLayers([QgsProject.instance().mapLayer(res["id"])] + mp.layers())

    # Legend inside the left panel, scale bar + north arrow on the main map
    add_layout_text(name, m + 3 * u, map_y + 3 * u, leg_w - 6 * u, 10 * u, labels["legend"], "legend_title",
                    size=13 * u, color=panel_txt, bold=True, valign="middle", padding=0)
    add_layout_shape(name, m + 3 * u, map_y + 13 * u, leg_w - 6 * u, 0.4 * u, "legend_rule", fill=panel_txt)
    add_layout_legend(name, m + 2 * u, map_y + 15 * u, leg_w - 4 * u, map_h - 18 * u, "legend", "main_map", title="",
                      layers=legend_layers, item_size=9 * u, layer_title_size=9.5 * u, hide_layer_titles=False,
                      symbol_width=7 * u, symbol_height=5 * u, text_color=panel_txt, background="none", frame_color="none")
    add_layout_north_arrow(name, main_x + 5 * u, map_y + 5 * u, 11 * u, "north_arrow", "main_map", "default", "#1e293b")
    add_layout_scalebar(name, main_x + 21 * u, map_y + 6 * u, "scalebar", "main_map", "Double Box", segments=4,
                        height=2.0 * u, font_size=9 * u, color="#1e293b", background="#ffffff", frame_color="#cbd5e1")

    # Footer
    if footer:
        add_layout_text(name, m, H - m - foot_h, W * 0.6, foot_h, footer, "footer", size=12 * u, color=sect, valign="middle", padding=0)
    if credits:
        add_layout_text(name, W * 0.6, H - m - foot_h, W * 0.4 - m, foot_h, credits, "credits", size=7.5 * u, color=sect,
                        align="right", valign="middle", padding=0)
    _lay(name).refresh()
    return {"layout": name, "page_mm": [W, H], "theme": theme,
            "items": [d["id"] for d in list_layout_items(name)["items"] if d["id"]],
            "next": "export_layout(preview=true), then refine with update_layout_item / add_layout_* as needed."}


# ---------------------------------------------------------------- tourist booklet / graphic generators & reference grid
_QR_CAPACITIES_L = (17, 32, 53, 78, 106, 134, 154)
_QR_TOTAL_CODEWORDS = (26, 44, 70, 100, 134, 172, 196)
_QR_EC_PER_BLOCK = (
    (7, 1),    # V1: 1 block, 7 ec
    (10, 1),   # V2: 1 block, 10 ec
    (15, 1),   # V3: 1 block, 15 ec
    (20, 1),   # V4: 1 block, 20 ec
    (26, 1),   # V5: 1 block, 26 ec
    (18, 2),   # V6: 2 blocks, 18 ec each
    (20, 2),   # V7: 2 blocks, 20 ec each
)
_QR_ALIGN_POS = ((), (), (6, 18), (6, 22), (6, 26), (6, 30), (6, 34), (6, 22, 38))


def _gf_mul(x, y):
    r = 0
    while y:
        if y & 1:
            r ^= x
        y >>= 1
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    return r


def _rs_encode(data, nsym):
    gen = [1]
    exp = 1
    for _ in range(nsym):
        nxt = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            nxt[j] ^= g
            nxt[j + 1] ^= _gf_mul(g, exp)
        gen = nxt
        exp = _gf_mul(exp, 2)
    rem = list(data) + [0] * nsym
    for i in range(len(data)):
        coef = rem[i]
        if coef:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data):]


def _qr_matrix(payload):
    """Pure-Python ISO/IEC 18004 Byte-mode EC-L QR encoder (Versions 1..7, up to ~150 UTF-8 bytes)."""
    raw = str(payload or "https://qgis.org").encode("utf-8")[:150]
    ver = next((v + 1 for v, cap in enumerate(_QR_CAPACITIES_L) if len(raw) <= cap), 7)
    size = 17 + 4 * ver
    total_cw = _QR_TOTAL_CODEWORDS[ver - 1]
    ec_len, num_blocks = _QR_EC_PER_BLOCK[ver - 1]
    data_cw_total = total_cw - ec_len * num_blocks

    # Bit stream: mode 0100 (Byte), 8-bit char count, payload bytes, terminator, byte pad, 0xEC/0x11 pad
    bits = [0, 1, 0, 0]
    for b in range(7, -1, -1):
        bits.append((len(raw) >> b) & 1)
    for byte in raw:
        for b in range(7, -1, -1):
            bits.append((byte >> b) & 1)
    max_bits = data_cw_total * 8
    for _ in range(min(4, max_bits - len(bits))):
        bits.append(0)
    while len(bits) % 8:
        bits.append(0)
    pad_bytes = (0xEC, 0x11)
    p_idx = 0
    while len(bits) < max_bits:
        val = pad_bytes[p_idx % 2]
        p_idx += 1
        for b in range(7, -1, -1):
            bits.append((val >> b) & 1)
    data_cw = [sum(bits[i + k] << (7 - k) for k in range(8)) for i in range(0, len(bits), 8)]

    # Split blocks & compute RS EC + interleave
    short_len = data_cw_total // num_blocks
    long_blocks = data_cw_total % num_blocks
    data_blocks, ec_blocks = [], []
    off = 0
    for blk in range(num_blocks):
        blen = short_len + (1 if blk >= num_blocks - long_blocks else 0)
        d_blk = data_cw[off:off + blen]
        off += blen
        data_blocks.append(d_blk)
        ec_blocks.append(_rs_encode(d_blk, ec_len))
    interleaved = []
    for i in range(max(len(b) for b in data_blocks)):
        for b in data_blocks:
            if i < len(b):
                interleaved.append(b[i])
    for i in range(ec_len):
        for b in ec_blocks:
            interleaved.append(b[i])
    code_bits = [(cw >> b) & 1 for cw in interleaved for b in range(7, -1, -1)]

    # Matrix setup (-1 = unset, 0 = light, 1 = dark)
    grid = [[-1] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def _set_func(r, c, v):
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = 1 if v else 0
            func[r][c] = True

    def _finder(r0, c0):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    _set_func(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    _set_func(r, c, 1)
                else:
                    _set_func(r, c, 0)

    _finder(0, 0)
    _finder(0, size - 7)
    _finder(size - 7, 0)

    ap = _QR_ALIGN_POS[ver]
    for ar in ap:
        for ac in ap:
            if func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    _set_func(ar + dr, ac + dc, 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0)

    for i in range(8, size - 8):
        if not func[6][i]:
            _set_func(6, i, 1 if i % 2 == 0 else 0)
        if not func[i][6]:
            _set_func(i, 6, 1 if i % 2 == 0 else 0)
    _set_func(size - 8, 8, 1)

    # Reserve format info cells
    fmt_coords_1 = [(8, i) for i in range(9) if i != 6] + [(i, 8) for i in range(7, -1, -1) if i != 6]
    fmt_coords_2 = [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + i) for i in range(8)]
    for r, c in fmt_coords_1 + fmt_coords_2:
        func[r][c] = True
        if grid[r][c] < 0:
            grid[r][c] = 0

    # Place data bits in zigzag
    bit_i = 0
    col = size - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[r][c]:
                    b = code_bits[bit_i] if bit_i < len(code_bits) else 0
                    bit_i += 1
                    grid[r][c] = b
        col -= 2
        up = not up

    # Mask 0: (r + c) % 2 == 0, Format info for EC-L (01) + Mask 0 (000) -> 111011111000100
    fmt_bits = "111011111000100"
    for r in range(size):
        for c in range(size):
            if not func[r][c] and (r + c) % 2 == 0:
                grid[r][c] ^= 1
    for idx, (r, c) in enumerate(fmt_coords_1):
        grid[r][c] = int(fmt_bits[idx])
    for idx, (r, c) in enumerate(fmt_coords_2):
        grid[r][c] = int(fmt_bits[idx])
    return grid


def _build_layout_graphic_svg(kind, text="", subtitle="", color="#d97373", accent_color="#ffffff", items=None, columns=2):
    """Build crisp vector SVG content for QR codes, ribbon banners, tourist icons/pins, tabs, and directory cards."""
    k = str(kind or "tourist_icon").strip().lower()
    fg = color or "#1e293b"
    bg = accent_color or "#ffffff"

    if k == "qr_code":
        mat = _qr_matrix(text or "https://qgis.org")
        n = len(mat)
        pad = 2
        vb = n + pad * 2
        rects = [
            f'<rect x="{c + pad}" y="{r + pad}" width="1.02" height="1.02" fill="{fg}"/>'
            for r in range(n) for c in range(n) if mat[r][c]
        ]
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}">'
            f'<rect width="{vb}" height="{vb}" fill="{bg}" rx="1"/>'
            + "".join(rects)
            + "</svg>"
        )

    if k == "ribbon_banner":
        t_esc = _html.escape(str(text or "GUIDE MAP"))
        sub_esc = _html.escape(str(subtitle or ""))
        sub_svg = f'<text x="150" y="69" text-anchor="middle" font-family="sans-serif" font-size="11" font-weight="bold" fill="{bg}">{sub_esc}</text>' if sub_esc else ""
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 84">'
            f'<path d="M12,30 Q150,8 288,30 L276,46 L292,62 Q150,40 8,62 L24,46 Z" fill="{fg}" opacity="0.88"/>'
            f'<path d="M36,24 Q150,4 264,24 L264,54 Q150,34 36,54 Z" fill="{fg}" stroke="{bg}" stroke-width="1.5"/>'
            f'<text x="150" y="38" text-anchor="middle" font-family="Georgia, serif" font-size="21" font-weight="bold" fill="{bg}">{t_esc}</text>'
            + sub_svg
            + "</svg>"
        )

    if k == "stepped_tab":
        t_esc = _html.escape(str(text or "SECTION"))
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 240">'
            f'<rect width="40" height="240" fill="{fg}"/>'
            f'<path d="M0,0 L40,20 L40,36 L0,16 Z M0,48 L40,68 L40,84 L0,64 Z M0,96 L40,116 L40,132 L0,112 Z '
            f'M0,144 L40,164 L40,180 L0,160 Z M0,192 L40,212 L40,228 L0,208 Z" fill="{bg}" opacity="0.14"/>'
            f'<text x="20" y="120" text-anchor="middle" dominant-baseline="central" transform="rotate(90 20 120)" '
            f'font-family="sans-serif" font-size="15" font-weight="bold" letter-spacing="1.5" fill="{bg}">{t_esc}</text>'
            f'</svg>'
        )

    if k == "directory_card":
        rows_data = list(items or ())
        cols = max(1, min(4, int(columns or 2)))
        w = cols * 185 + 16
        per_col = max(1, math.ceil(max(1, len(rows_data)) / cols))
        row_h = 34
        h = 34 + per_col * row_h + 10
        t_esc = _html.escape(str(text or "DIRECTORY"))
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
            f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="6" fill="#fcfaf5" stroke="{fg}" stroke-width="1.8"/>',
            f'<rect x="1" y="1" width="{w - 2}" height="26" rx="6" fill="{fg}"/>',
            f'<text x="12" y="18" font-family="sans-serif" font-size="13" font-weight="bold" fill="{bg}">{t_esc}</text>',
        ]
        for idx, entry in enumerate(rows_data):
            if isinstance(entry, str):
                entry = {"num": idx + 1, "name": entry}
            ci = idx // per_col
            ri = idx % per_col
            cx = 10 + ci * 185
            cy = 34 + ri * row_h
            num_s = _html.escape(str(entry.get("num", idx + 1)))
            nm_s = _html.escape(str(entry.get("name", ""))[:24])
            gr_s = _html.escape(str(entry.get("grid", "")))
            mt_s = _html.escape(str(entry.get("meta") or entry.get("phone") or "")[:32])
            parts.append(f'<rect x="{cx}" y="{cy}" width="177" height="{row_h - 4}" rx="3" fill="#ffffff" stroke="#e2e8f0" stroke-width="0.8"/>')
            parts.append(f'<circle cx="{cx + 12}" cy="{cy + 11}" r="7.5" fill="{fg}"/>')
            parts.append(f'<text x="{cx + 12}" y="{cy + 14.5}" text-anchor="middle" font-family="sans-serif" font-size="8.5" font-weight="bold" fill="{bg}">{num_s}</text>')
            parts.append(f'<text x="{cx + 24}" y="{cy + 13}" font-family="sans-serif" font-size="8.8" font-weight="bold" fill="#1e293b">{nm_s}</text>')
            if gr_s:
                parts.append(f'<rect x="{cx + 146}" y="{cy + 4}" width="26" height="11" rx="2.5" fill="#f1f5f9" stroke="{fg}" stroke-width="0.6"/>')
                parts.append(f'<text x="{cx + 159}" y="{cy + 12}" text-anchor="middle" font-family="sans-serif" font-size="7" font-weight="bold" fill="{fg}">{gr_s}</text>')
            if mt_s:
                parts.append(f'<text x="{cx + 24}" y="{cy + 24.5}" font-family="sans-serif" font-size="7.2" fill="#64748b">{mt_s}</text>')
        parts.append("</svg>")
        return "".join(parts)

    # Default: tourist_icon / numbered pin
    icon_name = str(subtitle or "map_pin").strip().lower()
    lbl = _html.escape(str(text or ""))
    glyphs = {
        "onsen": '<path d="M14,22 Q12,16 16,12 Q18,9 15,6 M22,22 Q20,15 24,11 Q26,8 23,5 M30,22 Q28,16 32,12 Q34,9 31,6" fill="none" stroke="WHITE" stroke-width="2.4" stroke-linecap="round"/><ellipse cx="22" cy="30" rx="12" ry="5" fill="none" stroke="WHITE" stroke-width="2.6"/>',
        "hiking": '<path d="M8,34 L19,13 L26,25 L31,18 L38,34 Z" fill="WHITE" opacity="0.92"/><circle cx="33" cy="11" r="3" fill="WHITE"/>',
        "camera": '<rect x="9" y="15" width="26" height="18" rx="3" fill="none" stroke="WHITE" stroke-width="2.6"/><path d="M16,15 L19,11 L25,11 L28,15" fill="WHITE"/><circle cx="22" cy="24" r="5" fill="none" stroke="WHITE" stroke-width="2.4"/>',
        "dining": '<path d="M15,9 L15,35 M12,9 L12,18 Q15,21 18,18 L18,9 M28,9 C32,9 32,21 28,21 L28,35" fill="none" stroke="WHITE" stroke-width="2.4" stroke-linecap="round"/>',
        "hotel": '<path d="M8,33 L8,14 M8,27 L36,27 L36,33 M11,22 L21,22 L21,27 L11,27 Z M22,20 L35,20 Q36,20 36,27" fill="none" stroke="WHITE" stroke-width="2.4" stroke-linecap="round"/>',
        "train": '<rect x="13" y="9" width="18" height="22" rx="4" fill="none" stroke="WHITE" stroke-width="2.4"/><rect x="16" y="13" width="12" height="7" rx="1" fill="WHITE"/><circle cx="17" cy="26" r="1.6" fill="WHITE"/><circle cx="27" cy="26" r="1.6" fill="WHITE"/><path d="M16,31 L12,37 M28,31 L32,37" stroke="WHITE" stroke-width="2.4" stroke-linecap="round"/>',
        "flower": '<circle cx="22" cy="13" r="5" fill="WHITE"/><circle cx="30" cy="20" r="5" fill="WHITE"/><circle cx="26" cy="29" r="5" fill="WHITE"/><circle cx="18" cy="29" r="5" fill="WHITE"/><circle cx="14" cy="20" r="5" fill="WHITE"/><circle cx="22" cy="22" r="4" fill="{fg}"/>',
        "shrine": '<path d="M10,13 Q22,10 34,13 M12,18 L32,18 M16,13 L16,35 M28,13 L28,35 M22,13 L22,18" fill="none" stroke="WHITE" stroke-width="2.6" stroke-linecap="round"/>',
        "map_pin": '<path d="M22,4 C13,4 7,10.5 7,18.5 C7,28.5 22,41 22,41 C22,41 37,28.5 37,18.5 C37,10.5 31,4 22,4 Z" fill="{fg}" stroke="WHITE" stroke-width="2"/>',
    }
    if icon_name == "map_pin" or lbl.isdigit():
        pin_txt = lbl or "1"
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 46">'
            f'<path d="M22,3 C13,3 7,9.5 7,17.5 C7,27.5 22,43 22,43 C22,43 37,27.5 37,17.5 C37,9.5 31,3 22,3 Z" fill="{fg}" stroke="{bg}" stroke-width="2.2"/>'
            f'<circle cx="22" cy="17.5" r="9.5" fill="{bg}"/>'
            f'<text x="22" y="21" text-anchor="middle" font-family="sans-serif" font-size="11.5" font-weight="bold" fill="{fg}">{pin_txt}</text>'
            f'</svg>'
        )
    inner = glyphs.get(icon_name, glyphs["camera"]).replace("WHITE", bg).replace("{fg}", fg)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 44">'
        f'<circle cx="22" cy="22" r="20" fill="{fg}" stroke="{bg}" stroke-width="2"/>'
        f'{inner}'
        f'</svg>'
    )


@tool("Generate vector SVG graphics (QR code, curved ribbon banner, numbered map pins, tourist icons, stepped side-tabs, or multi-column directory cards) "
      "into the project scratch/ folder and optionally place onto a print layout.",
      {"kind": S("string", "'qr_code' | 'ribbon_banner' | 'tourist_icon' | 'stepped_tab' | 'directory_card'"),
       "text": S("string", "URL for qr_code, title for banner/tab/card, or pin number"),
       "subtitle": S("string", "subtitle for banner, or icon type: onsen|hiking|camera|dining|hotel|train|flower|shrine|map_pin"),
       "color": S("string", "primary hex colour, default '#d97373'"),
       "accent_color": S("string", "secondary/text colour, default '#ffffff'"),
       "items": S("array", "directory_card entries: [{num, name, grid, meta, phone}]"),
       "columns": S("integer", "directory_card columns (1..4, default 2)"),
       "layout": S("string", "optional layout name to immediately place the generated graphic"),
       "x": S("number", "mm (if layout is given)"), "y": S("number", "mm"),
       "width": S("number", "mm"), "height": S("number", "mm"),
       "item_id": S("string", "optional layout item id"),
       "rotation": S("number", "clockwise rotation degrees (0, 90, 180, 270)")})
def generate_layout_graphic(kind="tourist_icon", text="", subtitle="", color="#d97373", accent_color="#ffffff",
                            items=None, columns=2, layout=None, x=0, y=0, width=20, height=20, item_id=None, rotation=0):
    svg = _build_layout_graphic_svg(kind, text=text, subtitle=subtitle, color=color, accent_color=accent_color, items=items, columns=columns)
    svg_path = _project_scratch_file(f"gfx_{kind}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(svg)
    res = {"path": svg_path, "kind": kind}
    if layout:
        placed = add_layout_picture(layout=layout, x=x, y=y, width=width, height=height, path=svg_path, item_id=item_id, fit="zoom", rotation=rotation)
        res["item_id"] = placed["item_id"]
    return res


@tool("Add an alpha-numeric tourist reference grid (columns A, B, C... and rows 1, 2, 3...) over a layout map frame and optionally stamp 'map_grid' (e.g. 'G-3') onto POI layers.",
      {"layout": S("string", "layout name"),
       "map_id": S("string", "map item id (default first map)"),
       "cols": S("integer", "number of lettered columns (default 8 -> A..H)"),
       "rows": S("integer", "number of numbered rows (default 6 -> 1..6)"),
       "poi_layers": S("array", "optional POI layer names/ids to populate 'map_grid' field", items={"type": "string"}),
       "grid_color": S("string", "hairline grid colour, default '#64748b'"),
       "header_fill": S("string", "strip background, default '#f1f5f9'"),
       "header_color": S("string", "strip text colour, default '#1e293b'"),
       "strip_size": S("number", "mm width/height of index border strips, default 4.2")})
def add_map_reference_grid(layout=None, map_id=None, cols=8, rows=6, poi_layers=None,
                           grid_color="#64748b", header_fill="#f1f5f9", header_color="#1e293b", strip_size=4.2):
    lay = _lay(layout)
    mp = _map(lay, map_id)
    ext = mp.extent()
    ew, eh = float(ext.width()), float(ext.height())
    if ew <= 0 or eh <= 0:
        raise ValueError("Map item has empty extent; set map extent before adding reference grid.")

    ncols = max(2, min(26, int(cols or 8)))
    nrows = max(2, min(20, int(rows or 6)))
    pos, sz = mp.positionWithUnits(), mp.sizeWithUnits()
    mx, my, mw, mh = float(pos.x()), float(pos.y()), float(sz.width()), float(sz.height())
    s = float(strip_size or 4.2)

    # Configure QGIS map grid lines synced to exact extent intervals
    grid = QgsLayoutItemMapGrid(f"RefGrid_{mp.id() or 'main'}", mp)
    grid.setEnabled(True)
    grid.setStyle(QgsLayoutItemMapGrid.GridStyle.Solid)
    grid.setIntervalX(ew / ncols)
    grid.setIntervalY(eh / nrows)
    grid.setOffsetX(ext.xMinimum())
    grid.setOffsetY(ext.yMinimum())
    grid.setLineSymbol(QgsLineSymbol.createSimple({"color": grid_color, "width": "0.18", "line_style": "solid"}))
    grid.setAnnotationEnabled(False)
    mp.grids().addGrid(grid)
    mp.refresh()

    col_labels = [chr(65 + i) for i in range(ncols)]
    cw = mw / ncols
    rh = mh / nrows
    top_y = max(0.0, my - s)
    left_x = max(0.0, mx - s)
    base_tag = mp.id() or "main"

    for ci, ch in enumerate(col_labels):
        add_layout_text(lay.name(), mx + ci * cw, top_y, cw, s, ch, item_id=f"{base_tag}_grid_col_{ch}",
                        size=7.5, color=header_color, bold=True, align="center", valign="middle",
                        background=header_fill, frame_color="#cbd5e1", padding=0.2)
    for ri in range(nrows):
        rnum = str(ri + 1)
        add_layout_text(lay.name(), left_x, my + ri * rh, s, rh, rnum, item_id=f"{base_tag}_grid_row_{rnum}",
                        size=7.5, color=header_color, bold=True, align="center", valign="middle",
                        background=header_fill, frame_color="#cbd5e1", padding=0.2)

    stamped = {}
    if poi_layers:
        p = QgsProject.instance()
        map_crs = mp.crs() or p.crs()
        for lref in poi_layers:
            lyr = _layer(lref)
            if not lyr or not lyr.isValid():
                continue
            tr = QgsCoordinateTransform(lyr.crs(), map_crs, p) if lyr.crs() != map_crs else None
            idx = lyr.fields().indexFromName("map_grid")
            if idx < 0:
                lyr.startEditing()
                lyr.dataProvider().addAttributes([QgsField("map_grid", QMetaType.Type.QString)])
                lyr.updateFields()
                idx = lyr.fields().indexFromName("map_grid")
            if not lyr.isEditable():
                lyr.startEditing()
            count = 0
            for ft in lyr.getFeatures():
                geom = ft.geometry()
                if geom.isNull() or geom.isEmpty():
                    continue
                pt = geom.centroid().asPoint()
                if tr:
                    try:
                        pt = tr.transform(pt)
                    except Exception as exc:
                        LOGGER.debug(f"Skipping grid stamp transform on feature {ft.id()}: {exc}")
                        pt = None
                if pt is None or not ext.contains(pt):
                    continue
                ci = min(ncols - 1, max(0, int((pt.x() - ext.xMinimum()) / (ew / ncols))))
                ri = min(nrows - 1, max(0, int((ext.yMaximum() - pt.y()) / (eh / nrows))))
                code = f"{col_labels[ci]}-{ri + 1}"
                lyr.changeAttributeValue(ft.id(), idx, code)
                count += 1
            lyr.commitChanges()
            stamped[lyr.name()] = count

    lay.refresh()
    return {"layout": lay.name(), "cols": col_labels, "rows": list(range(1, nrows + 1)), "stamped_layers": stamped}


# ---------------------------------------------------------------- editorial data-viz primitives
@tool(
    "Add a publication-grade editorial swatch table legend (rectangular colour swatches, class range, "
    "class name, and optional right-aligned area percentage column). Rendered as crisp vector SVG.",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "title": S("string", "tracked uppercase header, e.g. 'KELAS KEMIRINGAN LERENG'"),
        "items": S(
            "array",
            "list of rows: [{color, range, label, value}] (range and value optional)",
            items={"type": "object"},
        ),
        "item_id": S("string", ""),
        "title_color": S("string", "header colour, default '#7c756b'"),
        "text_color": S("string", "primary label colour, default '#2a2622'"),
        "muted_color": S("string", "secondary/value colour, default '#5c564e'"),
        "swatch_border": S("string", "swatch hairline border colour, default '#b8b1a6'"),
        "font": S("string", "font family, default 'DejaVu Sans'"),
    },
)
def add_layout_swatch_table(
    layout=None, x=0, y=0, width=58, height=34, title="", items=None, item_id=None,
    title_color="#7c756b", text_color="#2a2622", muted_color="#5c564e",
    swatch_border="#b8b1a6", font="DejaVu Sans", **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    rows = items or []
    W = max(20.0, float(width)) * 10.0
    H = max(10.0, float(height)) * 10.0
    font_esc = _html.escape(f"{font}, Arial, sans-serif")

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
    cur_y = 0.0
    if title:
        parts.append(
            f'<text x="0" y="20" font-family="{font_esc}" font-size="18" font-weight="600" '
            f'letter-spacing="2.2" fill="{_html.escape(title_color)}">{_html.escape(str(title).upper())}</text>'
        )
        cur_y = 36.0

    n = max(1, len(rows))
    avail_h = max(20.0, H - cur_y)
    row_h = min(54.0, avail_h / n)
    sw_w = min(68.0, W * 0.14)
    sw_h = min(row_h * 0.66, 32.0)
    fs = min(21.0, max(14.0, row_h * 0.44))

    has_range = any(r.get("range") for r in rows)
    has_val = any(r.get("value") is not None and str(r.get("value")).strip() != "" for r in rows)
    x_range = sw_w + 18.0
    x_label = (x_range + W * 0.24) if has_range else x_range

    for idx, row in enumerate(rows):
        ry = cur_y + idx * row_h
        col = QColor(row.get("color", "#cccccc")).name()
        rng = _html.escape(str(row.get("range", "")))
        lbl = _html.escape(str(row.get("label", "")))
        val = _html.escape(str(row.get("value", ""))) if row.get("value") is not None else ""

        sy = ry + (row_h - sw_h) * 0.5
        ty = ry + row_h * 0.5 + fs * 0.34
        parts.append(
            f'<rect x="1" y="{sy:.1f}" width="{sw_w:.1f}" height="{sw_h:.1f}" rx="2" '
            f'fill="{col}" stroke="{_html.escape(swatch_border)}" stroke-width="1.4"/>'
        )
        if has_range and rng:
            parts.append(
                f'<text x="{x_range:.1f}" y="{ty:.1f}" font-family="{font_esc}" font-size="{fs:.1f}" '
                f'font-weight="600" fill="{_html.escape(text_color)}">{rng}</text>'
            )
        if lbl:
            parts.append(
                f'<text x="{x_label:.1f}" y="{ty:.1f}" font-family="{font_esc}" font-size="{fs:.1f}" '
                f'fill="{_html.escape(muted_color)}">{lbl}</text>'
            )
        if has_val and val:
            parts.append(
                f'<text x="{W - 2:.1f}" y="{ty:.1f}" text-anchor="end" font-family="{font_esc}" '
                f'font-size="{fs:.1f}" fill="{_html.escape(muted_color)}">{val}</text>'
            )

    parts.append("</svg>")
    svg_path = _project_scratch_file(f"swatch_table_{item_id or 'legend'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, x, y, width, height, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "path": svg_path, "rows": len(rows)}


@tool(
    "Add a 100% horizontal proportional stacked bar chart with tracked header and takeaway caption "
    "(e.g., 'PROPORSI LUAS DALAM PETA' with '49,4 % area lebih curam dari 25 %'). Rendered as crisp vector SVG.",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "title": S("string", "tracked uppercase header, e.g. 'PROPORSI LUAS DALAM PETA'"),
        "segments": S(
            "array",
            "list of segments: [{color, value, label}] (widths scaled proportionally to sum of values)",
            items={"type": "object"},
        ),
        "caption": S("string", "summary takeaway line below the bar"),
        "item_id": S("string", ""),
        "title_color": S("string", "default '#7c756b'"),
        "text_color": S("string", "default '#4a453e'"),
        "border_color": S("string", "default '#c4bdb2'"),
        "font": S("string", "default 'DejaVu Sans'"),
    },
)
def add_layout_stacked_bar(
    layout=None, x=0, y=0, width=52, height=15, title="", segments=None, caption="", item_id=None,
    title_color="#7c756b", text_color="#4a453e", border_color="#c4bdb2", font="DejaVu Sans", **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    segs = segments or []
    W = max(20.0, float(width)) * 10.0
    H = max(8.0, float(height)) * 10.0
    font_esc = _html.escape(f"{font}, Arial, sans-serif")

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
    bar_y = 4.0
    if title:
        parts.append(
            f'<text x="0" y="20" font-family="{font_esc}" font-size="18" font-weight="600" '
            f'letter-spacing="2.2" fill="{_html.escape(title_color)}">{_html.escape(str(title).upper())}</text>'
        )
        bar_y = 38.0

    bar_h = min(56.0, max(24.0, (H - bar_y) * (0.48 if caption else 0.78)))
    total = sum(max(0.0, float(s.get("value", 0.0))) for s in segs) or 1.0
    cx = 1.0
    usable_w = max(10.0, W - 2.0)
    for seg in segs:
        v = max(0.0, float(seg.get("value", 0.0)))
        sw = usable_w * (v / total)
        if sw <= 0.1:
            continue
        col = QColor(seg.get("color", "#cccccc")).name()
        parts.append(f'<rect x="{cx:.2f}" y="{bar_y:.1f}" width="{sw:.2f}" height="{bar_h:.1f}" fill="{col}"/>')
        cx += sw

    parts.append(
        f'<rect x="1" y="{bar_y:.1f}" width="{usable_w:.1f}" height="{bar_h:.1f}" '
        f'fill="none" stroke="{_html.escape(border_color)}" stroke-width="1.4"/>'
    )

    if caption:
        cap_y = bar_y + bar_h + 26.0
        parts.append(
            f'<text x="0" y="{cap_y:.1f}" font-family="{font_esc}" font-size="18" '
            f'fill="{_html.escape(text_color)}">{_html.escape(str(caption))}</text>'
        )

    parts.append("</svg>")
    svg_path = _project_scratch_file(f"stacked_bar_{item_id or 'bar'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, x, y, width, height, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "path": svg_path, "segments": len(segs)}


@tool(
    "Add a bespoke cartographic symbol key (thin contour line, bold index contour, dashed line, "
    "summit triangle, point circle, square, toothed fault line, or UTM grid icon). Rendered as crisp vector SVG.",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "title": S("string", "tracked uppercase header, e.g. 'SIMBOL'"),
        "items": S(
            "array",
            "list of entries: [{kind ('line'|'thick_line'|'dashed_line'|'triangle'|'circle'|'square'|'grid'|'fault_tick'), color, label}]",
            items={"type": "object"},
        ),
        "item_id": S("string", ""),
        "title_color": S("string", "default '#7c756b'"),
        "text_color": S("string", "default '#3a352f'"),
        "font": S("string", "default 'DejaVu Sans'"),
    },
)
def add_layout_symbol_key(
    layout=None, x=0, y=0, width=52, height=20, title="SIMBOL", items=None, item_id=None,
    title_color="#7c756b", text_color="#3a352f", font="DejaVu Sans", **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    entries = items or []
    W = max(20.0, float(width)) * 10.0
    H = max(10.0, float(height)) * 10.0
    font_esc = _html.escape(f"{font}, Arial, sans-serif")

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
    cur_y = 0.0
    if title:
        parts.append(
            f'<text x="0" y="20" font-family="{font_esc}" font-size="18" font-weight="600" '
            f'letter-spacing="2.2" fill="{_html.escape(title_color)}">{_html.escape(str(title).upper())}</text>'
        )
        cur_y = 34.0

    n = max(1, len(entries))
    row_h = min(44.0, max(24.0, (H - cur_y) / n))
    fs = min(19.0, max(14.0, row_h * 0.48))
    ic_w = min(68.0, W * 0.16)
    x_txt = ic_w + 18.0

    for idx, entry in enumerate(entries):
        ry = cur_y + idx * row_h
        cy = ry + row_h * 0.5
        kind = str(entry.get("kind", "line")).strip().lower()
        col = QColor(entry.get("color", "#4a4036")).name()
        lbl = _html.escape(str(entry.get("label", "")))

        if kind == "line":
            parts.append(f'<line x1="2" y1="{cy:.1f}" x2="{ic_w:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="2.0"/>')
        elif kind == "thick_line":
            parts.append(f'<line x1="2" y1="{cy:.1f}" x2="{ic_w:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="4.2"/>')
        elif kind == "dashed_line":
            parts.append(f'<line x1="2" y1="{cy:.1f}" x2="{ic_w:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="2.5" stroke-dasharray="10,6"/>')
        elif kind == "fault_tick":
            parts.append(f'<line x1="2" y1="{cy:.1f}" x2="{ic_w:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="2.5"/>')
            for tx in (ic_w * 0.25, ic_w * 0.55, ic_w * 0.82):
                parts.append(f'<polygon points="{tx - 5:.1f},{cy:.1f} {tx + 5:.1f},{cy:.1f} {tx:.1f},{cy - 9:.1f}" fill="{col}"/>')
        elif kind == "triangle":
            mx = ic_w * 0.5
            r = min(12.0, row_h * 0.34)
            parts.append(f'<polygon points="{mx:.1f},{cy - r:.1f} {mx - r:.1f},{cy + r * 0.85:.1f} {mx + r:.1f},{cy + r * 0.85:.1f}" fill="{col}"/>')
        elif kind == "circle":
            mx = ic_w * 0.5
            r = min(10.0, row_h * 0.28)
            parts.append(f'<circle cx="{mx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{col}" stroke="#ffffff" stroke-width="1.5"/>')
        elif kind == "square":
            mx = ic_w * 0.5
            r = min(10.0, row_h * 0.28)
            parts.append(f'<rect x="{mx - r:.1f}" y="{cy - r:.1f}" width="{2 * r:.1f}" height="{2 * r:.1f}" fill="{col}"/>')
        elif kind == "grid":
            gy = cy - 10.0
            gh = 20.0
            parts.append(f'<rect x="2" y="{gy:.1f}" width="{ic_w - 2:.1f}" height="{gh:.1f}" fill="#e6e2d8" stroke="{col}" stroke-width="1.6"/>')
            parts.append(f'<line x1="2" y1="{cy:.1f}" x2="{ic_w:.1f}" y2="{cy:.1f}" stroke="#ffffff" stroke-width="1.8"/>')
            for gx in (ic_w * 0.35, ic_w * 0.68):
                parts.append(f'<line x1="{gx:.1f}" y1="{gy:.1f}" x2="{gx:.1f}" y2="{gy + gh:.1f}" stroke="#ffffff" stroke-width="1.8"/>')

        parts.append(
            f'<text x="{x_txt:.1f}" y="{cy + fs * 0.34:.1f}" font-family="{font_esc}" font-size="{fs:.1f}" '
            f'fill="{_html.escape(text_color)}">{lbl}</text>'
        )

    parts.append("</svg>")
    svg_path = _project_scratch_file(f"symbol_key_{item_id or 'sym'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, x, y, width, height, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "path": svg_path, "items": len(entries)}


# ---------------------------------------------------------------- 3D layout primitives
@tool(
    "Add a native QGIS 3D Map Frame (QgsLayoutItem3DMap) to a print layout with DEM or flat terrain, "
    "3D extruded vector layers, directional sunlight, Eye-Dome Lighting, and custom camera pitch/heading/distance.",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "item_id": S("string", "unique id, e.g. 'map_3d'"),
        "dem_layer": S("string", "optional DEM raster layer for 3D terrain elevation; omit for flat terrain"),
        "extent_layer": S("string", "layer defining the 3D scene extent"),
        "layers": S("array", "optional layer names to display in the 3D scene; default = all visible layers", items={"type": "string"}),
        "vertical_scale": S("number", "terrain vertical exaggeration, default 1.8"),
        "pitch": S("number", "camera pitch/tilt angle degrees (0=top-down, 45=oblique, 65=low dramatic), default 48"),
        "heading": S("number", "camera heading/azimuth degrees (0=looking North), default 20"),
        "distance": S("number", "camera distance from center in map units (auto-calculated from extent if omitted)"),
        "background": S("string", "3D viewport sky/background colour, default '#d9eaf4'"),
        "eye_dome_lighting": S("boolean", "enable Eye-Dome Lighting for crisp 3D depth edges, default true"),
        "frame_color": S("string", "optional frame stroke colour"),
        "frame_width": S("number", "mm, default 0.3; 0 = no frame"),
    },
)
def add_layout_3d_map(
    layout=None, x=0, y=0, width=180, height=180, item_id=None, dem_layer=None, extent_layer=None,
    layers=None, vertical_scale=1.8, pitch=48.0, heading=20.0, distance=None,
    background="#d9eaf4", eye_dome_lighting=True, frame_color=None, frame_width=0.0, **kwargs,
):
    import qgis._3d as q3d
    from qgis.core import QgsVector3D

    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    p = QgsProject.instance()
    ext = _extent(extent_layer or dem_layer, kwargs.get("bbox"), kwargs.get("bbox_crs"), margin=0.05)

    settings = q3d.Qgs3DMapSettings()
    settings.setCrs(p.crs())
    settings.setExtent(ext)
    settings.setOrigin(QgsVector3D(ext.center().x(), ext.center().y(), 0.0))
    settings.setBackgroundColor(QColor(background or "#d9eaf4"))
    settings.setEyeDomeLightingEnabled(bool(eye_dome_lighting))
    settings.setTransformContext(p.transformContext())
    settings.setPathResolver(p.pathResolver())
    settings.setMapThemeCollection(p.mapThemeCollection())

    if layers:
        settings.setLayers([_layer(l) for l in layers])
    else:
        settings.setLayers(list(p.mapLayers().values()))

    if dem_layer:
        dlyr = _layer(dem_layer)
        ts = q3d.QgsDemTerrainSettings()
        ts.setLayer(dlyr)
        ts.setVerticalScale(float(vertical_scale or 1.8))
        ts.setResolution(64)
        settings.setTerrainSettings(ts)
        settings.setTerrainRenderingEnabled(True)
    else:
        ts = q3d.QgsFlatTerrainSettings()
        settings.setTerrainSettings(ts)
        settings.setTerrainRenderingEnabled(True)

    # Northwest directional sun light
    sun = q3d.QgsDirectionalLightSettings()
    sun.setDirection(QgsVector3D(-0.55, -0.55, -0.62))
    sun.setColor(QColor("#fff8ee"))
    sun.setIntensity(1.15)
    settings.setLightSources([sun])

    mp3d = q3d.QgsLayoutItem3DMap(lay)
    mp3d.setMapSettings(settings)

    pose = q3d.QgsCameraPose()
    pose.setCenterPoint(QgsVector3D(0.0, 0.0, 0.0))
    auto_dist = max(ext.width(), ext.height()) * 1.15
    pose.setDistanceFromCenterPoint(float(distance if distance is not None else auto_dist))
    pose.setPitchAngle(float(pitch))
    pose.setHeadingAngle(float(heading))
    mp3d.setCameraPose(pose)

    if frame_color and float(frame_width or 0) > 0:
        mp3d.setFrameEnabled(True)
        mp3d.setFrameStrokeColor(QColor(frame_color))
        mp3d.setFrameStrokeWidth(QgsLayoutMeasurement(float(frame_width), MM))

    _place(lay, mp3d, x, y, width, height, item_id)
    lay.refresh()
    return {
        "item_id": mp3d.id() or mp3d.uuid(),
        "pitch": float(pitch),
        "heading": float(heading),
        "distance": round(float(distance if distance is not None else auto_dist), 1),
        "terrain": "dem" if dem_layer else "flat",
    }


@tool(
    "Add an editorial 3D camera 'direction of map view' indicator (Oguzhan Kose style): "
    "a crisp tilted north arrow plus a translucent view-cone wedge showing camera heading & field of view. "
    "When map_id and camera_xy are supplied, locks the cone origin mathematically onto that locator map.",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm, default 36"), "height": S("number", "mm, default 22"),
        "heading": S("number", "camera heading degrees clockwise from North (0=N, 30=NNE, 315=NW), default 20"),
        "fov": S("number", "view cone angular width degrees, default 55"),
        "label": S("string", "caption text, default 'direction of map view'"),
        "north_label": S("string", "north letter, e.g. 'N' or 'U', default 'N'"),
        "cone_color": S("string", "view cone accent colour, default '#c0568f'"),
        "ink_color": S("string", "arrow and text colour, default '#1f2937'"),
        "map_id": S("string", "optional locator map item_id to anchor the view cone onto"),
        "camera_xy": S("array", "optional [x, y] observer origin coordinates on map_id", items={"type": "number"}),
        "camera_crs": S("string", "CRS of camera_xy, default 'EPSG:4326'"),
        "cone_radius_mm": S("number", "optional view cone wedge radius in mm when anchored to map_id"),
        "item_id": S("string", ""),
    },
)
def add_layout_view_cone(
    layout=None, x=0, y=0, width=36, height=22, heading=20.0, fov=55.0,
    label="direction of map view", north_label="N", cone_color="#c0568f", ink_color="#1f2937",
    map_id=None, camera_xy=None, camera_crs="EPSG:4326", cone_radius_mm=None,
    item_id=None, **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    col_cone = QColor(cone_color).name()
    col_ink = QColor(ink_color).name()
    n_rot = -float(heading)

    if map_id and camera_xy and len(camera_xy) >= 2:
        mp = _map(lay, map_id)
        pos, sz = mp.positionWithUnits(), mp.sizeWithUnits()
        mx, my, mw, mh = float(pos.x()), float(pos.y()), float(sz.width()), float(sz.height())
        ext = mp.extent()
        src_crs = QgsCoordinateReferenceSystem(camera_crs or "EPSG:4326")
        pt = QgsPointXY(float(camera_xy[0]), float(camera_xy[1]))
        if src_crs.isValid() and mp.crs().isValid() and src_crs != mp.crs():
            tr = QgsCoordinateTransform(src_crs, mp.crs(), QgsProject.instance())
            pt = tr.transform(pt)
        ox = mx + ((pt.x() - ext.xMinimum()) / max(ext.width(), 1e-12)) * mw
        oy = my + ((ext.yMaximum() - pt.y()) / max(ext.height(), 1e-12)) * mh

        box_x = mx - 4.0
        box_y = my - 4.0
        box_w = mw + 8.0
        box_h = mh + 14.0
        W = box_w * 10.0
        H = box_h * 10.0
        cx_s = (ox - box_x) * 10.0
        cy_s = (oy - box_y) * 10.0
        r_mm = float(cone_radius_mm) if cone_radius_mm is not None else max(mw, mh) * 0.55
        r_s = r_mm * 10.0

        a_mid = math.radians(float(heading) - 90.0)
        a1 = math.radians(float(heading) - float(fov) * 0.5 - 90.0)
        a2 = math.radians(float(heading) + float(fov) * 0.5 - 90.0)
        x1, y1 = cx_s + r_s * math.cos(a1), cy_s + r_s * math.sin(a1)
        x2, y2 = cx_s + r_s * math.cos(a2), cy_s + r_s * math.sin(a2)
        gx2, gy2 = cx_s + r_s * math.cos(a_mid), cy_s + r_s * math.sin(a_mid)
        large_arc = 1 if float(fov) > 180.0 else 0

        # North arrow & caption cleanly below the silhouette
        na_x = 46.0
        na_y = (my - box_y + mh + 6.0) * 10.0
        lbl_x = 86.0
        lbl_y = na_y + 10.0

        svg_str = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">'
            f'<defs><linearGradient id="vcg" gradientUnits="userSpaceOnUse" '
            f'x1="{cx_s:.1f}" y1="{cy_s:.1f}" x2="{gx2:.1f}" y2="{gy2:.1f}">'
            f'<stop offset="0%" stop-color="{col_cone}" stop-opacity="0.65"/>'
            f'<stop offset="68%" stop-color="{col_cone}" stop-opacity="0.26"/>'
            f'<stop offset="100%" stop-color="{col_cone}" stop-opacity="0.0"/>'
            f'</linearGradient></defs>'
            f'<path d="M {cx_s:.1f},{cy_s:.1f} L {x1:.1f},{y1:.1f} A {r_s:.1f},{r_s:.1f} 0 {large_arc},1 {x2:.1f},{y2:.1f} Z" fill="url(#vcg)"/>'
            f'<g transform="translate({cx_s:.1f},{cy_s:.1f}) rotate({float(heading):.1f})">'
            f'<polygon points="0,-10 -6,7 6,7" fill="{col_ink}"/>'
            f'</g>'
            f'<g transform="translate({na_x:.1f},{na_y:.1f}) rotate({n_rot:.1f})">'
            f'<polygon points="0,-24 -7,10 0,3 7,10" fill="{col_ink}"/>'
            f'<text x="0" y="-30" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" '
            f'font-size="16" font-weight="700" fill="{col_ink}">{_html.escape(str(north_label)[:2].upper())}</text>'
            f'</g>'
            f'<text x="{lbl_x:.1f}" y="{lbl_y:.1f}" font-family="DejaVu Sans, Arial, sans-serif" '
            f'font-size="19" fill="{col_ink}">{_html.escape(str(label))}</text>'
            f'</svg>'
        )
        svg_path = _project_scratch_file(f"view_cone_{item_id or 'vc'}", ".svg")
        with open(svg_path, "w", encoding="utf-8") as fh:
            fh.write(svg_str)

        pic = QgsLayoutItemPicture(lay)
        pic.setPicturePath(svg_path)
        pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
        _place(lay, pic, box_x, box_y, box_w, box_h, item_id)
        lay.refresh()
        return {
            "item_id": pic.id() or pic.uuid(),
            "path": svg_path,
            "heading": float(heading),
            "anchored_to": str(map_id),
            "camera_mm": [round(ox, 2), round(oy, 2)],
        }

    W = max(18.0, float(width)) * 10.0
    H = max(12.0, float(height)) * 10.0
    cx, cy = H * 0.55, H * 0.55
    r = H * 0.42
    # SVG angle: 0° = North (-Y), clockwise
    a1 = math.radians(float(heading) - float(fov) * 0.5 - 90.0)
    a2 = math.radians(float(heading) + float(fov) * 0.5 - 90.0)
    x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
    x2, y2 = cx + r * math.cos(a2), cy + r * math.sin(a2)

    svg_str = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">'
        f'<defs><radialGradient id="vc" cx="50%" cy="50%" r="50%">'
        f'<stop offset="0%" stop-color="{col_cone}" stop-opacity="0.55"/>'
        f'<stop offset="100%" stop-color="{col_cone}" stop-opacity="0.05"/>'
        f'</radialGradient></defs>'
        f'<path d="M {cx:.1f},{cy:.1f} L {x1:.1f},{y1:.1f} A {r:.1f},{r:.1f} 0 0,1 {x2:.1f},{y2:.1f} Z" fill="url(#vc)"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.0" fill="{col_cone}"/>'
        f'<g transform="translate({cx:.1f},{cy:.1f}) rotate({n_rot:.1f})">'
        f'<polygon points="0,-28 -7,8 0,2 7,8" fill="{col_ink}"/>'
        f'<text x="0" y="-34" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" '
        f'font-size="16" font-weight="700" fill="{col_ink}">{_html.escape(str(north_label)[:2].upper())}</text>'
        f'</g>'
        f'<text x="{cx + r + 14:.1f}" y="{cy + 6:.1f}" font-family="DejaVu Sans, Arial, sans-serif" '
        f'font-size="17" fill="{col_ink}">{_html.escape(str(label))}</text>'
        f'</svg>'
    )
    svg_path = _project_scratch_file(f"view_cone_{item_id or 'vc'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(svg_str)

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, x, y, width, height, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "path": svg_path, "heading": float(heading)}


@tool(
    "Add a minimalist editorial leader-line callout (Oguzhan Kose style): bold accented multi-line title + "
    "crisp multi-line subtitle + straight or curved quadratic Bezier stem ending in a dot or arrowhead on the feature.",
    {
        "layout": S("string", ""),
        "x": S("number", "text box top-left x mm"), "y": S("number", "text box top-left y mm"),
        "width": S("number", "text box width mm, default 52"), "height": S("number", "text box height mm, default 12"),
        "anchor_x": S("number", "target feature x mm on the layout page"),
        "anchor_y": S("number", "target feature y mm on the layout page"),
        "title": S("string", "bold header (supports \\n multi-line)"),
        "subtitle": S("string", "secondary metric line (supports \\n multi-line)"),
        "accent_color": S("string", "title colour, default '#7c2d64'"),
        "text_color": S("string", "subtitle colour, default '#1f2937'"),
        "line_color": S("string", "optional stem/dot colour (defaults to text_color)"),
        "curved": S("boolean", "use graceful curved Bezier leader line, default false"),
        "arrow": S("boolean", "draw crisp arrowhead at anchor end instead of dot, default false"),
        "align": S("string", "'left' | 'right' | 'center', default 'left'"),
        "font_size": S("number", "body font pt, default 7.0"),
        "dot_size": S("number", "anchor dot radius SVG units, default 5.0"),
        "item_id": S("string", ""),
    },
)
def add_layout_leader_callout(
    layout=None, x=0, y=0, width=52, height=12, anchor_x=None, anchor_y=None,
    title="", subtitle="", accent_color="#7c2d64", text_color="#1f2937",
    line_color=None, curved=False, arrow=False, align="left", font_size=7.0,
    dot_size=5.0, item_id=None, **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    x0, y0, w0, h0 = float(x), float(y), float(width), float(height)
    ax = float(anchor_x) if anchor_x is not None else (x0 + w0 * 0.2)
    ay = float(anchor_y) if anchor_y is not None else (y0 + h0 + 12.0)

    t_lines = [ln for ln in str(title or "").split("\n")] if title else []
    s_lines = [ln for ln in str(subtitle or "").split("\n")] if subtitle else []
    fs_px = max(14.0, float(font_size or 7.0) * 2.85)
    t_fs = fs_px * 1.12
    t_lh = t_fs * 1.24
    s_lh = fs_px * 1.26
    txt_h_px = len(t_lines) * t_lh + len(s_lines) * s_lh
    txt_h_mm = max(3.5, txt_h_px / 10.0 + 0.8)

    bulge_pad = 4.5 if curved else 1.8
    min_x = min(x0, ax - bulge_pad)
    min_y = min(y0, ay - bulge_pad)
    max_x = max(x0 + w0, ax + bulge_pad)
    max_y = max(y0 + max(h0, txt_h_mm), ay + bulge_pad)
    bw, bh = max(10.0, max_x - min_x), max(8.0, max_y - min_y)
    W, H = bw * 10.0, bh * 10.0

    tx = (x0 - min_x) * 10.0
    ty = (y0 - min_y) * 10.0
    tw = w0 * 10.0
    sx = (ax - min_x) * 10.0
    sy = (ay - min_y) * 10.0

    al = str(align or "left").strip().lower()
    if al == "right":
        tx_pos, t_anch = tx + tw, "end"
    elif al == "center":
        tx_pos, t_anch = tx + tw * 0.5, "middle"
    else:
        tx_pos, t_anch = tx, "start"

    # Choose natural stem attachment side
    if sy > ty + txt_h_px + 12.0:
        stem_x, stem_y = max(tx + 6.0, min(tx + tw - 6.0, sx)), ty + txt_h_px + 5.0
    elif sy < ty - 12.0:
        stem_x, stem_y = max(tx + 6.0, min(tx + tw - 6.0, sx)), ty - 4.0
    elif sx < tx:
        stem_x, stem_y = tx - 5.0, ty + txt_h_px * 0.45
    else:
        stem_x, stem_y = tx + tw + 5.0, ty + txt_h_px * 0.45

    c_acc = QColor(accent_color).name()
    c_txt = QColor(text_color).name()
    c_ln = QColor(line_color or text_color).name()
    dsz = max(2.2, float(dot_size or 5.0))

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
    if curved:
        mx = (stem_x + sx) * 0.5 + (sy - stem_y) * 0.16
        my = (stem_y + sy) * 0.5 - (sx - stem_x) * 0.16
        parts.append(f'<path d="M {stem_x:.1f},{stem_y:.1f} Q {mx:.1f},{my:.1f} {sx:.1f},{sy:.1f}" fill="none" stroke="{c_ln}" stroke-width="2.0" stroke-linecap="round"/>')
        dx_a, dy_a = sx - mx, sy - my
    else:
        parts.append(f'<line x1="{stem_x:.1f}" y1="{stem_y:.1f}" x2="{sx:.1f}" y2="{sy:.1f}" stroke="{c_ln}" stroke-width="2.0" stroke-linecap="round"/>')
        dx_a, dy_a = sx - stem_x, sy - stem_y

    if arrow:
        dl = math.hypot(dx_a, dy_a) or 1.0
        ux, uy = dx_a / dl, dy_a / dl
        px_n, py_n = -uy, ux
        al_len, al_w = 13.0, 5.5
        p1 = (sx - ux * al_len + px_n * al_w, sy - uy * al_len + py_n * al_w)
        p2 = (sx - ux * al_len - px_n * al_w, sy - uy * al_len - py_n * al_w)
        parts.append(f'<polygon points="{sx:.1f},{sy:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{c_ln}"/>')
    else:
        parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="{dsz:.1f}" fill="{c_ln}" stroke="#ffffff" stroke-width="1.4"/>')

    cur_y = ty
    for ln in t_lines:
        cur_y += t_lh
        parts.append(
            f'<text x="{tx_pos:.1f}" y="{cur_y - t_fs * 0.22:.1f}" text-anchor="{t_anch}" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="{t_fs:.1f}" font-weight="700" fill="{c_acc}">{_html.escape(ln)}</text>'
        )
    for ln in s_lines:
        cur_y += s_lh
        parts.append(
            f'<text x="{tx_pos:.1f}" y="{cur_y - fs_px * 0.22:.1f}" text-anchor="{t_anch}" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="{fs_px:.1f}" fill="{c_txt}">{_html.escape(ln)}</text>'
        )
    parts.append("</svg>")

    svg_path = _project_scratch_file(f"leader_callout_{item_id or 'lc'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, min_x, min_y, bw, bh, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "path": svg_path}


@tool(
    "Add a publication-grade vector SVG colorbar legend (discrete stepped pills or smooth continuous linearGradient) "
    "with optional diverging zero divider tick, custom ticks, title, unit, and translucent backing card.",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "title": S("string", "colorbar title"),
        "stops": S("array", "list of {value (or label), color} dicts in ascending order", items={"type": "object"}),
        "ticks": S("array", "optional tick labels aligned evenly along bar", items={"type": "string"}),
        "orientation": S("string", "'horizontal' | 'vertical', default 'horizontal'"),
        "mode": S("string", "'discrete' | 'continuous', default 'continuous'"),
        "zero_tick": S("number", "optional fractional position (0..1) along the bar to emphasize with a vertical zero line"),
        "unit": S("string", "optional unit suffix, e.g. '°C', 'mm', 'days'"),
        "text_color": S("string", "default '#2a2622'"),
        "muted_color": S("string", "default '#64748b'"),
        "background": S("string", "optional card background colour, default 'none'"),
        "background_opacity": S("number", "0..1 card opacity, default 1.0"),
        "item_id": S("string", ""),
    },
)
def add_layout_colorbar_svg(
    layout=None, x=0, y=0, width=72, height=16, title="", stops=None, ticks=None,
    orientation="horizontal", mode="continuous", zero_tick=None, unit="",
    text_color="#2a2622", muted_color="#64748b", background="none",
    background_opacity=1.0, item_id=None, **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    st_list = list(stops or [{"label": "Low", "color": "#dbeafe"}, {"label": "High", "color": "#1e3a8a"}])
    W = max(18.0, float(width)) * 10.0
    H = max(10.0, float(height)) * 10.0
    c_txt = QColor(text_color).name()
    c_mut = QColor(muted_color).name()
    font = "DejaVu Sans, Arial, sans-serif"
    orient = str(orientation or "horizontal").strip().lower()
    is_disc = str(mode or "continuous").strip().lower() == "discrete"

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
    if background and str(background).lower() != "none":
        bo = max(0.0, min(1.0, float(background_opacity if background_opacity is not None else 1.0)))
        parts.append(f'<rect x="0" y="0" width="{W:.1f}" height="{H:.1f}" rx="8" fill="{QColor(background).name()}" fill-opacity="{bo:.2f}"/>')

    if orient == "vertical":
        bx, bw = 18.0, min(32.0, W * 0.22)
        by = 34.0 if title else 14.0
        bh = max(30.0, H - by - 18.0)
        if title:
            parts.append(f'<text x="8" y="22" font-family="{font}" font-size="16" font-weight="700" fill="{c_txt}">{_html.escape(str(title))}</text>')
        if is_disc:
            n = len(st_list)
            sh = bh / max(1, n)
            for i, s in enumerate(reversed(st_list)):
                parts.append(f'<rect x="{bx:.1f}" y="{by + i * sh:.1f}" width="{bw:.1f}" height="{sh:.1f}" fill="{QColor(s.get("color", "#ccc")).name()}" stroke="#ffffff" stroke-width="1"/>')
        else:
            gid = f"cbg_{item_id or 'v'}"
            parts.append(f'<defs><linearGradient id="{gid}" x1="0%" y1="100%" x2="0%" y2="0%">')
            for i, s in enumerate(st_list):
                pct = (100.0 * i / max(1, len(st_list) - 1))
                parts.append(f'<stop offset="{pct:.1f}%" stop-color="{QColor(s.get("color", "#ccc")).name()}"/>')
            parts.append('</linearGradient></defs>')
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="url(#{gid})" stroke="{c_mut}" stroke-opacity="0.45" stroke-width="1"/>')
        t_labels = list(ticks) if ticks else [str(s.get("label", s.get("value", ""))) for s in st_list]
        nt = max(1, len(t_labels) - 1)
        for i, tl in enumerate(reversed(t_labels)):
            ty = by + (bh * i / nt) if len(t_labels) > 1 else by + bh * 0.5
            parts.append(f'<text x="{bx + bw + 10:.1f}" y="{ty + 5:.1f}" font-family="{font}" font-size="14" fill="{c_mut}">{_html.escape(str(tl))}</text>')
    else:
        pad_x = 14.0
        by = 36.0 if title else 12.0
        bw = max(30.0, W - pad_x * 2)
        bh = min(30.0, max(16.0, (H - by) * 0.42))
        if title:
            t_str = f"{title} ({unit})" if unit else str(title)
            parts.append(f'<text x="{pad_x:.1f}" y="23" font-family="{font}" font-size="16" font-weight="700" fill="{c_txt}">{_html.escape(t_str)}</text>')
        if is_disc:
            n = len(st_list)
            sw = bw / max(1, n)
            for i, s in enumerate(st_list):
                parts.append(f'<rect x="{pad_x + i * sw:.1f}" y="{by:.1f}" width="{sw:.1f}" height="{bh:.1f}" fill="{QColor(s.get("color", "#ccc")).name()}" stroke="#ffffff" stroke-width="1.2"/>')
        else:
            gid = f"cbg_{item_id or 'h'}"
            parts.append(f'<defs><linearGradient id="{gid}" x1="0%" y1="0%" x2="100%" y2="0%">')
            for i, s in enumerate(st_list):
                pct = (100.0 * i / max(1, len(st_list) - 1))
                parts.append(f'<stop offset="{pct:.1f}%" stop-color="{QColor(s.get("color", "#ccc")).name()}"/>')
            parts.append('</linearGradient></defs>')
            parts.append(f'<rect x="{pad_x:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="url(#{gid})" stroke="{c_mut}" stroke-opacity="0.45" stroke-width="1"/>')
        if zero_tick is not None:
            zf = max(0.0, min(1.0, float(zero_tick)))
            zx = pad_x + bw * zf
            parts.append(f'<line x1="{zx:.1f}" y1="{by - 4:.1f}" x2="{zx:.1f}" y2="{by + bh + 6:.1f}" stroke="{c_txt}" stroke-width="2.2"/>')
        t_labels = list(ticks) if ticks else [str(s.get("label", s.get("value", ""))) for s in st_list]
        if is_disc and len(t_labels) == len(st_list):
            sw = bw / max(1, len(st_list))
            for i, tl in enumerate(t_labels):
                tx = pad_x + (i + 0.5) * sw
                parts.append(f'<text x="{tx:.1f}" y="{by + bh + 22:.1f}" text-anchor="middle" font-family="{font}" font-size="14" fill="{c_mut}">{_html.escape(str(tl))}</text>')
        else:
            nt = max(1, len(t_labels) - 1)
            for i, tl in enumerate(t_labels):
                tx = pad_x + (bw * i / nt) if len(t_labels) > 1 else pad_x + bw * 0.5
                anch = "start" if i == 0 else ("end" if i == len(t_labels) - 1 else "middle")
                parts.append(f'<text x="{tx:.1f}" y="{by + bh + 22:.1f}" text-anchor="{anch}" font-family="{font}" font-size="14" fill="{c_mut}">{_html.escape(str(tl))}</text>')

    parts.append("</svg>")
    svg_path = _project_scratch_file(f"colorbar_{item_id or 'cb'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, x, y, width, height, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "path": svg_path}


@tool(
    "Add a publication-grade editorial vector SVG chart directly into a print layout "
    "(Oguzhan Kose data-storytelling style). Supports 7 chart kinds: "
    "'profile' (elevation / plume / telemetry area curve), "
    "'timeline' (chronological event strip, e.g. fault ruptures or storm days), "
    "'bars' (vertical distribution / missing-data pile histogram), "
    "'radial_cycle' (concentric dual-ring polar cycle glyph), "
    "'sparkline' (minimalist editorial trend line), "
    "'dot_pile' (geometric dot-matrix piles with large bold counts, e.g. Meteorites NULL), and "
    "'barcode_fan' (dense timeline barcode histogram or radial spiral cluster, e.g. Grain Corridor).",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "kind": S("string", "'profile' | 'timeline' | 'bars' | 'radial_cycle' | 'sparkline' | 'dot_pile' | 'barcode_fan'"),
        "title": S("string", "tracked uppercase header"),
        "subtitle": S("string", "optional concise caption"),
        "data": S(
            "array",
            "list of data dicts: profile/bars/sparkline [{label, value, color?}]; "
            "timeline [{year/label, value?, color?, highlight?}]; "
            "radial_cycle [{label, outer, inner}]; "
            "dot_pile [{label, count, subtitle?, color?, shape? ('triangle'|'trapezoid'|'block')}]; "
            "barcode_fan [{value, color?, style? ('barcode'|'spiral')}]",
            items={"type": "object"},
        ),
        "color": S("string", "primary accent colour, default '#b45309'"),
        "secondary_color": S("string", "secondary series colour, default '#2563eb'"),
        "text_color": S("string", "label colour, default '#2a2622'"),
        "muted_color": S("string", "axis & subtitle colour, default '#726b62'"),
        "background": S("string", "optional card background colour, default 'none'"),
        "background_opacity": S("number", "card fill opacity 0..1 (for frosted translucent cards), default 1.0"),
        "item_id": S("string", ""),
    },
)
def add_layout_chart_svg(
    layout=None, x=0, y=0, width=76, height=34, kind="profile", title="", subtitle="",
    data=None, color="#b45309", secondary_color="#2563eb", text_color="#2a2622",
    muted_color="#726b62", background="none", background_opacity=1.0, item_id=None, **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    pts = data or []
    W = max(24.0, float(width)) * 10.0
    H = max(14.0, float(height)) * 10.0
    c_pri = QColor(color).name()
    c_sec = QColor(secondary_color).name()
    c_txt = QColor(text_color).name()
    c_mut = QColor(muted_color).name()
    font = "DejaVu Sans, Arial, sans-serif"

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
    if background and str(background).lower() != "none":
        bo = max(0.0, min(1.0, float(background_opacity if background_opacity is not None else 1.0)))
        parts.append(f'<rect x="0" y="0" width="{W:.1f}" height="{H:.1f}" rx="12" fill="{QColor(background).name()}" fill-opacity="{bo:.2f}"/>')

    top_y = 14.0
    if title:
        parts.append(
            f'<text x="8" y="24" font-family="{font}" font-size="18" font-weight="700" '
            f'letter-spacing="1.8" fill="{c_mut}">{_html.escape(str(title).upper())}</text>'
        )
        top_y = 40.0
    if subtitle:
        parts.append(
            f'<text x="8" y="{top_y + 12:.1f}" font-family="{font}" font-size="15" '
            f'fill="{c_mut}">{_html.escape(str(subtitle))}</text>'
        )
        top_y += 24.0

    k = str(kind or "profile").strip().lower()
    pad_l, pad_r, pad_b = 14.0, 14.0, 32.0
    pw = max(20.0, W - pad_l - pad_r)
    ph = max(20.0, H - top_y - pad_b)
    y_base = top_y + ph

    if k in ("profile", "area", "sparkline") and pts:
        vals = [float(d.get("value", 0.0)) for d in pts]
        vmin, vmax = min(vals), max(vals)
        if vmax <= vmin:
            vmax = vmin + 1.0
        n = len(vals)
        coords = []
        for i, v in enumerate(vals):
            px = pad_l + (pw * i / max(1, n - 1))
            py = y_base - ((v - vmin) / (vmax - vmin)) * (ph * 0.88)
            coords.append((px, py))
        line_d = " ".join(f"{'M' if i == 0 else 'L'} {cx:.1f},{cy:.1f}" for i, (cx, cy) in enumerate(coords))
        if k in ("profile", "area"):
            area_d = f"{line_d} L {coords[-1][0]:.1f},{y_base:.1f} L {coords[0][0]:.1f},{y_base:.1f} Z"
            parts.append(f'<path d="{area_d}" fill="{c_pri}" fill-opacity="0.22"/>')
        parts.append(f'<line x1="{pad_l:.1f}" y1="{y_base:.1f}" x2="{pad_l + pw:.1f}" y2="{y_base:.1f}" stroke="{c_mut}" stroke-opacity="0.4" stroke-width="1.4"/>')
        parts.append(f'<path d="{line_d}" fill="none" stroke="{c_pri}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')
        # Highlight start, peak, and end labels (deduplicated to avoid overlapping text when peak is at an edge)
        peak_i = max(range(n), key=lambda idx: vals[idx])
        seen_idx = set()
        for idx, anchor in ((0, "start"), (peak_i, "middle"), (n - 1, "end")):
            if idx in seen_idx:
                continue
            seen_idx.add(idx)
            cx, cy = coords[idx]
            lbl = _html.escape(str(pts[idx].get("label", "")))
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="{c_pri}" stroke="#ffffff" stroke-width="1.4"/>')
            if lbl:
                parts.append(f'<text x="{cx:.1f}" y="{y_base + 20:.1f}" text-anchor="{anchor}" font-family="{font}" font-size="14" fill="{c_mut}">{lbl}</text>')
        peak_anchor = "start" if peak_i == 0 else ("end" if peak_i == n - 1 else "middle")
        parts.append(f'<text x="{coords[peak_i][0]:.1f}" y="{max(top_y + 12, coords[peak_i][1] - 10):.1f}" text-anchor="{peak_anchor}" font-family="{font}" font-size="15" font-weight="700" fill="{c_txt}">{vals[peak_i]:g}</text>')

    elif k == "bars" and pts:
        vals = [max(0.0, float(d.get("value", 0.0))) for d in pts]
        vmax = max(vals) or 1.0
        n = len(vals)
        bw = (pw / n) * 0.72
        step = pw / n
        parts.append(f'<line x1="{pad_l:.1f}" y1="{y_base:.1f}" x2="{pad_l + pw:.1f}" y2="{y_base:.1f}" stroke="{c_mut}" stroke-opacity="0.45" stroke-width="1.4"/>')
        for i, d in enumerate(pts):
            v = vals[i]
            bh = (v / vmax) * (ph * 0.85)
            bx = pad_l + i * step + (step - bw) * 0.5
            by = y_base - bh
            bc = QColor(d.get("color", c_pri)).name()
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{bc}"/>')
            lbl = _html.escape(str(d.get("label", "")))
            if lbl and (n <= 12 or i % max(1, n // 8) == 0):
                parts.append(f'<text x="{bx + bw * 0.5:.1f}" y="{y_base + 19:.1f}" text-anchor="middle" font-family="{font}" font-size="13" fill="{c_mut}">{lbl}</text>')

    elif k == "timeline" and pts:
        mid_y = top_y + ph * 0.52
        parts.append(f'<line x1="{pad_l:.1f}" y1="{mid_y:.1f}" x2="{pad_l + pw:.1f}" y2="{mid_y:.1f}" stroke="{c_mut}" stroke-opacity="0.55" stroke-width="2.4"/>')
        n = len(pts)
        for i, d in enumerate(pts):
            cx = pad_l + (pw * i / max(1, n - 1))
            col = QColor(d.get("color", c_pri)).name()
            is_hi = bool(d.get("highlight", False))
            r = 8.5 if is_hi else 5.5
            parts.append(f'<circle cx="{cx:.1f}" cy="{mid_y:.1f}" r="{r:.1f}" fill="{col}" stroke="#ffffff" stroke-width="1.8"/>')
            lbl = _html.escape(str(d.get("year") or d.get("label") or ""))
            sub = _html.escape(str(d.get("note") or ""))
            y_lbl = mid_y - 16.0 if (i % 2 == 0) else mid_y + 26.0
            parts.append(f'<text x="{cx:.1f}" y="{y_lbl:.1f}" text-anchor="middle" font-family="{font}" font-size="15" font-weight="{"700" if is_hi else "500"}" fill="{col if is_hi else c_txt}">{lbl}</text>')
            if sub:
                y_sub = y_lbl - 15.0 if (i % 2 == 0) else y_lbl + 15.0
                parts.append(f'<text x="{cx:.1f}" y="{y_sub:.1f}" text-anchor="middle" font-family="{font}" font-size="12" fill="{c_mut}">{sub}</text>')

    elif k == "radial_cycle" and pts:
        cx_c = W * 0.5
        cy_c = top_y + ph * 0.52
        r_max = min(pw, ph) * 0.44
        r_mid = r_max * 0.62
        n = len(pts)
        max_out = max((float(d.get("outer", 0)) for d in pts), default=1.0) or 1.0
        max_in = max((float(d.get("inner", 0)) for d in pts), default=1.0) or 1.0
        parts.append(f'<circle cx="{cx_c:.1f}" cy="{cy_c:.1f}" r="{r_max:.1f}" fill="none" stroke="{c_mut}" stroke-opacity="0.25" stroke-width="1.2"/>')
        parts.append(f'<circle cx="{cx_c:.1f}" cy="{cy_c:.1f}" r="{r_mid:.1f}" fill="none" stroke="{c_mut}" stroke-opacity="0.25" stroke-width="1.2"/>')
        out_pts, in_pts = [], []
        for i, d in enumerate(pts):
            ang = math.radians(-90.0 + (360.0 * i / max(1, n)))
            ro = r_mid + (r_max - r_mid) * (float(d.get("outer", 0)) / max_out)
            ri = r_mid * 0.28 + (r_mid * 0.68) * (float(d.get("inner", 0)) / max_in)
            out_pts.append((cx_c + ro * math.cos(ang), cy_c + ro * math.sin(ang)))
            in_pts.append((cx_c + ri * math.cos(ang), cy_c + ri * math.sin(ang)))
        d_out = " ".join(f"{'M' if i == 0 else 'L'} {px:.1f},{py:.1f}" for i, (px, py) in enumerate(out_pts)) + " Z"
        d_in = " ".join(f"{'M' if i == 0 else 'L'} {px:.1f},{py:.1f}" for i, (px, py) in enumerate(in_pts)) + " Z"
        parts.append(f'<path d="{d_out}" fill="{c_pri}" fill-opacity="0.22" stroke="{c_pri}" stroke-width="2.6"/>')
        parts.append(f'<path d="{d_in}" fill="{c_sec}" fill-opacity="0.28" stroke="{c_sec}" stroke-width="2.4"/>')

    elif k == "dot_pile" and pts:
        n_piles = len(pts)
        slot_w = pw / max(1, n_piles)
        for i, d in enumerate(pts):
            cx_p = pad_l + (i + 0.5) * slot_w
            col = QColor(d.get("color", c_pri)).name()
            cnt = int(d.get("count", 0))
            lbl = _html.escape(str(d.get("label", "")))
            sub = _html.escape(str(d.get("subtitle", "")))
            shp = str(d.get("shape", "triangle")).strip().lower()
            pile_w = slot_w * 0.72
            pile_h = ph * 0.58
            pile_bot = y_base - 38.0
            max_cnt = max(int(p.get("count", 1)) for p in pts) or 1
            scale_f = max(0.32, math.sqrt(max(cnt, 1) / float(max_cnt)))
            eff_w = pile_w * scale_f
            eff_h = pile_h * scale_f
            rows_n = max(4, min(14, int(round(eff_h / 11.0))))
            r_dot = max(2.2, min(4.2, eff_h / (rows_n * 2.5)))
            for ri in range(rows_n):
                frac = ri / max(1, rows_n - 1)  # 0 top -> 1 bottom
                if shp == "block":
                    rw = eff_w * 0.85
                elif shp == "trapezoid":
                    rw = eff_w * (0.45 + 0.55 * frac)
                else:
                    rw = eff_w * (0.14 + 0.86 * frac)
                n_cols = max(1, int(round(rw / (r_dot * 2.6))))
                yy = pile_bot - eff_h + frac * eff_h
                for ci in range(n_cols):
                    xx = cx_p - (rw * 0.5) + (rw * ci / max(1, n_cols - 1)) if n_cols > 1 else cx_p
                    parts.append(f'<circle cx="{xx:.1f}" cy="{yy:.1f}" r="{r_dot:.1f}" fill="{col}" fill-opacity="0.88"/>')
            parts.append(f'<text x="{cx_p:.1f}" y="{pile_bot + 26:.1f}" text-anchor="middle" font-family="{font}" font-size="22" font-weight="700" fill="{col}">{cnt:,}</text>')
            if lbl:
                parts.append(f'<text x="{cx_p:.1f}" y="{pile_bot + 44:.1f}" text-anchor="middle" font-family="{font}" font-size="14" font-weight="600" fill="{c_txt}">{lbl}</text>')
            if sub:
                parts.append(f'<text x="{cx_p:.1f}" y="{pile_bot + 60:.1f}" text-anchor="middle" font-family="{font}" font-size="12" fill="{c_mut}">{sub}</text>')

    elif k == "barcode_fan" and pts:
        bf_style = str(kwargs.get("style") or (pts[0].get("style") if isinstance(pts[0], dict) else "barcode") or "barcode").strip().lower()
        if bf_style == "spiral":
            cx_s = W * 0.5
            cy_s = top_y + ph * 0.5
            r_max = min(pw, ph) * 0.45
            n_d = max(1, len(pts))
            gold = 2.399963229728653
            for i, d in enumerate(pts):
                frac = math.sqrt((i + 0.5) / float(n_d))
                ang = i * gold
                px = cx_s + r_max * frac * math.cos(ang)
                py = cy_s + r_max * frac * math.sin(ang)
                col = QColor(d.get("color", c_pri)).name()
                r_dot = max(1.8, min(4.8, 1.8 + 2.6 * float(d.get("value", 0.5))))
                parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r_dot:.1f}" fill="{col}" fill-opacity="0.88"/>')
        else:
            vals = [max(0.05, float(d.get("value", 0.5))) for d in pts]
            vmax = max(vals) or 1.0
            n_b = len(vals)
            step = pw / max(1, n_b)
            bw = max(1.2, step * 0.65)
            for i, d in enumerate(pts):
                bh = (vals[i] / vmax) * (ph * 0.88)
                bx = pad_l + i * step
                by = y_base - bh
                col = QColor(d.get("color", c_pri)).name()
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" fill-opacity="0.85"/>')
            parts.append(f'<line x1="{pad_l:.1f}" y1="{y_base:.1f}" x2="{pad_l + pw:.1f}" y2="{y_base:.1f}" stroke="{c_mut}" stroke-opacity="0.45" stroke-width="1.2"/>')

    parts.append("</svg>")
    svg_path = _project_scratch_file(f"chart_{k}_{item_id or 'svg'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, x, y, width, height, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "kind": k, "path": svg_path, "points": len(pts)}


@tool(
    "Add a publication-grade proportional symbol legend rendered as crisp vector SVG: "
    "'nested_circles' (bottom-tangent concentric circles with dashed ticks & labels, e.g. AI Is the New Black MW/GW legend) or "
    "'column_scale' (stepped 3D-shaded mini hex columns of ascending heights, e.g. Istanbul Rainfall mm scale).",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "title": S("string", "optional tracked uppercase header"),
        "kind": S("string", "'nested_circles' | 'column_scale', default 'nested_circles'"),
        "items": S("array", "descending/ascending list of {label, value, color?}", items={"type": "object"}),
        "color": S("string", "primary ink/circle colour, default '#111827'"),
        "accent_color": S("string", "column fill tint (for column_scale), default '#1f6b9a'"),
        "text_color": S("string", "default '#1e293b'"),
        "muted_color": S("string", "default '#64748b'"),
        "background": S("string", "optional card background colour, default 'none'"),
        "background_opacity": S("number", "0..1 card opacity, default 1.0"),
        "item_id": S("string", ""),
    },
)
def add_layout_proportional_legend_svg(
    layout=None, x=0, y=0, width=48, height=34, title="", kind="nested_circles",
    items=None, color="#111827", accent_color="#1f6b9a", text_color="#1e293b",
    muted_color="#64748b", background="none", background_opacity=1.0, item_id=None, **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    rows = list(items or [{"label": "4,000 MW", "value": 4000}, {"label": "1,000 MW", "value": 1000}, {"label": "100 MW", "value": 100}])
    W = max(18.0, float(width)) * 10.0
    H = max(14.0, float(height)) * 10.0
    c_pri = QColor(color).name()
    c_acc = QColor(accent_color).name()
    c_txt = QColor(text_color).name()
    c_mut = QColor(muted_color).name()
    font = "DejaVu Sans, Arial, sans-serif"

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
    if background and str(background).lower() != "none":
        bo = max(0.0, min(1.0, float(background_opacity if background_opacity is not None else 1.0)))
        parts.append(f'<rect x="0" y="0" width="{W:.1f}" height="{H:.1f}" rx="8" fill="{QColor(background).name()}" fill-opacity="{bo:.2f}"/>')

    top_y = 10.0
    if title:
        parts.append(f'<text x="8" y="22" font-family="{font}" font-size="16" font-weight="700" letter-spacing="1.4" fill="{c_mut}">{_html.escape(str(title).upper())}</text>')
        top_y = 38.0

    k = str(kind or "nested_circles").strip().lower()
    if k == "column_scale":
        asc = sorted(rows, key=lambda r: float(r.get("value", 1.0)))
        vmax = max((float(r.get("value", 1.0)) for r in asc), default=1.0) or 1.0
        n = max(1, len(asc))
        slot_w = (W - 24.0) / n
        y_bot = H - 28.0
        max_h = max(24.0, y_bot - top_y - 24.0)
        for i, r in enumerate(asc):
            v = max(0.0, float(r.get("value", 1.0)))
            ch = max(8.0, (v / vmax) * max_h)
            cx_c = 12.0 + (i + 0.5) * slot_w
            cw = min(28.0, slot_w * 0.42)
            col = QColor(r.get("color", c_acc)).name()
            # Mini 3D isometric hex-like stepped pillar
            parts.append(f'<polygon points="{cx_c - cw * 0.5:.1f},{y_bot - ch:.1f} {cx_c:.1f},{y_bot - ch + 5:.1f} {cx_c:.1f},{y_bot:.1f} {cx_c - cw * 0.5:.1f},{y_bot - 5:.1f}" fill="{col}" fill-opacity="0.92"/>')
            parts.append(f'<polygon points="{cx_c:.1f},{y_bot - ch + 5:.1f} {cx_c + cw * 0.5:.1f},{y_bot - ch:.1f} {cx_c + cw * 0.5:.1f},{y_bot - 5:.1f} {cx_c:.1f},{y_bot:.1f}" fill="{col}" fill-opacity="0.68"/>')
            parts.append(f'<polygon points="{cx_c:.1f},{y_bot - ch - 5:.1f} {cx_c + cw * 0.5:.1f},{y_bot - ch:.1f} {cx_c:.1f},{y_bot - ch + 5:.1f} {cx_c - cw * 0.5:.1f},{y_bot - ch:.1f}" fill="#ffffff" fill-opacity="0.22"/>')
            parts.append(f'<polygon points="{cx_c:.1f},{y_bot - ch - 5:.1f} {cx_c + cw * 0.5:.1f},{y_bot - ch:.1f} {cx_c:.1f},{y_bot - ch + 5:.1f} {cx_c - cw * 0.5:.1f},{y_bot - ch:.1f}" fill="{col}" fill-opacity="0.72" stroke="#ffffff" stroke-width="0.9"/>')
            parts.append(f'<text x="{cx_c:.1f}" y="{y_bot - ch - 10:.1f}" text-anchor="middle" font-family="{font}" font-size="14" font-weight="600" fill="{c_txt}">{_html.escape(str(r.get("label", v)))}</text>')
            parts.append(f'<text x="{cx_c:.1f}" y="{H - 8:.1f}" text-anchor="middle" font-family="{font}" font-size="12" fill="{c_mut}">{i + 1}×</text>')
    else:
        desc = sorted(rows, key=lambda r: float(r.get("value", 1.0)), reverse=True)
        vmax = max((float(r.get("value", 1.0)) for r in desc), default=1.0) or 1.0
        r_max = min((H - top_y - 16.0) * 0.48, W * 0.28)
        cx_c = 16.0 + r_max
        y_bot = H - 12.0
        tx_lbl = cx_c + r_max + 18.0
        for r in desc:
            v = max(0.0, float(r.get("value", 1.0)))
            rad = max(3.5, r_max * ((v / vmax) ** 0.57))
            cy_c = y_bot - rad
            top_c = cy_c - rad
            parts.append(f'<circle cx="{cx_c:.1f}" cy="{cy_c:.1f}" r="{rad:.1f}" fill="none" stroke="{c_pri}" stroke-width="1.8"/>')
            parts.append(f'<line x1="{cx_c:.1f}" y1="{top_c:.1f}" x2="{tx_lbl - 6:.1f}" y2="{top_c:.1f}" stroke="{c_mut}" stroke-width="1.0" stroke-dasharray="4,3"/>')
            parts.append(f'<text x="{tx_lbl:.1f}" y="{top_c + 5:.1f}" font-family="{font}" font-size="15" font-weight="600" fill="{c_txt}">{_html.escape(str(r.get("label", v)))}</text>')

    parts.append("</svg>")
    svg_path = _project_scratch_file(f"proplegend_{k}_{item_id or 'pl'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    _place(lay, pic, x, y, width, height, item_id)
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "kind": k, "path": svg_path}


def _render_custom_svg_preset(preset, W, H, params):
    p = dict(params or {})
    pk = str(preset or "").strip().lower()
    font = _html.escape(str(p.get("font", "DejaVu Sans, Arial, sans-serif")))
    serif = _html.escape(str(p.get("serif_font", "DejaVu Serif, Georgia, serif")))

    if pk == "key_ring_clock":
        cx, cy = W * 0.44, H * 0.50
        R = min(W, H) * 0.34
        # Smooth outer lynx band peaking near ~1.2 o'clock and inner white hare band
        outer_vals = [float(v) for v in p.get("outer", [2.5, 6.0, 9.8, 7.6, 4.5, 2.2, 1.5, 1.8, 2.0, 2.2])]
        inner_vals = [float(v) for v in p.get("inner", [9.2, 5.2, 2.4, 1.6, 1.4, 1.6, 2.0, 3.8, 6.8, 9.6])]

        def _smooth_pts(vals, r_base, r_amp):
            m = len(vals)
            vmax = max(vals) or 1.0
            pts = []
            for k in range(120):
                frac = k / 120.0
                ang = math.radians(90.0 - 360.0 * frac)
                pos = frac * m
                i0 = int(math.floor(pos)) % m
                i1 = (i0 + 1) % m
                tw = pos - math.floor(pos)
                tw = tw * tw * (3.0 - 2.0 * tw)
                vv = ((1.0 - tw) * vals[i0] + tw * vals[i1]) / vmax
                rr = r_base + r_amp * (vv ** 1.45)
                pts.append(f"{cx + rr * math.cos(ang):.1f},{cy - rr * math.sin(ang):.1f}")
            return " ".join(pts)

        o_col = QColor(p.get("outer_color", "#1a4d4c")).name()
        i_col = QColor(p.get("inner_color", "#e9f0ec")).name()
        t_col = QColor(p.get("text_color", "#103230")).name()
        # Tick labels 0, 2, 4, 6, 8 clockwise from 12 o'clock
        ticks = []
        for idx_t, lbl in ((0, "0"), (2, "2"), (4, "4"), (6, "6"), (8, "8")):
            ang = math.radians(90.0 - 360.0 * idx_t / 10.0)
            r0, r1, rt = R * 1.12, R * 1.24, R * 1.37
            ticks.append(f'<line x1="{cx + r0 * math.cos(ang):.1f}" y1="{cy - r0 * math.sin(ang):.1f}" x2="{cx + r1 * math.cos(ang):.1f}" y2="{cy - r1 * math.sin(ang):.1f}" stroke="{t_col}" stroke-width="2.2"/>')
            ticks.append(f'<text x="{cx + rt * math.cos(ang):.1f}" y="{cy - rt * math.sin(ang) + 6:.1f}" text-anchor="middle" font-family="{font}" font-size="22" font-weight="600" fill="{t_col}">{lbl}</text>')
        # Built-in crisp silhouettes: Canada lynx (upper-right) & Snowshoe hare (center)
        lx, ly = cx + R * 1.26, cy - R * 1.12
        lynx_svg = (
            f'<g transform="translate({lx:.1f},{ly:.1f}) scale({R / 155.0:.3f})">'
            f'<path d="M 10,48 L 16,24 L 6,12 L 2,0 L 13,6 L 22,2 L 27,12 L 42,16 L 68,14 L 84,22 L 94,16 L 98,28 L 86,38 L 88,68 L 76,68 L 72,46 L 44,44 L 38,68 L 26,68 L 24,48 Z" fill="{o_col}"/>'
            f'<text x="48" y="-12" text-anchor="middle" font-family="{serif}" font-size="26" fill="{t_col}">Canada lynx</text>'
            f'</g>'
        )
        hare_svg = (
            f'<g transform="translate({cx - R * 0.24:.1f},{cy - R * 0.28:.1f}) scale({R / 150.0:.3f})">'
            f'<path d="M 28,68 C 14,66 10,50 18,38 C 24,30 34,26 42,20 L 40,0 L 48,14 L 54,-2 L 58,18 C 66,22 72,30 68,42 C 66,52 72,62 64,68 L 28,68 Z" fill="{p.get("hare_color", "#ffffff")}" stroke="{o_col}" stroke-width="1.8" stroke-opacity="0.45"/>'
            f'</g>'
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">'
            f'<polygon points="{_smooth_pts(outer_vals, R * 0.72, R * 0.36)}" fill="{o_col}" fill-opacity="0.95"/>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{R * 0.73:.1f}" fill="{i_col}" stroke="{o_col}" stroke-width="2.0"/>'
            f'<polygon points="{_smooth_pts(inner_vals, R * 0.42, R * 0.24)}" fill="#ffffff" stroke="{o_col}" stroke-width="1.2" stroke-opacity="0.5"/>'
            f'{hare_svg}'
            f'<text x="{cx:.1f}" y="{cy + R * 0.46:.1f}" text-anchor="middle" font-family="{serif}" font-size="18" fill="{t_col}">Snowshoe hare</text>'
            f'{"".join(ticks)}{lynx_svg}'
            f'<text x="{cx:.1f}" y="{H - 12:.1f}" text-anchor="middle" font-family="{font}" font-size="19" fill="{t_col}">{_html.escape(str(p.get("caption", "years after the hare peak")))}</text>'
            f'</svg>'
        )

    if pk == "editorial_legend_card":
        bg = p.get("background", "none")
        bo = float(p.get("background_opacity", 0.90))
        bdr = p.get("border_color", "none")
        rx = float(p.get("rx", 10))
        t_col = QColor(p.get("title_color", "#1f2937")).name()
        txt_col = QColor(p.get("text_color", "#2a2622")).name()
        mut_col = QColor(p.get("muted_color", "#5c564e")).name()
        pad = float(p.get("pad", 16.0))
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
        if bg and str(bg).lower() != "none":
            stroke_attr = f' stroke="{QColor(bdr).name()}" stroke-width="1.4"' if (bdr and str(bdr).lower() != "none") else ""
            parts.append(f'<rect x="1" y="1" width="{W - 2:.1f}" height="{H - 2:.1f}" rx="{rx:.1f}" fill="{QColor(bg).name()}" fill-opacity="{bo:.2f}"{stroke_attr}/>')
        cur_y = pad + 18.0
        title = p.get("title", "")
        if title:
            parts.append(f'<text x="{pad:.1f}" y="{cur_y:.1f}" font-family="{font}" font-size="19" font-weight="700" letter-spacing="2.0" fill="{t_col}">{_html.escape(str(title).upper())}</text>')
            cur_y += 22.0
        sections = list(p.get("sections", []))
        if not sections and p.get("rows"):
            sections = [{"rows": p["rows"]}]
        # Count total weighted units for clean vertical pacing
        total_units = 0.0
        for sec in sections:
            if sec.get("heading"):
                total_units += 1.0
            if sec.get("subtitle"):
                total_units += 0.72
            for r in sec.get("rows", []):
                total_units += 1.38 if r.get("sublabel") else (1.55 if r.get("kind") in ("gradient_bar", "discrete_chips") else 1.0)
        avail_h = max(40.0, H - cur_y - pad)
        unit_h = min(40.0, avail_h / max(1.0, total_units))
        ic_w = min(68.0, W * 0.16)
        x_txt = pad + ic_w + 16.0
        fs_lbl = min(19.0, max(12.5, unit_h * 0.56))
        fs_sub = min(15.5, max(10.5, unit_h * 0.44))

        for sec in sections:
            if sec.get("heading"):
                cur_y += unit_h * 0.78
                parts.append(f'<text x="{pad:.1f}" y="{cur_y:.1f}" font-family="{serif}" font-size="{fs_lbl * 1.08:.1f}" font-weight="700" fill="{t_col}">{_html.escape(str(sec["heading"]))}</text>')
                cur_y += unit_h * 0.22
            if sec.get("subtitle"):
                cur_y += unit_h * 0.55
                parts.append(f'<text x="{pad:.1f}" y="{cur_y:.1f}" font-family="{serif}" font-size="{fs_sub:.1f}" font-style="italic" fill="{mut_col}">{_html.escape(str(sec["subtitle"]))}</text>')
                cur_y += unit_h * 0.17
            for r in sec.get("rows", []):
                rk = str(r.get("kind", "line")).strip().lower()
                col = QColor(r.get("color", "#1f2937")).name()
                col2 = QColor(r.get("color2", "#ffffff")).name()
                lbl = _html.escape(str(r.get("label", "")))
                sub = _html.escape(str(r.get("sublabel", "")))
                rh = unit_h * (1.38 if sub else (1.55 if rk in ("gradient_bar", "discrete_chips") else 1.0))
                cy_r = cur_y + rh * 0.44
                mx_i = pad + ic_w * 0.5
                if rk == "dot_pair":
                    parts.append(f'<circle cx="{pad + ic_w * 0.28:.1f}" cy="{cy_r:.1f}" r="3.6" fill="{col}"/>')
                    parts.append(f'<circle cx="{pad + ic_w * 0.68:.1f}" cy="{cy_r:.1f}" r="7.5" fill="{col}"/>')
                elif rk == "ring_pair":
                    parts.append(f'<circle cx="{pad + ic_w * 0.28:.1f}" cy="{cy_r:.1f}" r="4.8" fill="none" stroke="{col}" stroke-width="1.8"/>')
                    parts.append(f'<circle cx="{pad + ic_w * 0.68:.1f}" cy="{cy_r:.1f}" r="7.5" fill="none" stroke="{col}" stroke-width="1.8"/>')
                elif rk == "glow_dot":
                    parts.append(f'<circle cx="{mx_i:.1f}" cy="{cy_r:.1f}" r="11.0" fill="{col}" fill-opacity="0.28"/>')
                    parts.append(f'<circle cx="{mx_i:.1f}" cy="{cy_r:.1f}" r="4.2" fill="{col2 if r.get("color2") else col}"/>')
                elif rk == "tail_dot":
                    parts.append(f'<line x1="{pad + 10:.1f}" y1="{cy_r - 8:.1f}" x2="{mx_i + 8:.1f}" y2="{cy_r + 6:.1f}" stroke="{col}" stroke-width="1.6"/>')
                    parts.append(f'<circle cx="{mx_i + 8:.1f}" cy="{cy_r + 6:.1f}" r="5.5" fill="{col if not r.get("hollow") else "none"}" stroke="{col}" stroke-width="1.6"/>')
                elif rk == "arrow":
                    parts.append(f'<line x1="{pad + 4:.1f}" y1="{cy_r:.1f}" x2="{pad + ic_w - 8:.1f}" y2="{cy_r:.1f}" stroke="{col}" stroke-width="3.0"/>')
                    parts.append(f'<polygon points="{pad + ic_w:.1f},{cy_r:.1f} {pad + ic_w - 13:.1f},{cy_r - 6:.1f} {pad + ic_w - 13:.1f},{cy_r + 6:.1f}" fill="{col}"/>')
                elif rk == "ring_density":
                    for rr, st_d in ((10.5, "3,2"), (6.8, "none"), (3.2, "none")):
                        parts.append(f'<circle cx="{mx_i:.1f}" cy="{cy_r:.1f}" r="{rr:.1f}" fill="none" stroke="{col}" stroke-width="1.4" stroke-dasharray="{st_d}"/>')
                elif rk == "monolith":
                    parts.append(f'<rect x="{mx_i - 5:.1f}" y="{cy_r - 9:.1f}" width="10" height="18" fill="{col}"/>')
                    parts.append(f'<polygon points="{mx_i - 5:.1f},{cy_r - 9:.1f} {mx_i + 5:.1f},{cy_r - 9:.1f} {mx_i + 8:.1f},{cy_r - 12:.1f} {mx_i - 2:.1f},{cy_r - 12:.1f}" fill="{col}" fill-opacity="0.72"/>')
                elif rk == "waves":
                    parts.append(f'<path d="M {pad + 2:.1f},{cy_r - 3:.1f} Q {pad + ic_w * 0.28:.1f},{cy_r - 8:.1f} {mx_i:.1f},{cy_r - 3:.1f} T {pad + ic_w - 2:.1f},{cy_r - 3:.1f}" fill="none" stroke="{col}" stroke-width="1.8"/>')
                    parts.append(f'<path d="M {pad + 2:.1f},{cy_r + 4:.1f} Q {pad + ic_w * 0.28:.1f},{cy_r - 1:.1f} {mx_i:.1f},{cy_r + 4:.1f} T {pad + ic_w - 2:.1f},{cy_r + 4:.1f}" fill="none" stroke="{col2 if r.get("color2") else col}" stroke-width="1.5"/>')
                elif rk == "dashed":
                    parts.append(f'<line x1="{pad + 2:.1f}" y1="{cy_r:.1f}" x2="{pad + ic_w:.1f}" y2="{cy_r:.1f}" stroke="{col}" stroke-width="2.4" stroke-dasharray="8,5"/>')
                elif rk == "thick_line":
                    parts.append(f'<line x1="{pad + 2:.1f}" y1="{cy_r:.1f}" x2="{pad + ic_w:.1f}" y2="{cy_r:.1f}" stroke="{col}" stroke-width="4.6" stroke-linecap="round"/>')
                elif rk == "square":
                    parts.append(f'<rect x="{mx_i - 8:.1f}" y="{cy_r - 8:.1f}" width="16" height="16" rx="1.5" fill="{col}" stroke="{mut_col}" stroke-width="0.6" stroke-opacity="0.4"/>')
                elif rk == "circle":
                    parts.append(f'<circle cx="{mx_i:.1f}" cy="{cy_r:.1f}" r="7.5" fill="{col}" stroke="#ffffff" stroke-width="1.2"/>')
                elif rk == "gradient_bar":
                    gid = f"elg_{int(cur_y)}"
                    stops = r.get("stops", [{"color": col}, {"color": col2}])
                    parts.append(f'<defs><linearGradient id="{gid}" x1="0%" y1="0%" x2="100%" y2="0%">')
                    for si, st in enumerate(stops):
                        pct = 100.0 * si / max(1, len(stops) - 1)
                        parts.append(f'<stop offset="{pct:.1f}%" stop-color="{QColor(st["color"]).name()}"/>')
                    parts.append('</linearGradient></defs>')
                    bw_g = W - pad * 2
                    parts.append(f'<rect x="{pad:.1f}" y="{cur_y + 4:.1f}" width="{bw_g:.1f}" height="14" rx="2" fill="url(#{gid})" stroke="{mut_col}" stroke-width="0.7" stroke-opacity="0.45"/>')
                    lbls = r.get("labels", [])
                    for li, lv in enumerate(lbls):
                        lx_v = pad + bw_g * (li / max(1, len(lbls) - 1))
                        anch = "start" if li == 0 else ("end" if li == len(lbls) - 1 else "middle")
                        parts.append(f'<text x="{lx_v:.1f}" y="{cur_y + 34:.1f}" text-anchor="{anch}" font-family="{font}" font-size="{fs_sub:.1f}" fill="{mut_col}">{_html.escape(str(lv))}</text>')
                    cur_y += rh
                    continue
                elif rk == "discrete_chips":
                    chips = r.get("chips", [])
                    nc = max(1, len(chips))
                    cw_c = (W - pad * 2) / nc
                    for ci, ch in enumerate(chips):
                        parts.append(f'<rect x="{pad + ci * cw_c + 1:.1f}" y="{cur_y + 4:.1f}" width="{cw_c - 2:.1f}" height="14" rx="1" fill="{QColor(ch["color"]).name()}" stroke="#ffffff" stroke-width="0.8"/>')
                        if ch.get("label"):
                            parts.append(f'<text x="{pad + (ci + 0.5) * cw_c:.1f}" y="{cur_y + 33:.1f}" text-anchor="middle" font-family="{font}" font-size="{fs_sub * 0.92:.1f}" fill="{mut_col}">{_html.escape(str(ch["label"]))}</text>')
                    cur_y += rh
                    continue
                else:
                    parts.append(f'<line x1="{pad + 2:.1f}" y1="{cy_r:.1f}" x2="{pad + ic_w:.1f}" y2="{cy_r:.1f}" stroke="{col}" stroke-width="2.4"/>')
                if lbl:
                    parts.append(f'<text x="{x_txt:.1f}" y="{cy_r + fs_lbl * 0.25 if not sub else cy_r - 2:.1f}" font-family="{font}" font-size="{fs_lbl:.1f}" font-weight="600" fill="{txt_col}">{lbl}</text>')
                if sub:
                    parts.append(f'<text x="{x_txt:.1f}" y="{cy_r + fs_sub * 1.15:.1f}" font-family="{font}" font-size="{fs_sub:.1f}" fill="{mut_col}">{sub}</text>')
                cur_y += rh
        parts.append("</svg>")
        return "".join(parts)

    if pk == "stratigraphic_column":
        eras = list(p.get("eras", []))
        title = p.get("title", "EXPLANATION")
        t_col = QColor(p.get("text_color", "#2e261f")).name()
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
        if p.get("background"):
            parts.append(f'<rect x="1" y="1" width="{W - 2:.1f}" height="{H - 2:.1f}" fill="{QColor(p["background"]).name()}" fill-opacity="{float(p.get("background_opacity", 0.9)):.2f}" stroke="{t_col}" stroke-width="1.2" stroke-opacity="0.45"/>')
        parts.append(f'<text x="{W * 0.5:.1f}" y="24" text-anchor="middle" font-family="{serif}" font-size="18" font-weight="700" letter-spacing="1.6" fill="{t_col}">{_html.escape(title)}</text>')
        n_cols = max(1, min(2, int(p.get("columns", 1))))
        per_col = max(1, int(math.ceil(len(eras) / float(n_cols))))
        cw = (W - 24.0) / n_cols
        rh = min(44.0, (H - 46.0) / per_col)
        for i, er in enumerate(eras):
            ci_e = i // per_col
            ri_e = i % per_col
            ex = 12.0 + ci_e * cw
            ey = 38.0 + ri_e * rh
            parts.append(f'<rect x="{ex:.1f}" y="{ey + 3:.1f}" width="32" height="{rh - 8:.1f}" fill="{QColor(er.get("color", "#c9b57e")).name()}" stroke="{t_col}" stroke-width="1.0"/>')
            parts.append(f'<text x="{ex + 40:.1f}" y="{ey + rh * 0.44:.1f}" font-family="{serif}" font-size="{min(15.5, rh * 0.36):.1f}" font-weight="700" fill="{t_col}">{_html.escape(str(er.get("name", "")))}</text>')
            if er.get("sub"):
                parts.append(f'<text x="{ex + 40:.1f}" y="{ey + rh * 0.78:.1f}" font-family="{font}" font-size="{min(12.5, rh * 0.28):.1f}" fill="#5c5347">{_html.escape(str(er["sub"]))}</text>')
        parts.append("</svg>")
        return "".join(parts)

    if pk == "scale_bar_editorial":
        ink = QColor(p.get("color", "#2a2622")).name()
        mut = QColor(p.get("muted_color", "#5c564e")).name()
        labels = list(p.get("labels", ["0", "500", "1,000 km"]))
        sub = str(p.get("subtitle", ""))
        bw = W * (0.72 if p.get("north_arrow") else 0.88)
        x0 = 12.0
        y_line = 34.0
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">']
        parts.append(f'<line x1="{x0:.1f}" y1="{y_line:.1f}" x2="{x0 + bw:.1f}" y2="{y_line:.1f}" stroke="{ink}" stroke-width="2.0"/>')
        nt = max(2, len(labels))
        for i, lb in enumerate(labels):
            tx = x0 + bw * (i / float(nt - 1))
            parts.append(f'<line x1="{tx:.1f}" y1="{y_line - 8:.1f}" x2="{tx:.1f}" y2="{y_line + 4:.1f}" stroke="{ink}" stroke-width="1.8"/>')
            anch = "start" if i == 0 else ("end" if i == nt - 1 else "middle")
            parts.append(f'<text x="{tx:.1f}" y="{y_line - 13:.1f}" text-anchor="{anch}" font-family="{font}" font-size="16" fill="{ink}">{_html.escape(str(lb))}</text>')
        if sub:
            parts.append(f'<text x="{x0 + bw * 0.5:.1f}" y="{y_line + 20:.1f}" text-anchor="middle" font-family="{serif}" font-size="14" font-style="italic" fill="{mut}">{_html.escape(sub)}</text>')
        if p.get("north_arrow"):
            nx, ny = W - 28.0, H * 0.45
            hd = float(p.get("heading", 0.0))
            parts.append(f'<g transform="translate({nx:.1f},{ny:.1f}) rotate({-hd:.1f})">')
            parts.append(f'<line x1="0" y1="22" x2="0" y2="-18" stroke="{ink}" stroke-width="2.0"/>')
            parts.append(f'<polygon points="0,-24 -5,-10 0,-13 5,-10" fill="{ink}"/>')
            parts.append(f'<text x="0" y="38" text-anchor="middle" font-family="{serif}" font-size="16" font-weight="700" fill="{ink}">N</text></g>')
        parts.append("</svg>")
        return "".join(parts)

    if pk == "archival_crest":
        ink = QColor(p.get("color", "#4b4135")).name()
        t_top = _html.escape(str(p.get("top_text", "SURVEY ARCHIVE")))
        t_mid = _html.escape(str(p.get("mid_text", "1916")))
        cx, cy, r = W * 0.5, H * 0.5, min(W, H) * 0.43
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.1f}" height="{H:.1f}">'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="{ink}" stroke-width="2.4" stroke-opacity="0.72"/>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r * 0.84:.1f}" fill="none" stroke="{ink}" stroke-width="1.2" stroke-opacity="0.65"/>'
            f'<polygon points="{cx:.1f},{cy - r * 0.62:.1f} {cx + 6:.1f},{cy:.1f} {cx:.1f},{cy + r * 0.62:.1f} {cx - 6:.1f},{cy:.1f}" fill="{ink}" fill-opacity="0.18"/>'
            f'<text x="{cx:.1f}" y="{cy - r * 0.16:.1f}" text-anchor="middle" font-family="{serif}" font-size="14" letter-spacing="1.6" fill="{ink}">{t_top}</text>'
            f'<text x="{cx:.1f}" y="{cy + r * 0.24:.1f}" text-anchor="middle" font-family="{serif}" font-size="28" font-weight="700" fill="{ink}">{t_mid}</text>'
            f'</svg>'
        )

    raise ValueError(f"Unknown add_layout_custom_svg preset: {preset!r}")


@tool(
    "Add custom infinite-DPI vector SVG artwork onto a print layout: either raw svg_markup or a built-in "
    "editorial preset ('key_ring_clock', 'editorial_legend_card', 'stratigraphic_column', 'scale_bar_editorial', 'archival_crest').",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "svg_markup": S("string", "optional raw <svg>...</svg> markup"),
        "preset": S("string", "'key_ring_clock' | 'editorial_legend_card' | 'stratigraphic_column' | 'scale_bar_editorial' | 'archival_crest'"),
        "params": S("object", "preset parameters dict"),
        "opacity": S("number", "0..1 opacity, default 1.0"),
        "rotation": S("number", "clockwise rotation degrees, default 0"),
        "item_id": S("string", ""),
    },
)
def add_layout_custom_svg(
    layout=None, x=0, y=0, width=50, height=30, svg_markup=None, preset=None,
    params=None, opacity=1.0, rotation=0, item_id=None, **kwargs,
):
    lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
    W = max(12.0, float(width)) * 10.0
    H = max(12.0, float(height)) * 10.0
    if svg_markup and "<svg" in str(svg_markup):
        raw_svg = str(svg_markup)
    elif preset:
        raw_svg = _render_custom_svg_preset(preset, W, H, params)
    else:
        raise ValueError("Provide either svg_markup='<svg>...</svg>' or preset='...'.")

    tag = str(preset or "raw").strip().lower()
    svg_path = _project_scratch_file(f"custom_svg_{tag}_{item_id or 'cs'}", ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(raw_svg)

    pic = QgsLayoutItemPicture(lay)
    pic.setPicturePath(svg_path)
    pic.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    if opacity is not None and float(opacity) < 1.0:
        pic.setItemOpacity(max(0.0, min(1.0, float(opacity))))
    _place(lay, pic, x, y, width, height, item_id, rotation=float(rotation or 0))
    lay.refresh()
    return {"item_id": pic.id() or pic.uuid(), "preset": tag, "path": svg_path}


@tool(
    "Place a custom illustration, engraving, silhouette, or satellite inset image onto a print layout "
    "with optional smooth alpha background removal ('white' | 'black' | 'auto'), normalized crop_norm "
    "[x0, y0, x1, y1] (great for slicing multi-tile strips), rounded corners, frame, and centered caption.",
    {
        "layout": S("string", ""),
        "x": S("number", "mm"), "y": S("number", "mm"),
        "width": S("number", "mm"), "height": S("number", "mm"),
        "image_path": S("string", "absolute path to PNG/JPG/WebP illustration"),
        "remove_bg": S("string", "'none' | 'white' | 'black' | 'auto', default 'none'"),
        "bg_threshold": S("number", "luminance cutoff (default 240 for white, 20 for black)"),
        "feather": S("boolean", "smooth soft alpha ramp on edges, default true"),
        "opacity": S("number", "0..1 opacity, default 1.0"),
        "rotation": S("number", "clockwise rotation degrees, default 0"),
        "crop_norm": S("array", "optional [x0, y0, x1, y1] normalized 0..1 crop rectangle", items={"type": "number"}),
        "corner_radius_px": S("integer", "optional rounded corner radius in pixels"),
        "frame_color": S("string", "optional frame stroke colour"),
        "frame_width": S("number", "optional frame width mm, default 0.25"),
        "caption": S("string", "optional centered caption cleanly beneath image"),
        "caption_color": S("string", "caption text colour, default '#334155'"),
        "caption_italic": S("boolean", "italic caption, default false"),
        "caption_size": S("number", "caption font pt, default 6.0"),
        "item_id": S("string", ""),
    },
)
def add_layout_illustration(
    layout=None, x=0, y=0, width=40, height=40, image_path="",
    remove_bg="none", bg_threshold=None, feather=True, opacity=1.0,
    rotation=0, crop_norm=None, corner_radius_px=0,
    frame_color=None, frame_width=0.25,
    caption=None, caption_color="#334155", caption_italic=False, caption_size=6.0,
    item_id=None, **kwargs,
):
    import numpy as np
    from PIL import Image, ImageDraw

    if not image_path or not os.path.isfile(image_path):
        raise ValueError(f"Illustration file not found: {image_path!r}")
    im = Image.open(image_path).convert("RGBA")
    if crop_norm and len(crop_norm) == 4:
        w_im, h_im = im.size
        c0 = max(0, min(w_im - 1, int(round(float(crop_norm[0]) * w_im))))
        r0 = max(0, min(h_im - 1, int(round(float(crop_norm[1]) * h_im))))
        c1 = max(c0 + 1, min(w_im, int(round(float(crop_norm[2]) * w_im))))
        r1 = max(r0 + 1, min(h_im, int(round(float(crop_norm[3]) * h_im))))
        im = im.crop((c0, r0, c1, r1))

    arr = np.asarray(im, dtype=np.float32).copy()
    rgb = arr[:, :, :3]
    lum = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    sat = np.max(rgb, axis=2) - np.min(rgb, axis=2)

    rb = str(remove_bg or "none").strip().lower()
    if rb == "auto":
        corners = np.concatenate([
            lum[:8, :8].ravel(), lum[:8, -8:].ravel(),
            lum[-8:, :8].ravel(), lum[-8:, -8:].ravel(),
        ])
        cm = float(np.median(corners))
        rb = "white" if cm > 210.0 else ("black" if cm < 45.0 else "none")

    if rb == "white":
        thr = float(bg_threshold if bg_threshold is not None else 240.0)
        if feather:
            span = 62.0
            a_lum = np.clip((thr - lum) / span, 0.0, 1.0)
            a_sat = np.clip((sat - 16.0) / 36.0, 0.0, 1.0)
            alpha = np.maximum(a_lum, a_sat) * 255.0
            alpha = np.where((lum >= thr + 4.0) & (sat < 14.0), 0.0, alpha)
        else:
            alpha = np.where((lum >= thr) & (sat < 28.0), 0.0, 255.0)
        arr[:, :, 3] = np.minimum(arr[:, :, 3], alpha)
    elif rb == "black":
        thr = float(bg_threshold if bg_threshold is not None else 20.0)
        if feather:
            alpha = np.clip((lum - thr) / 68.0, 0.0, 1.0) * 255.0
        else:
            alpha = np.where(lum <= thr, 0.0, 255.0)
        arr[:, :, 3] = np.minimum(arr[:, :, 3], alpha)

    out_im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGBA")
    cr = int(corner_radius_px or 0)
    if cr > 0:
        mask = Image.new("L", out_im.size, 0)
        md = ImageDraw.Draw(mask)
        md.rounded_rectangle((0, 0, out_im.size[0] - 1, out_im.size[1] - 1), radius=cr, fill=255)
        alpha_cur = np.minimum(np.asarray(out_im.split()[3]), np.asarray(mask))
        out_im.putalpha(Image.fromarray(alpha_cur, mode="L"))

    out_png = _project_scratch_file(f"illust_{item_id or 'art'}", ".png")
    out_im.save(out_png, "PNG")

    placed = add_layout_picture(
        layout=layout, x=x, y=y, width=width, height=height, path=out_png,
        item_id=item_id, fit="zoom", frame_color=frame_color, opacity=opacity, rotation=rotation,
    )
    if frame_color and float(frame_width or 0) > 0:
        lay = _lay(layout or kwargs.get("layout_name") or kwargs.get("name"))
        it = _find(lay, placed["item_id"])
        it.setFrameStrokeWidth(QgsLayoutMeasurement(float(frame_width), MM))

    if caption:
        add_layout_text(
            layout=layout, x=float(x) - 2.0, y=float(y) + float(height) + 1.0,
            width=float(width) + 4.0, height=max(6.0, float(caption_size or 6.0) * 1.4),
            text=str(caption), size=float(caption_size or 6.0),
            color=caption_color, italic=bool(caption_italic), align="center",
            font="DejaVu Serif" if caption_italic else "DejaVu Sans",
            item_id=f"{placed['item_id']}_cap" if item_id else None,
        )
    return {"item_id": placed["item_id"], "path": out_png, "remove_bg": rb}





