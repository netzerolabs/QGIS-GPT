"""Headless smoke test: tools + TCP server + stdio MCP bridge round trip."""
import glob, json, os, stat, subprocess, sys, tempfile, threading
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from qgis.core import QgsApplication, QgsProject
from qgis.gui import QgsMapCanvas, QgsLayerTreeView
from qgis.PyQt.QtCore import QEventLoop, QTimer

app = QgsApplication([], True); app.initQgis()

def _find_qgis_plugins_path():
    cands = []
    pkg_data = QgsApplication.pkgDataPath()
    if pkg_data:
        cands.append(os.path.join(pkg_data, "python", "plugins"))
    osgeo_root = os.environ.get("OSGEO4W_ROOT")
    if osgeo_root:
        cands.extend(glob.glob(os.path.join(osgeo_root, "apps", "qgis*", "python", "plugins")))
    cands.extend([
        "/usr/share/qgis/python/plugins",
        "/usr/local/share/qgis/python/plugins",
        "/Applications/QGIS.app/Contents/Resources/python/plugins",
    ])
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "processing")) and c not in sys.path:
            return c
    return None

_proc_plug = _find_qgis_plugins_path()
if _proc_plug:
    sys.path.append(_proc_plug)
import processing
from processing.core.Processing import Processing; Processing.initialize()

class Iface:
    def __init__(s):
        s.c = QgsMapCanvas(); s.v = QgsLayerTreeView()
        from qgis.core import QgsLayerTreeModel
        s.m = QgsLayerTreeModel(QgsProject.instance().layerTreeRoot(), s.v)
        s.v.setModel(s.m)
        from qgis.gui import QgsLayerTreeMapCanvasBridge
        s.b = QgsLayerTreeMapCanvasBridge(QgsProject.instance().layerTreeRoot(), s.c)
    def mapCanvas(s): return s.c
    def layerTreeView(s): return s.v
import qgis.utils; qgis.utils.iface = Iface()

from qgis_copilot import tools, sessions
from qgis_copilot.server import ToolServer
out = os.path.join(tempfile.gettempdir(), f"qgis_ai_test_{os.getpid()}")
os.makedirs(out, exist_ok=True)
os.environ["QGIS_AI_OUTPUT_DIR"] = out
gj = os.path.join(out, "pts.geojson")
with open(gj, "w") as f:
    json.dump({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": f"K{i}", "pop": i * 1000, "cls": "ab"[i % 2]},
         "geometry": {"type": "Point", "coordinates": [106.8 + i * 0.05, -6.2 + (i % 3) * 0.05]}} for i in range(8)]}, f)

T = tools.call
p_state = T("new_project", {"crs": "EPSG:4326", "name": "smoke_proj"})
assert p_state["crs"] == "EPSG:4326", f"Expected EPSG:4326, got {p_state['crs']}"
assert p_state["project_dir"] and p_state["project_dir"].startswith(out), f"Expected project_dir under {out}, got {p_state}"
assert os.path.isdir(p_state["scratch_dir"]) and p_state["scratch_dir"].startswith(p_state["project_dir"])
assert os.path.isdir(p_state["ai_dir"]) and p_state["ai_dir"].startswith(p_state["project_dir"])
assert os.path.isfile(p_state["project_file"]) and p_state["project_file"].startswith(p_state["project_dir"])
_sm = sessions.SessionManager()
assert _sm.get_project_dir() == p_state["ai_dir"], f"Expected AI dir {p_state['ai_dir']}, got {_sm.get_project_dir()}"

v_info = T("add_vector_layer", {"path": gj, "name": "titik"})
assert v_info["features"] == 8, f"Expected 8 features, got {v_info['features']}"

r = T("run_processing", {"algorithm": "native:buffer", "params": {"INPUT": "titik", "DISTANCE": 0.02}, "output_name": "buffer"})
new_names = [l["name"] for l in r["new_layers"]]
print("buffer new layers:", new_names)
assert "buffer" in new_names, f"Expected 'buffer' layer, got {new_names}"
assert r["new_layers"][0]["source"].startswith(p_state["scratch_dir"]), f"Expected persistent scratch file under {p_state['scratch_dir']}, got {r['new_layers'][0]}"
assert r["new_layers"][0]["source"].endswith(".gpkg"), f"Expected .gpkg file (no memory layer), got {r['new_layers'][0]}"

calc_res = T("calculate_field", {"layer": "buffer", "field": "dens", "expression": "\"pop\" / ($area*1e4)"})
assert calc_res["updated"] == 8, f"Expected 8 updated features, got {calc_res['updated']}"

f_stats = T("field_stats", {"layer": "buffer", "field": "dens"})
assert f_stats["count"] == 8, f"Expected 8 counted items, got {f_stats}"
assert f_stats["min"] >= 0, f"Expected non-negative dens, got {f_stats}"

desc = T("describe_layer", {"layer": "titik"})
assert desc["valid"] is True, f"Layer 'titik' not valid: {desc}"
assert desc["feature_count"] == 8, f"Expected 8 features in describe_layer, got {desc['feature_count']}"

# Test digitize_features
c_layer = T("create_vector_layer", {"layer_name": "poly_test", "geometry_type": "Polygon", "fields": [{"name": "tag", "type": "string"}]})
assert c_layer["name"] == "poly_test", f"Failed to create vector layer: {c_layer}"
d_res = T("digitize_features", {"layer": "poly_test", "features": [{"geometry": [[106.8, -6.2], [106.9, -6.2], [106.9, -6.1], [106.8, -6.2]], "attributes": {"tag": "zone_a"}}]})
assert d_res["features_added"] == 1, f"Expected 1 feature added, got {d_res}"

# Test sampling grid generation & labeling
grid_res = T("create_sampling_grid", {"layer_name": "grid_test", "extent_layer": "buffer", "cell_size": 0.05, "grid_type": "square"})
assert grid_res["cell_count"] > 0, f"Expected grid cells, got {grid_res}"
print("sampling grid created, cell count:", grid_res["cell_count"])

lbl_res = T("label_grid_cells", {
    "layer": "grid_test",
    "labels": [
        {"grid_id": 1, "class": "Vegetation", "confidence": 0.95, "notes": "Tree canopy"},
        {"grid_id": 2, "class": "Water Body", "confidence": 0.98, "notes": "Reservoir"}
    ],
    "auto_style": True
})
assert lbl_res["cells_updated"] >= 1, f"Expected updated cells, got {lbl_res}"
print("labeled grid cells:", lbl_res["cells_updated"])

grad_res = T("style_graduated", {"layer": "buffer", "field": "dens", "classes": 4})
assert len(grad_res["ranges"]) >= 2, f"Expected >= 2 ranges, got {grad_res['ranges']}"
print(grad_res["ranges"][:2])

T("style_categorized", {"layer": "titik", "field": "cls"})
T("set_labels", {"layer": "titik", "field": "name", "placement": "around_point"})
z_res = T("zoom_to", {"layer": "buffer"})
assert len(z_res["extent"]) == 4, f"Invalid zoom extent: {z_res}"

snap = T("snapshot_canvas", {})
assert len(snap["__image__"]) > 500, f"Snapshot too small: {len(snap['__image__'])}"
print("snapshot bytes:", len(snap["__image__"]))

lay_res = T("create_layout", {"name": "Peta", "title": "Uji Peta", "subtitle": "sub", "credits": "Sumber: test", "grid": True})
assert lay_res["layout"] == "Peta", f"Layout creation failed: {lay_res}"
print(lay_res)

exp_pdf = T("export_layout", {"name": "Peta", "path": out + "/peta.pdf", "dpi": 100})
assert exp_pdf.get("success") or exp_pdf.get("code") == 0, f"PDF export failed: {exp_pdf}"
print(exp_pdf)

exp_png = T("export_layout", {"name": "Peta", "path": out + "/peta.png", "dpi": 100, "preview": True})
assert "__image__" in exp_png, f"Missing preview image in export_layout: {exp_png}"
print("png preview:", "__image__" in exp_png)

# Test error handling
try:
    T("describe_layer", {"layer": "layer_that_does_not_exist"})
    raise AssertionError("Should have raised ValueError for non-existent layer")
except ValueError:
    pass

try:
    T("set_project_crs", {"crs": "NOT_A_VALID_CRS"})
    raise AssertionError("Should have raised ValueError for invalid CRS")
except ValueError:
    pass

print("tools:", len(tools.TOOLS))
assert len(tools.TOOLS) >= 50, f"Expected at least 50 tools, got {len(tools.TOOLS)}"

# server + bridge round trip
srv = ToolServer(); srv.start()
bridge = os.path.join(os.path.dirname(tools.__file__), "mcp_bridge.py")
msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_project_state", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "exec_pyqgis", "arguments": {"code": "1"}}}]
res = {}
def run():
    p = subprocess.run([sys.executable, bridge], input="\n".join(map(json.dumps, msgs)) + "\n", capture_output=True, text=True)
    res["out"] = p.stdout; res["err"] = p.stderr
th = threading.Thread(target=run); th.start()
loop = QEventLoop()
t = QTimer(); t.timeout.connect(lambda: (not th.is_alive()) and loop.quit()); t.start(50)
loop.exec()
received_ids = []
for line in res["out"].splitlines():
    m = json.loads(line)
    r = m.get("result", m)
    received_ids.append(m.get("id"))
    print("bridge", m["id"], (str(len(r["tools"])) + " tools") if "tools" in r else json.dumps(r)[:160])
assert 1 in received_ids, "Missing init response from bridge"
assert 2 in received_ids, "Missing tools/list response from bridge"
assert 3 in received_ids, "Missing tools/call response from bridge"
assert 4 in received_ids, "Missing exec_pyqgis response from bridge"
print(res["err"][-500:])
srv.stop()

# Expanded audit checks: LOGGER, layout_tools QgsLineSymbol, schemas, avoid_overlap, helmert RMSE, skills & dock summaries
tools.LOGGER.debug("smoke test logger debug")
tools.LOGGER.info("smoke test logger info")
tools.LOGGER.warning("smoke test logger warning")

from qgis_copilot import layout_tools, skills, dock
assert hasattr(layout_tools, "QgsLineSymbol"), "QgsLineSymbol missing in layout_tools"

# Verify updated tool schemas
assert "avoid_overlap" in tools.TOOLS["digitize_features"]["inputSchema"]["properties"]
assert "snap_tolerance" in tools.TOOLS["digitize_features"]["inputSchema"]["properties"]
assert "show_labels" in tools.TOOLS["create_sampling_grid"]["inputSchema"]["properties"]
assert "opacity" in tools.TOOLS["style_categorized"]["inputSchema"]["properties"]
assert "color_map" in tools.TOOLS["style_categorized"]["inputSchema"]["properties"]

# Verify avoid_overlap & snap_tolerance in digitize_features
ov_res = T("digitize_features", {
    "layer": "poly_test",
    "features": [{"geometry": [[106.85, -6.2], [106.95, -6.2], [106.95, -6.1], [106.85, -6.2]], "attributes": {"tag": "zone_b"}}],
    "avoid_overlap": True,
    "snap_tolerance": 0.005,
})
assert ov_res["features_added"] == 1 and ov_res["total_features"] == 2, f"Unexpected overlap digitize result: {ov_res}"

# Verify helmert transform + RMSE diagnostics on a synthetic raster
from osgeo import gdal as _gdal
synth_img = os.path.join(out, "synth_scan.tif")
drv = _gdal.GetDriverByName("GTiff")
sds = drv.Create(synth_img, 100, 100, 1, _gdal.GDT_Byte)
sds.GetRasterBand(1).Fill(128)
sds = None
georef_out = os.path.join(out, "synth_georef.tif")
gres = T("georeference_raster", {
    "image_path": synth_img,
    "output_path": georef_out,
    "gcps": [[0, 0, 106.8, -6.1], [100, 100, 106.9, -6.2]],
    "transform": "helmert",
    "crs": "EPSG:4326",
    "load_to_canvas": True,
})
assert gres["gcp_count"] == 2 and "rmse_pixels" in gres and len(gres["gcp_residuals"]) == 2, f"Helmert RMSE check failed: {gres}"
assert gres["rmse_pixels"] < 0.01, f"Expected near-zero Helmert 2-GCP residual, got {gres['rmse_pixels']}"
_r_desc = T("describe_layer", {"layer": "synth_georef"})
assert _r_desc["band_count"] == 1 and _r_desc["bands"][0]["min"] == 128.0, _r_desc
_r_style = T("style_raster", {"layer": "synth_georef", "ramp": "Viridis", "classes": 4})
assert _r_style["max"] > _r_style["min"], _r_style

# Verify skills registry, keywords_id, vague request, and disabled persistence
reg = skills.REGISTRY
assert "raster-interpretation-and-grid-labeling" in reg.skills, "Missing raster-interpretation-and-grid-labeling skill"
assert "layout-data-preparation" in reg.skills, "Missing layout-data-preparation skill"
assert "raster-interpretation-and-grid-labeling" in reg.extra.get("keywords", {}), "Missing keywords_id entry for raster-interpretation-and-grid-labeling"
assert not reg.is_vague_request("klasifikasi grid tutupan lahan dari citra ini", layer_names=["synth_georef"]), "Prompt with loaded layers should not be vague"
assert not reg.is_vague_request("digitasi batas zonasi dari file scan_peta.png"), "Prompt with image attachment should not be vague"
sel_grid = reg.select("buat sampling fishnet grid labeling untuk interpretasi citra", layer_names=["synth_georef"])
grid_names = [s.name for s in sel_grid["full"] + sel_grid["hint"]]
assert "raster-interpretation-and-grid-labeling" in grid_names, f"Expected grid labeling skill, got {grid_names}"

# Verify summarize_tool_result formatting
assert "RMSE=" in dock.summarize_tool_result("georeference_raster", gres)
assert "Digitized +1 features" in dock.summarize_tool_result("digitize_features", ov_res)
assert "cells generated" in dock.summarize_tool_result("create_sampling_grid", grid_res) or "Sampling grid" in dock.summarize_tool_result("create_sampling_grid", grid_res)

# --- Phase 2: performance, memory bounds, new skills, & auto skill selection ---
from qgis_copilot import sessions, prompts

# 1. Streaming Welford vector stats + NoGeometry/chunked calculate_field
d_titik = T("describe_layer", {"layer": "titik"})
assert d_titik["scanned"] == 8 and d_titik["invalid_geometries_sampled"] == 0 and d_titik["invalid_geometries_checked"] == 8, d_titik
pop_stat = next(fs for fs in d_titik["fields"] if fs["name"] == "pop")
assert pop_stat["min"] == 0.0 and pop_stat["max"] == 7000.0 and pop_stat["mean"] == 3500.0 and pop_stat["sum"] == 28000.0, pop_stat
calc_attr = T("calculate_field", {"layer": "titik", "field": "pop2", "expression": '"pop" * 2', "field_type": "double"})
assert calc_attr["updated"] == 8 and calc_attr["eval_error"] is None, calc_attr
calc_geom = T("calculate_field", {"layer": "poly_test", "field": "poly_area", "expression": "$area", "field_type": "double"})
assert calc_geom["updated"] == 2 and calc_geom["eval_error"] is None, calc_geom

# 2. Compact tool args, checkpoint eviction cap, manifest trimming, tail reader, prompt cache
comp = sessions._compact_tool_args({"big": "x" * 1000, "arr": list(range(30)), "__image__": "abc"})
assert "...(+" in comp["big"] and len(comp["arr"]) == 13 and comp["__image__"] == "<base64:3 chars>", comp

chk_sess = sessions.Session(name="Test")
chk_sess.add_user_message("hello", "<div>raw_card</div>")
evicted_all = []
for cyc in range(1, 14):
    evicted_all.extend(chk_sess.add_checkpoint(cyc, f"checkpoint_cycle_{cyc}.qgz", prompt=f"Cycle {cyc}"))
assert len(chk_sess.checkpoints) == 10, f"Expected 10 checkpoints kept, got {len(chk_sess.checkpoints)}"
assert [c["cycle"] for c in chk_sess.checkpoints] == list(range(4, 14)), chk_sess.checkpoints
assert evicted_all == ["checkpoint_cycle_1.qgz", "checkpoint_cycle_2.qgz", "checkpoint_cycle_3.qgz"], evicted_all
assert chk_sess.to_dict(include_html=False)["messages"][0]["html"] == "", "Compact manifest must omit HTML"

tail_path = os.path.join(out, "large_transcript.jsonl")
with open(tail_path, "w", encoding="utf-8") as tf:
    for i in range(250):
        tf.write(json.dumps({"idx": i, "thinking": "pad " * 60 if i < 249 else "final_thought"}) + "\n")
tail_lines = dock._tail_lines(tail_path, max_bytes=4096, max_lines=5)
assert len(tail_lines) == 5 and json.loads(tail_lines[-1])["thinking"] == "final_thought", tail_lines

sp1 = prompts.system_prompt("3.40", out, "auto")
sp2 = prompts.system_prompt("3.40", out, "auto")
assert sp1 == sp2 and prompts._AGENT_MD_CACHE["text"] is not None

# 3. Four new custom skills registered with cached _body
new_custom_skills = (
    "urban-planning-and-zoning-rtrw",
    "multi-hazard-and-environmental-modeling",
    "hydrology-watershed-and-coastal-analysis",
    "automated-data-cleaning-and-topology-qa",
)
for sk_name in new_custom_skills:
    assert sk_name in reg.skills, f"Missing new custom skill: {sk_name}"
    assert sk_name in reg.extra.get("keywords", {}), f"Missing keywords_id entry: {sk_name}"
    assert reg.skills[sk_name]._body is not None and len(reg.skills[sk_name].body()) > 200, f"Expected cached body for {sk_name}"

# 4. Improved auto skill selection: zero pinned leakage on non-E2E tasks, deduplicated vendor skills, <= 45k budget
orig_mode = reg.mode
try:
    reg.mode = "auto"
    sel_clean = reg.select("bersihkan topologi sliver polygon dan perbaiki geometri invalid pada layer persil")
    clean_full = [s.name for s in sel_clean["full"]]
    assert not sel_clean["is_e2e"], "Topology clean utility ask should not be E2E map creation"
    assert sel_clean["pinned"] == [], f"Auto mode should not pre-load pinned skills without always=true, got {sel_clean['pinned']}"
    assert "automated-data-cleaning-and-topology-qa" in clean_full, f"Expected data-cleaning skill, got {clean_full}"
    assert "cartographic-symbology-and-styling" not in clean_full and "advanced-map-layouting" not in clean_full, clean_full
    assert "geo-data-engineering" not in clean_full, f"Expected vendor geo-data-engineering demoted to hint, got {clean_full}"

    sel_rtrw = reg.select("buat peta zonasi rtrw pola ruang dan kesesuaian sempadan sungai jakarta")
    rtrw_full = [s.name for s in sel_rtrw["full"]]
    assert sel_rtrw["is_e2e"] and len(rtrw_full) <= 4, rtrw_full
    assert "urban-planning-and-zoning-rtrw" in rtrw_full, f"Expected urban-planning skill, got {rtrw_full}"
    assert "advanced-map-layouting" in rtrw_full, f"Expected mandatory layout skill in E2E RTRW, got {rtrw_full}"
    assert sum(s.size for s in sel_rtrw["full"]) <= reg.budget_chars

    sel_haz = reg.select("buat peta kerentanan tanah longsor dan multi hazard inarisk bandung")
    haz_full = [s.name for s in sel_haz["full"]]
    assert "multi-hazard-and-environmental-modeling" in haz_full, f"Expected multi-hazard skill, got {haz_full}"

    sel_hyd = reg.select("buat peta daerah aliran sungai das dan analisis slr pesisir semarang")
    hyd_full = [s.name for s in sel_hyd["full"]]
    assert "hydrology-watershed-and-coastal-analysis" in hyd_full, f"Expected hydrology skill, got {hyd_full}"
    assert "terrain-hydrology" not in hyd_full, f"Expected vendor terrain-hydrology demoted to hint, got {hyd_full}"
finally:
    reg.mode = orig_mode

# --- Phase 3: thread/memory safety & cross-platform portability ---
from qgis_copilot import paths, runner, server

# 1. Cross-platform Python & CLI path discovery
py_exec = paths.get_python_executable()
assert py_exec and os.path.isfile(py_exec) and "windowsapps" not in os.path.normcase(py_exec), f"Bad PY: {py_exec}"
assert runner.PY == py_exec, f"Expected runner.PY == {py_exec}, got {runner.PY}"
assert isinstance(paths.get_extra_bin_paths(), list)
assert isinstance(paths.get_subprocess_kwargs(), dict)
found_py = runner.find_cli_bin("python3") or runner.find_cli_bin("python")
assert found_py, "find_cli_bin failed to locate python"

# 2. Windows-safe read-only tree removal
ro_dir = os.path.join(out, "ro_tree")
os.makedirs(ro_dir, exist_ok=True)
ro_file = os.path.join(ro_dir, "locked.pack")
with open(ro_file, "w") as rf:
    rf.write("readonly")
os.chmod(ro_file, stat.S_IREAD)
skills._rmtree_safe(ro_dir)
assert not os.path.exists(ro_dir), "_rmtree_safe failed to delete read-only directory"

# 3. Safe ModelDiscoveryThread cancellation & cleanup
mt = runner.ModelDiscoveryThread("Codex CLI")
mt.cancel()
mt.start()
assert mt.wait(3000), "Cancelled ModelDiscoveryThread did not finish cleanly"

# 4. Atomic ToolServer endpoint & re-entrancy guard
srv2 = ToolServer()
srv2.start()
assert os.path.exists(server.ENDPOINT_FILE), "Missing atomic ENDPOINT_FILE"
srv2._reading_sockets.add("dummy_sock")
srv2.buffers["dummy_sock"] = b""
srv2._on_read("dummy_sock")  # Must immediately return without error or recursion
srv2._reading_sockets.discard("dummy_sock")
srv2.buffers.pop("dummy_sock", None)
srv2.stop()
assert not os.path.exists(server.ENDPOINT_FILE), "ToolServer.stop() did not remove ENDPOINT_FILE"

# 5. New empty project with canvas freeze guard & no hardcoded bbox in Overture
T("new_project", {"crs": "EPSG:4326"})
assert len(QgsProject.instance().mapLayers()) == 0
try:
    tools.query_overture_maps(theme="places")
    raise AssertionError("Expected ValueError when Overture called on empty project without bbox")
except (ValueError, RuntimeError) as exc:
    assert "bounding box" in str(exc).lower() or "duckdb" in str(exc).lower(), f"Unexpected Overture error: {exc}"

# 6. Dynamic CLI model auto-detection & disk cache + effort flag forwarding
agy_models = runner.get_cli_models("agy (Antigravity CLI)", force_refresh=True)
agy_ids = [m_id for _, m_id in agy_models]
assert agy_models and agy_models[0][1] == "", f"Expected Default entry first, got {agy_models[:2]}"
assert any(m.startswith("gemini-4-") for m in agy_ids), f"Expected gemini-4-* in agy models: {agy_ids}"
if runner.is_bin_available("agy"):
    assert os.path.exists(paths.get_models_cache_file()), "Expected persisted models cache file"
runner._CLI_MODELS_CACHE.pop("agy (Antigravity CLI)", None)
cached_agy = runner.get_cli_models("agy (Antigravity CLI)", force_refresh=False, allow_subprocess=False)
cached_ids = [m_id for _, m_id in cached_agy]
assert any(m.startswith("gemini-4-") for m in cached_ids), f"Expected cached gemini-4-* without subprocess: {cached_ids}"
agy_argv = runner.ADAPTERS["agy (Antigravity CLI)"]["run"]("test prompt", False, True, model="gemini-4-argon-high", effort="xhigh")
assert "--model" in agy_argv and "gemini-4-argon-high" in agy_argv and "--effort" in agy_argv and "xhigh" in agy_argv, agy_argv

# 7. Dead-QGIS PID checks, fast /proc tree discovery, stale endpoint cleanup, and Overture normalization
import time as _t
from qgis_copilot import guard, mcp_bridge

assert mcp_bridge._is_pid_alive(os.getpid()) is True
assert mcp_bridge._is_pid_alive(99999999) is False
assert guard._is_pid_alive(os.getpid()) is True
assert guard._is_pid_alive(99999999) is False

_t0 = _t.monotonic()
_tree = guard._get_process_tree(os.getpid(), {os.getpid()})
_elapsed = _t.monotonic() - _t0
assert isinstance(_tree, list) and _elapsed < 0.25, f"_get_process_tree took {_elapsed:.3f}s"

_orig_ep_file = mcp_bridge.ENDPOINT_FILE
_tmp_ep = os.path.join(out, "stale_endpoint.json")
try:
    with open(_tmp_ep, "w", encoding="utf-8") as _ef:
        json.dump({"port": 12345, "token": "abc", "pid": 99999999}, _ef)
    mcp_bridge.ENDPOINT_FILE = _tmp_ep
    try:
        mcp_bridge.qgis_rpc("list_tools")
        raise AssertionError("Expected RuntimeError on stale endpoint PID")
    except RuntimeError as _exc:
        assert "stale endpoint" in str(_exc).lower(), _exc
    assert not os.path.exists(_tmp_ep), "Expected stale endpoint file to be removed"
finally:
    mcp_bridge.ENDPOINT_FILE = _orig_ep_file

# Verify query_overture_maps aliases & schema normalization + disconnect cancel handling
_captured_sql = []
_orig_duck_exec = tools._execute_duckdb_nonblocking
try:
    import duckdb as _duck_check  # noqa: F401
    def _fake_duck_exec(setup_sql, copy_sql, fetch_scalar=False):
        if fetch_scalar:
            return 5000
        _captured_sql.append(copy_sql)
        raise RuntimeError("Execution stopped by user.")
    tools._execute_duckdb_nonblocking = _fake_duck_exec
    try:
        T("query_overture_maps", {
            "theme": "water",
            "bbox": [110.335, -7.835, 110.405, -7.765],
            "layer_name": "yogyakarta_water",
            "source": "parquet",
        })
    except RuntimeError:
        pass
    try:
        T("query_overture_maps", {
            "theme": "places",
            "bbox": [110.335, -7.835, 110.405, -7.765],
            "filter_sql": "categories.primary = 'museum'",
            "layer_name": "yogyakarta_landmarks",
            "source": "parquet",
        })
    except RuntimeError:
        pass
    assert len(_captured_sql) == 2, _captured_sql
    assert "theme=base/type=water/" in _captured_sql[0], _captured_sql[0]
    assert "taxonomy.primary = 'museum'" in _captured_sql[1], _captured_sql[1]
    assert "categories.primary" not in _captured_sql[1], _captured_sql[1]
except ImportError:
    pass
finally:
    tools._execute_duckdb_nonblocking = _orig_duck_exec

# Verify dock 4-coord bbox formatting & Overture scope badge
_fmt_bbox = dock.format_in_args({"bbox": [110.355, -7.808, 110.376, -7.780], "theme": "transportation"})
assert "110.355" in _fmt_bbox and "-7.78" in _fmt_bbox, f"Truncated bbox display: {_fmt_bbox}"
assert dock.categorize_tool("query_overture_maps", {"theme": "transportation", "bbox": [110.355, -7.808, 110.376, -7.780]}) == ("Overture", "transportation (bbox)")
assert dock.categorize_tool("query_overture_maps", {"theme": "places", "filter_sql": None}) == ("Overture", "places (canvas)")

# Verify live fast PMTiles / STAC-indexed Overture queries for Malioboro (< 10s each)
T("new_project", {"crs": "EPSG:4326"})
_t_roads = _t.monotonic()
_roads_res = T("query_overture_maps", {
    "theme": "transportation",
    "bbox": [110.355, -7.808, 110.376, -7.780],
    "layer_name": "malioboro_roads",
    "limit": 500,
})
_dt_roads = _t.monotonic() - _t_roads
print(f"malioboro_roads fetched {_roads_res['features']} features in {_dt_roads:.2f}s")
assert _roads_res["features"] >= 2000 and _dt_roads < 10.0, (_roads_res, _dt_roads)

_t_bld = _t.monotonic()
_bld_res = T("query_overture_maps", {
    "theme": "buildings",
    "bbox": [110.355, -7.808, 110.376, -7.780],
    "layer_name": "malioboro_buildings",
    "limit": 500,
})
_dt_bld = _t.monotonic() - _t_bld
print(f"malioboro_buildings fetched {_bld_res['features']} features in {_dt_bld:.2f}s")
assert _bld_res["features"] >= 20000 and _dt_bld < 10.0, (_bld_res, _dt_bld)

_t_plc = _t.monotonic()
_plc_res = T("query_overture_maps", {
    "theme": "places",
    "bbox": [110.355, -7.808, 110.376, -7.780],
    "layer_name": "malioboro_places",
})
_dt_plc = _t.monotonic() - _t_plc
print(f"malioboro_places fetched {_plc_res['features']} features in {_dt_plc:.2f}s")
assert _plc_res["features"] >= 1000 and _dt_plc < 10.0, (_plc_res, _dt_plc)

_plc_cap = T("query_overture_maps", {
    "theme": "places",
    "bbox": [110.355, -7.808, 110.376, -7.780],
    "layer_name": "malioboro_places_capped",
    "limit": 150,
    "fetch_all": False,
})
assert _plc_cap["features"] == 150, _plc_cap
T("remove_layer", {"layer": "malioboro_places_capped"})

try:
    import duckdb as _duck_flt  # noqa: F401
    _t_flt = _t.monotonic()
    _flt_res = T("query_overture_maps", {
        "theme": "buildings",
        "bbox": [110.355, -7.808, 110.376, -7.780],
        "filter_sql": "height IS NOT NULL",
        "layer_name": "malioboro_tall",
        "limit": 200,
    })
    _dt_flt = _t.monotonic() - _t_flt
    print(f"malioboro_tall (filter_sql) fetched {_flt_res['features']} features in {_dt_flt:.2f}s")
    assert _flt_res["features"] >= 2000 and _dt_flt < 10.0, (_flt_res, _dt_flt)
except ImportError:
    print("malioboro_tall (filter_sql) skipped (duckdb not installed)")

# Verify DuckDB spatial pagination strips small trailing LIMIT when fetch_all=True & paginates all rows
try:
    import duckdb as _duck_pag  # noqa: F401
    _src_pt_gpkg = os.path.join(out, "pag_src.gpkg")
    from osgeo import ogr as _ogr_pag, osr as _osr_pag
    _p_drv = _ogr_pag.GetDriverByName("GPKG")
    _p_ds = _p_drv.CreateDataSource(_src_pt_gpkg)
    _p_srs = _osr_pag.SpatialReference(); _p_srs.ImportFromEPSG(4326)
    _p_lyr = _p_ds.CreateLayer("pts", _p_srs, _ogr_pag.wkbPoint)
    _p_lyr.CreateField(_ogr_pag.FieldDefn("pid", _ogr_pag.OFTInteger))
    for _pi in range(8):
        _pf = _ogr_pag.Feature(_p_lyr.GetLayerDefn())
        _pf.SetField("pid", _pi)
        _pg = _ogr_pag.Geometry(_ogr_pag.wkbPoint)
        _pg.AddPoint(110.36 + _pi * 0.001, -7.79)
        _pf.SetGeometry(_pg)
        _p_lyr.CreateFeature(_pf)
    _p_ds = None
    _src_sql = _src_pt_gpkg.replace("\\", "/").replace("'", "''")
    _duck_pag_res = T("query_duckdb_spatial", {
        "query": f"SELECT pid, geom AS geometry FROM st_read('{_src_sql}') ORDER BY pid LIMIT 3",
        "layer_name": "duckdb_paginated_pts",
        "page_size": 3,
        "fetch_all": True,
    })
    assert _duck_pag_res["features"] == 8, f"Expected all 8 paginated DuckDB features, got {_duck_pag_res}"
    T("remove_layer", {"layer": "duckdb_paginated_pts"})
    # Verify unscoped Overture S3 glob without bbox bounds fails fast instead of scanning global bucket
    _unscoped_err = False
    try:
        T("query_duckdb_spatial", {
            "query": "SELECT id, geometry FROM read_parquet('s3://overturemaps-us-west-2/release/2026-10-21.0/theme=buildings/type=building/*.parquet') LIMIT 10",
            "layer_name": "should_fail_unscoped_s3",
        })
    except Exception as _uexc:
        _unscoped_err = "Unscoped Overture S3 glob" in str(_uexc) or "bbox" in str(_uexc).lower()
    assert _unscoped_err, "Expected unscoped Overture S3 glob without bbox bounds to fail fast"
    # Verify spatial bbox threshold & chunking helper
    _c_small = tools._iter_spatial_bbox_chunks(110.36, -7.80, 110.38, -7.78, "buildings")
    assert len(_c_small) == 1, f"Expected 1 chunk for small buildings bbox, got {len(_c_small)}"
    _c_med = tools._iter_spatial_bbox_chunks(110.30, -7.85, 110.40, -7.75, "buildings")
    assert len(_c_med) == 9, f"Expected 3x3=9 spatial chunks for 0.10x0.10 deg buildings bbox, got {len(_c_med)}"
    _c_too_big = False
    try:
        tools._iter_spatial_bbox_chunks(105.0, -9.0, 115.0, -5.0, "buildings")
    except ValueError:
        _c_too_big = True
    assert _c_too_big, "Expected oversized buildings bbox to raise ValueError"
except ImportError:
    pass

# Verify add_vector_layer pagination across ArcGIS REST & OGC WFS remote endpoints
_orig_fetch_bytes = tools._fetch_http_bytes
try:
    _seen_urls = []
    def _mock_remote_vector_bytes(url, headers=None, timeout=12):
        _seen_urls.append(url)
        if "FeatureServer" in url:
            if "resultOffset=0" in url:
                return json.dumps({
                    "type": "FeatureCollection",
                    "properties": {"exceededTransferLimit": True},
                    "features": [
                        {"type": "Feature", "properties": {"id": i}, "geometry": {"type": "Point", "coordinates": [110.36 + i * 0.001, -7.79]}}
                        for i in range(50)
                    ],
                }).encode("utf-8")
            return json.dumps({
                "type": "FeatureCollection",
                "properties": {"exceededTransferLimit": False},
                "features": [
                    {"type": "Feature", "properties": {"id": 50 + i}, "geometry": {"type": "Point", "coordinates": [110.36 + i * 0.001, -7.80]}}
                    for i in range(15)
                ],
            }).encode("utf-8")
        raise ValueError(f"Unexpected test URL: {url}")

    tools._fetch_http_bytes = _mock_remote_vector_bytes
    _arc_res = T("add_vector_layer", {
        "path": "https://example.org/arcgis/rest/services/POIs/FeatureServer/0/query",
        "name": "mock_arcgis_paginated",
        "bbox": [110.35, -7.81, 110.38, -7.78],
        "paginate": True,
        "page_size": 100,
    })
    assert _arc_res["features"] == 65 and any("resultOffset=50" in u for u in _seen_urls), (_arc_res, _seen_urls)
    T("remove_layer", {"layer": "mock_arcgis_paginated"})
finally:
    tools._fetch_http_bytes = _orig_fetch_bytes

# Cartographic hierarchy, line-merged/thinned labeling, and live KPI layout checks
_cat_res = T("style_categorized", {"layer": "malioboro_roads", "field": "class"})
assert _cat_res.get("hierarchy") == "cased_roads", _cat_res
assert tools._layer("malioboro_roads").renderer().usingSymbolLevels() is True

T("set_labels", {"layer": "malioboro_roads", "field": "name", "font_size": 7.5})
T("set_labels", {"layer": "malioboro_places", "field": "name", "font_size": 7.0})
_r_lbl_cfg = tools._layer("malioboro_roads").labeling().settings()
_p_lbl_cfg = tools._layer("malioboro_places").labeling().settings()
assert getattr(_r_lbl_cfg, "mergeLines", False) or (
    hasattr(_r_lbl_cfg, "placementSettings") and _r_lbl_cfg.placementSettings().mergeConnectedLines()
)
assert _p_lbl_cfg.thinningSettings().limitNumberOfLabelsEnabled() is True

T("create_styled_layout", {
    "name": "Malioboro_Bento_Test",
    "style_theme": "bento_dashboard",
    "title": "Yogyakarta · Malioboro Corridor",
    "subtitle": "Urban Fabric & Street Network",
    "credits": "Overture Maps",
})
from qgis.core import QgsLayoutItemLabel, QgsLayoutItemLegend
_lay_test = QgsProject.instance().layoutManager().layoutByName("Malioboro_Bento_Test")
assert _lay_test is not None
_lbl_texts = [it.text() for it in _lay_test.items() if isinstance(it, QgsLayoutItemLabel)]
assert all(("OPTIMAL" not in t and "100%" not in t) for t in _lbl_texts), _lbl_texts
assert any(("BUILDINGS MAPPED" in t or f"{_bld_res['features']:,}" in t) for t in _lbl_texts), _lbl_texts
_leg_items = [it for it in _lay_test.items() if isinstance(it, QgsLayoutItemLegend)]
assert _leg_items
_leg_titles = [ch.customProperty("legend/title-label") for ch in _leg_items[0].model().rootGroup().findLayers()]
assert _leg_titles and all(t and "_" not in str(t) for t in _leg_titles), _leg_titles

# Verify antique_historical & poster_minimalist layout framing (cover=True edge-to-edge fit) & complete elements
from qgis.core import QgsLayoutItemMap, QgsLayoutItemPicture, QgsLayoutItemScaleBar, QgsLayoutItemShape
_ant_res = T("create_styled_layout", {
    "name": "Malioboro_Antique_Test",
    "style_theme": "antique_historical",
    "orientation": "portrait",
    "title": "PLAN OF YOGYAKARTA",
    "subtitle": "Historic Axis: Tugu — Malioboro — Kraton",
    "credits": "Overture Maps",
    "legend": True,
    "north_arrow": True,
    "scalebar": True,
})
_ant_lay = QgsProject.instance().layoutManager().layoutByName("Malioboro_Antique_Test")
assert _ant_lay is not None
_ant_maps = [it for it in _ant_lay.items() if isinstance(it, QgsLayoutItemMap)]
_ant_shapes = [it for it in _ant_lay.items() if isinstance(it, QgsLayoutItemShape)]
_ant_legends = [it for it in _ant_lay.items() if isinstance(it, QgsLayoutItemLegend)]
_ant_pics = [it for it in _ant_lay.items() if isinstance(it, QgsLayoutItemPicture)]
_ant_sbs = [it for it in _ant_lay.items() if isinstance(it, QgsLayoutItemScaleBar)]
_ant_lbls = [it.text() for it in _ant_lay.items() if isinstance(it, QgsLayoutItemLabel)]
assert _ant_maps and _ant_legends and _ant_pics and _ant_sbs, (len(_ant_maps), len(_ant_legends), len(_ant_pics), len(_ant_sbs))
assert any("PLAN OF YOGYAKARTA" in t and "Overture Maps" in t for t in _ant_lbls), _ant_lbls
# Verify parchment background shape (#f4ecd8) exists
assert any(it.symbol() and it.symbol().color().name().lower() == "#f4ecd8" for it in _ant_shapes), "Missing #f4ecd8 parchment background"
# Verify edge-to-edge cover-fit aspect ratio matches map frame rect
_mp = _ant_maps[0]
_ext_ar = _mp.extent().width() / max(_mp.extent().height(), 1e-9)
_frm_ar = _mp.rect().width() / max(_mp.rect().height(), 1e-9)
assert abs(_ext_ar - _frm_ar) / _frm_ar < 0.05, f"Map extent aspect {_ext_ar:.3f} != frame aspect {_frm_ar:.3f}"

_post_res = T("create_styled_layout", {
    "name": "Malioboro_Poster_Test",
    "style_theme": "poster_minimalist",
    "orientation": "portrait",
    "title": "Y O G Y A K A R T A",
    "subtitle": "MALIOBORO CORRIDOR",
    "credits": "Overture Maps",
})
_post_lay = QgsProject.instance().layoutManager().layoutByName("Malioboro_Poster_Test")
assert _post_lay is not None
_post_mp = [it for it in _post_lay.items() if isinstance(it, QgsLayoutItemMap)][0]
_p_ext_ar = _post_mp.extent().width() / max(_post_mp.extent().height(), 1e-9)
_p_frm_ar = _post_mp.rect().width() / max(_post_mp.rect().height(), 1e-9)
assert abs(_p_ext_ar - _p_frm_ar) / _p_frm_ar < 0.05, f"Poster extent aspect {_p_ext_ar:.3f} != frame aspect {_p_frm_ar:.3f}"

# Verify snapshot_layout returns universal QA diagnostics across themes
for _lay_nm in ("Malioboro_Bento_Test", "Malioboro_Antique_Test", "Malioboro_Poster_Test"):
    _snap_qa = T("snapshot_layout", {"name": _lay_nm, "dpi": 72})
    assert "qa" in _snap_qa and _snap_qa["qa"]["map_area_pct"] >= 45.0, (_lay_nm, _snap_qa.get("qa"))
    assert _snap_qa["qa"]["map_blank_pct"] is not None and _snap_qa["qa"]["map_blank_pct"] < 98.5, (_lay_nm, _snap_qa["qa"])
    assert not _snap_qa["qa"]["out_of_bounds_items"], (_lay_nm, _snap_qa["qa"])
    assert not _snap_qa["qa"]["overlapping_items"], (_lay_nm, _snap_qa["qa"])

# Verify retro_poster with gradient vignette masking & DMS footer + freeform add_layout_map WGS84 bbox auto-transform in UTM
_ret_res = T("create_styled_layout", {
    "name": "Malioboro_Retro_Test",
    "style_theme": "retro_poster",
    "orientation": "portrait",
    "title": "Y O G Y A K A R T A",
    "subtitle": "MALIOBORO HERITAGE",
    "credits": "Overture Maps",
})
assert _ret_res["vignette"] is True, _ret_res
_ret_qa = T("snapshot_layout", {"name": "Malioboro_Retro_Test", "dpi": 72})
assert _ret_qa["qa"]["map_blank_pct"] < 98.5 and not _ret_qa["qa"]["qa_warnings"], _ret_qa["qa"]

T("set_project_crs", {"crs": "EPSG:32749"})
T("create_blank_layout", {"name": "Freeform_UTM_Test", "page_size": "A4", "orientation": "portrait"})
_ff_mp = T("add_layout_map", {
    "layout": "Freeform_UTM_Test",
    "x": 10, "y": 10, "width": 190, "height": 240,
    "bbox": [110.358, -7.806, 110.373, -7.783],
    "cover": True,
})
assert _ff_mp["extent"][0] > 100000, f"WGS84 bbox was not transformed to EPSG:32749: {_ff_mp}"
_ff_qa = T("snapshot_layout", {"name": "Freeform_UTM_Test", "dpi": 72})
assert _ff_qa["qa"]["map_blank_pct"] < 98.5, f"Freeform UTM map rendered blank: {_ff_qa['qa']}"
T("set_project_crs", {"crs": "EPSG:4326"})

# Verify all 5 new global layout themes (figure_ground, blueprint_technical, small_multiples, transit_schematic, editorial_vertical)
for _th_nm, _ori in (
    ("figure_ground", "portrait"),
    ("blueprint_technical", "landscape"),
    ("small_multiples", "landscape"),
    ("transit_schematic", "landscape"),
    ("editorial_vertical", "portrait"),
    ("tourist_map_a3", "landscape"),
    ("stepped_booklet_a3", "landscape"),
):
    _ln = f"Theme_{_th_nm}_Test"
    _th_res = T("create_styled_layout", {
        "name": _ln,
        "style_theme": _th_nm,
        "orientation": _ori,
        "title": _th_nm.upper(),
        "subtitle": "Malioboro Verification",
        "credits": "https://visitingjogja.jogjaprov.go.id",
        "panel_titles": ["2010", "2015", "2020", "2025"],
    })
    assert _th_res["theme"] == _th_nm, _th_res
    _th_qa = T("snapshot_layout", {"name": _ln, "dpi": 72})
    assert _th_qa["qa"]["map_blank_pct"] < 98.5, (_th_nm, _th_qa["qa"])
    assert not _th_qa["qa"]["out_of_bounds_items"], (_th_nm, _th_qa["qa"])
    assert not _th_qa["qa"]["overlapping_items"], (_th_nm, _th_qa["qa"])

# Verify graphic generators (QR code, ribbon, directory card) and POI map_grid stamping
_grid_res = T("add_map_reference_grid", {
    "layout": "Theme_tourist_map_a3_Test",
    "map_id": "main_map",
    "cols": 8,
    "rows": 6,
    "poi_layers": ["malioboro_places"],
})
assert _grid_res["stamped_layers"].get("malioboro_places", 0) > 0, _grid_res
_qr_res = T("generate_layout_graphic", {"kind": "qr_code", "text": "https://visitingjogja.jogjaprov.go.id"})
assert os.path.isfile(_qr_res["path"]) and "<svg" in open(_qr_res["path"], encoding="utf-8").read()

# Verify update_layer(name=...) alias, style_categorized(column=...) alias, and outlier-extent exclusion
_tmp_out = T("create_vector_layer", {"layer_name": "giant_outlier_river", "geometry_type": "Polygon", "fields": [{"name": "tag", "type": "string"}]})
T("digitize_features", {"layer": "giant_outlier_river", "features": [{"geometry": [[110.20, -7.95], [110.50, -7.95], [110.50, -7.65], [110.20, -7.65], [110.20, -7.95]], "attributes": {"tag": "river"}}]})
_upd_pos = T("update_layer", {"layer": "giant_outlier_river", "position": 0})
assert _upd_pos["name"] == "giant_outlier_river", _upd_pos
_upd_nm = T("update_layer", {"layer": "giant_outlier_river", "name": "Giant_River_Renamed"})
assert _upd_nm["name"] == "Giant_River_Renamed", _upd_nm
_col_cat = T("style_categorized", {"layer": "Giant_River_Renamed", "column": "tag"})
assert _col_cat["categories"] >= 1, _col_cat
T("create_styled_layout", {"name": "Outlier_Framing_Test", "style_theme": "antique_historical", "orientation": "portrait"})
_out_mp = [it for it in QgsProject.instance().layoutManager().layoutByName("Outlier_Framing_Test").items() if isinstance(it, QgsLayoutItemMap)][0]
assert _out_mp.extent().width() < 0.08, f"Giant outlier layer zoomed out map extent: {_out_mp.extent()}"
# Verify explicit bbox locks layout directly to the requested bbox even with giant outlier layer present
T("create_styled_layout", {
    "name": "Explicit_BBox_Lock_Test",
    "style_theme": "poster_minimalist",
    "orientation": "portrait",
    "bbox": [110.358, -7.806, 110.373, -7.783],
})
_bbox_mp = [it for it in QgsProject.instance().layoutManager().layoutByName("Explicit_BBox_Lock_Test").items() if isinstance(it, QgsLayoutItemMap)][0]
assert abs(_bbox_mp.extent().width() - 0.015) < 0.004, f"Expected explicit bbox lock width ~0.015, got {_bbox_mp.extent().width()}"
T("remove_layer", {"layer": "Giant_River_Renamed"})

from qgis_copilot import runner as _runner
assert any("Agent Orchestration" in lbl and val == "gemini-pro-orchestrator-g1-pro"
           for lbl, val in _runner.DEFAULT_ADAPTER_MODELS["agy (Antigravity CLI)"]), "Missing Agent Orchestration in DEFAULT_ADAPTER_MODELS"

# Issue #1 regressions: standalone Python for MCP bridge, configurable MCP server name,
# Claude Code --disallowedTools when auto=False, and Windows prompt-file fallback + cleanup.
_standalone_py = paths.get_standalone_python_executable()
assert _standalone_py and os.path.isfile(_standalone_py) and paths._can_run_standalone_python(_standalone_py), f"Bad standalone PY: {_standalone_py}"
assert _runner.DEFAULT_MCP_SERVER_NAME == "qgis_copilot", _runner.DEFAULT_MCP_SERVER_NAME
assert _runner.sanitize_mcp_server_name("  qgis-copilot! ") == "qgis-copilot"
assert _runner.sanitize_mcp_server_name("   ") == "qgis_copilot"
_reg_claude = _runner.build_register_argv("Claude Code", python_exe="/usr/bin/python3")
assert _reg_claude == ["claude", "mcp", "add", "--scope", "user", "qgis_copilot", "/usr/bin/python3", _runner.BRIDGE], _reg_claude
_claude_safe_argv = _runner.ADAPTERS["Claude Code"]["run"]("short prompt", False, False)
assert "--allowedTools" in _claude_safe_argv and "mcp__qgis_copilot" in _claude_safe_argv, _claude_safe_argv
assert "--disallowedTools" in _claude_safe_argv and _runner.CLAUDE_DISALLOWED_TOOLS in _claude_safe_argv, _claude_safe_argv
_gem_safe_argv = _runner.ADAPTERS["Gemini CLI"]["run"]("short prompt", False, False, mcp_name="qgis_copilot_custom")
assert "--allowed-mcp-server-names" in _gem_safe_argv and "qgis_copilot_custom" in _gem_safe_argv, _gem_safe_argv

_orig_plat = _runner.sys.platform
_tmp_prompt_file = None
try:
    _runner.sys.platform = "win32"
    _long_prompt = "X" * 12000
    _win_argv = _runner.ADAPTERS["Claude Code"]["run"](_long_prompt, False, True)
    assert "--append-system-prompt-file" in _win_argv, _win_argv
    _idx_pf = _win_argv.index("--append-system-prompt-file") + 1
    _tmp_prompt_file = _win_argv[_idx_pf]
    assert os.path.isfile(_tmp_prompt_file), f"Missing temp prompt file: {_tmp_prompt_file}"
    assert open(_tmp_prompt_file, encoding="utf-8").read() == _long_prompt
    _p_idx = _win_argv.index("-p") + 1
    assert len(_win_argv[_p_idx]) < 200, _win_argv[_p_idx]
    _cli_r = _runner.CliRunner()
    _cli_r._temp_prompt_files.append(_tmp_prompt_file)
    _cli_r._cleanup_temp_files()
    assert not os.path.exists(_tmp_prompt_file), "CliRunner._cleanup_temp_files did not remove temp prompt file"
finally:
    _runner.sys.platform = _orig_plat
    if _tmp_prompt_file and os.path.exists(_tmp_prompt_file):
        os.remove(_tmp_prompt_file)

# Protocol 0 vague prompt gating
from qgis_copilot import prompts as _prompts
assert skills.REGISTRY.is_vague_request("make city map yogyakarta around malioboro") is True
assert skills.REGISTRY.is_vague_request("make city map of center yogyakarta around malioboro and tugu") is True
assert "DO NOT EXECUTE MAP TOOLS YET" in _prompts.build("", "", "", "make city map yogyakarta around malioboro", False, is_vague=True)
assert "DO NOT EXECUTE MAP TOOLS YET" not in _prompts.build("", "", "", "Tema: Street Network; Gaya Layout: Bento Dashboard", False, is_vague=False)

_leaked_vsi = [x for x in (_gdal.ReadDir("/vsimem/") or []) if x.startswith("ov_pmt_")]
assert not _leaked_vsi, f"Leaked /vsimem/ entries: {_leaked_vsi}"

srv3 = ToolServer()
srv3._busy = True
srv3._active_sock = "fake_sock"
srv3.buffers["fake_sock"] = b"partial"
tools.CANCEL_REQUESTED = False
srv3._on_disconnect("fake_sock")
assert tools.CANCEL_REQUESTED is True and srv3._disconnect_cancelled is True
tools.CANCEL_REQUESTED = False
srv3._busy = False
srv3._active_sock = None

# Editorial relief, 3D cartography & publication layout tools check
for _new_t in (
    "raster_class_stats",
    "style_rule_based",
    "style_figure_ground_mask",
    "render_3d_relief_raster",
    "style_3d_extrusion",
    "render_3d_perspective_scene",
    "style_glow",
    "style_proportional",
    "create_hexbin_grid",
    "create_flow_lines",
    "reproject_custom_projection",
    "add_layout_swatch_table",
    "add_layout_stacked_bar",
    "add_layout_symbol_key",
    "add_layout_3d_map",
    "add_layout_view_cone",
    "add_layout_leader_callout",
    "add_layout_chart_svg",
    "create_coastal_ripples",
    "create_track_ribbons",
    "normalize_tracks_to_origin",
    "create_radial_glyphs",
    "add_layout_colorbar_svg",
    "warp_raster_custom_projection",
    "add_layout_proportional_legend_svg",
    "create_projected_graticule_grid",
    "create_tapered_tracks",
    "add_layout_custom_svg",
    "add_layout_illustration",
):
    assert _new_t in tools.TOOLS, f"Missing new cartography/layout tool: {_new_t}"
_eq_res = T("set_project_crs", {"crs": "equal_earth_pacific"})
assert "eqearth" in str(_eq_res.get("crs", "")).lower() or "equal earth" in str(_eq_res.get("description", "")).lower()
_ed_skills = T("list_skills", {"query": "buat peta 3d kemiringan lereng bromo editorial relief"})
assert any(s["name"] == "editorial-relief-cartography" for s in _ed_skills)
_ok_skills = T("list_skills", {"query": "peta editorial spilhaus goode editorial cartography mastery"})
assert any(s["name"] == "editorial-cartography-mastery" for s in _ok_skills)

# Verify new portfolio engine upgrades: goode_interrupted, clip_circle, overlay_layers, base_dem_layer
import numpy as _np
from qgis.core import QgsVectorLayer as _QgsVL, QgsFeature as _QgsFeat, QgsGeometry as _QgsGeom
_dem_tmp_path = os.path.join(out, "test_dem_p3d.tif")
_dd = _gdal.GetDriverByName("GTiff").Create(_dem_tmp_path, 16, 16, 1, _gdal.GDT_Float32)
_dd.SetGeoTransform([115.18, 0.005, 0, -8.64, 0, -0.005])
_dd.SetProjection(QgsProject.instance().crs().toWkt() if QgsProject.instance().crs().isGeographic() else "GEOGCS[\"WGS 84\",DATUM[\"WGS_1984\",SPHEROID[\"WGS 84\",6378137,298.257223563]],PRIMEM[\"Greenwich\",0],UNIT[\"degree\",0.0174532925199433]]")
_gx, _gy = _np.meshgrid(_np.linspace(0, 1, 16), _np.linspace(0, 1, 16))
_dd.GetRasterBand(1).WriteArray((_np.sin(_gx * 3.14) * _np.sin(_gy * 3.14) * 500.0 + 10.0).astype(_np.float32))
_dd = None
T("add_raster_layer", {"path": _dem_tmp_path, "name": "test_dem_p3d"})

_p3d_lyr = _QgsVL("Polygon?crs=EPSG:4326&field=h:double", "test_hex_p3d", "memory")
_p3d_f = _QgsFeat(_p3d_lyr.fields())
_p3d_f.setGeometry(_QgsGeom.fromWkt("POLYGON ((115.20 -8.68, 115.22 -8.68, 115.22 -8.66, 115.20 -8.66, 115.20 -8.68))"))
_p3d_f.setAttributes([100.0])
_p3d_lyr.dataProvider().addFeatures([_p3d_f])
QgsProject.instance().addMapLayer(_p3d_lyr)
_p3d_out = os.path.join(out, "test_p3d.png")
_p3d_res = T("render_3d_perspective_scene", {
    "mode": "columns",
    "layer": "test_hex_p3d",
    "height_field": "h",
    "base_dem_layer": "test_dem_p3d",
    "bg_mode": "studio_white",
    "width_px": 400,
    "height_px": 300,
    "dof": False,
    "project_points": [{"name": "Denpasar", "x": 115.21, "y": -8.67}],
    "points_crs": "EPSG:4326",
    "output_path": _p3d_out,
})
assert "projected_points" in _p3d_res and len(_p3d_res["projected_points"]) == 1 and _p3d_res.get("base_dem") is True
_pp = _p3d_res["projected_points"][0]
assert _pp["name"] == "Denpasar" and 0.0 <= _pp["norm"][0] <= 1.0 and 0.0 <= _pp["norm"][1] <= 1.0

# Verify mode='terrain' with overlay_layers & float_shadow
_ov_line = _QgsVL("LineString?crs=EPSG:4326&field=nm:string", "test_ov_line", "memory")
_ov_f = _QgsFeat(_ov_line.fields())
_ov_f.setGeometry(_QgsGeom.fromWkt("LINESTRING (115.19 -8.69, 115.24 -8.65)"))
_ov_f.setAttributes(["fault"])
_ov_line.dataProvider().addFeatures([_ov_f])
QgsProject.instance().addMapLayer(_ov_line)
_terr_out = os.path.join(out, "test_terr_ov.png")
_terr_res = T("render_3d_perspective_scene", {
    "mode": "terrain",
    "layer": "test_dem_p3d",
    "bg_mode": "studio_white",
    "float_shadow": True,
    "sea_cutout": True,
    "sea_level": 20.0,
    "ocean_peel_flanks": True,
    "lighting_preset": "abyssal",
    "overlay_layers": [{"layer": "test_ov_line", "color": "#ef4444", "glow": True, "extrude_height": 0.04}],
    "width_px": 400,
    "height_px": 300,
    "dof": False,
    "output_path": _terr_out,
})
assert os.path.isfile(_terr_out) and _terr_res["lighting_preset"] == "abyssal"

# Verify warp_raster_custom_projection, create_flow_lines(mode='bundled'), add_layout_proportional_legend_svg
_wr_res = T("warp_raster_custom_projection", {
    "raster_layer": "test_dem_p3d", "projection": "authagraph_approx",
    "output_name": "wr_test", "width_px": 400, "height_px": 250, "drop_shadow": True,
})
assert os.path.isfile(_wr_res["path"])
_bf_res = T("create_flow_lines", {
    "layer_name": "bundled_test", "mode": "bundled",
    "waypoints": [[29.3, 41.4], [29.05, 41.15], [28.4, 40.8]],
    "spread": 0.25, "strands": 12,
})
assert _bf_res["flows_created"] == 12

# Verify v3 tools & modes: create_projected_graticule_grid, create_tapered_tracks, miller_peel_3lobe, smooth_band, enduro_rings, full_bleed/pin_style
_pg_res = T("create_projected_graticule_grid", {
    "raster_layer": "test_dem_p3d", "output_name": "pgrid_test",
    "step_deg": 20.0, "target_crs": "ESRI:54099", "skip_nodata": False,
    "sea_ice_lat_n": 76, "stops": [{"max": 100, "color": "#a8c6d8", "label": "Low"}, {"max": None, "color": "#d95f43", "label": "High"}],
})
assert _pg_res["cells"] > 10
_mf_res = T("create_tapered_tracks", {"layer_name": "mf_test", "mode": "motion_fade", "track_layer": "test_ov_line", "n_bins": 4})
assert _mf_res["segments_created"] >= 4
_br_res = T("create_tapered_tracks", {
    "layer_name": "br_test", "mode": "braided_rope",
    "waypoints": [[29.4, 41.6], [29.1, 41.2], [28.6, 40.8], [27.1, 40.4]],
    "spreads": [0.5, 0.04, 0.45, 0.06], "strands": 20, "twist_idx": 1, "bulge_idx": 2, "jitter": 0.01,
})
assert _br_res["strands"] == 20
_mp_res = T("reproject_custom_projection", {
    "projection": "miller_peel_3lobe", "layer": "test_hex_p3d",
    "include_ocean_frame": True, "include_graticule": True,
})
assert _mp_res.get("ocean_frame_layer") == "ocean_frame_miller_peel_3lobe" and _mp_res.get("features_warped") == 1
_sb_res = T("create_radial_glyphs", {
    "output_name": "rg_smooth_test", "radius": 0.05, "style": "smooth_band",
    "regions": [{"name": "S1", "x": 115.2, "y": -8.6, "outer": [1, 3, 2, 4, 1], "inner": [2, 1, 3, 2, 4]}],
})
assert _sb_res["glyphs"] == 1 and _sb_res["features"] == 3
_er_pt = _QgsVL("LineString?crs=EPSG:4326&field=v:double", "test_loop_er", "memory")
_er_f = _QgsFeat(_er_pt.fields())
_er_f.setGeometry(_QgsGeom.fromWkt("LINESTRING (115.19 -8.69, 115.22 -8.69, 115.22 -8.66, 115.19 -8.66, 115.19 -8.69)"))
_er_f.setAttributes([12.0])
_er_pt.dataProvider().addFeatures([_er_f])
QgsProject.instance().addMapLayer(_er_pt)
_er_res = T("create_track_ribbons", {
    "track_layer": "test_loop_er", "output_name": "er_test", "mode": "enduro_rings",
    "value_field": "v", "ring_offsets": [0.002, 0.004, 0.006], "hr_base_offset": 0.008, "hr_max_length": 0.005, "spacing": 0.004,
})
assert _er_res["features"] >= 10
_fb_pt = _QgsVL("Point?crs=EPSG:4326&field=h:double&field=lbl:string", "test_pins_fb", "memory")
_fb_f = _QgsFeat(_fb_pt.fields())
_fb_f.setGeometry(_QgsGeom.fromWkt("POINT (115.21 -8.67)"))
_fb_f.setAttributes([1.4, "1999 7.4"])
_fb_pt.dataProvider().addFeatures([_fb_f])
QgsProject.instance().addMapLayer(_fb_pt)
_fb_out = os.path.join(out, "test_fb_pins.png")
_fb_res = T("render_3d_perspective_scene", {
    "mode": "terrain", "layer": "test_dem_p3d", "full_bleed": True, "water_ripples": True,
    "sea_level": 20.0, "lighting_preset": "twilight",
    "overlay_layers": [{"layer": "test_pins_fb", "color": "#f59e0b", "glow": True, "pin_style": "lollipop", "pin_height_field": "h", "pin_label_field": "lbl"}],
    "width_px": 400, "height_px": 300, "dof": False, "output_path": _fb_out,
})
assert os.path.isfile(_fb_out)
QgsProject.instance().removeMapLayer(_er_pt.id())
QgsProject.instance().removeMapLayer(_fb_pt.id())

# Verify goode_interrupted & include_ocean_frame
_gi_res = T("reproject_custom_projection", {
    "projection": "goode_interrupted",
    "layer": "test_hex_p3d",
    "include_ocean_frame": True,
    "include_graticule": True,
})
assert _gi_res.get("ocean_frame_layer") == "ocean_frame_goode_interrupted" and _gi_res.get("features_warped") == 1

# Verify create_radial_glyphs, normalize_tracks_to_origin, create_track_ribbons, create_coastal_ripples
_nt_res = T("normalize_tracks_to_origin", {"track_layer": "test_ov_line", "output_name": "norm_ov_test"})
assert _nt_res["tracks_normalized"] == 1
_tr_res = T("create_track_ribbons", {"track_layer": "test_ov_line", "output_name": "rib_ov_test", "mode": "perpendicular_bars", "spacing": 0.02, "max_length": 0.01})
assert _tr_res["features"] >= 2
_cr_res = T("create_coastal_ripples", {"land_layer": "test_hex_p3d", "output_name": "rip_test", "distances": [0.01, 0.02]})
assert _cr_res["rings"] == 2 and _cr_res["features"] >= 2
_rg_res = T("create_radial_glyphs", {"output_name": "rg_test", "radius": 0.05, "regions": [{"name": "R1", "x": 115.2, "y": -8.6, "outer": [1, 3, 2, 4, 1], "inner": [2, 1, 3, 2, 4]}]})
assert _rg_res["glyphs"] == 1 and _rg_res["features"] == 3

T("create_blank_layout", {"name": "VC_Anchor_Test", "page_size": "A4", "orientation": "portrait"})
T("add_layout_map", {"layout": "VC_Anchor_Test", "x": 130, "y": 10, "width": 50, "height": 30, "item_id": "vc_mini", "extent_layer": "test_hex_p3d"})
T("add_layout_map", {"layout": "VC_Anchor_Test", "x": 20, "y": 20, "width": 45, "height": 45, "item_id": "vc_circle", "extent_layer": "test_hex_p3d", "clip_circle": True, "clip_border_color": "#0f172a"})
T("add_layout_colorbar_svg", {"layout": "VC_Anchor_Test", "x": 20, "y": 80, "width": 60, "height": 14, "title": "Anomaly", "mode": "continuous", "zero_tick": 0.5, "stops": [{"label": "-2", "color": "#2b83ba"}, {"label": "0", "color": "#ffffff"}, {"label": "+2", "color": "#d7191c"}]})
T("add_layout_chart_svg", {"layout": "VC_Anchor_Test", "x": 20, "y": 105, "width": 80, "height": 32, "kind": "dot_pile", "data": [{"label": "Null", "count": 1200, "color": "#b45309", "shape": "triangle"}]})
T("add_layout_chart_svg", {"layout": "VC_Anchor_Test", "x": 110, "y": 105, "width": 70, "height": 28, "kind": "barcode_fan", "style": "barcode", "data": [{"value": 0.3, "color": "#f59e0b"}, {"value": 0.9, "color": "#2563eb"}]})
T("add_layout_proportional_legend_svg", {"layout": "VC_Anchor_Test", "x": 110, "y": 140, "width": 60, "height": 30, "kind": "nested_circles", "title": "MW"})
T("add_layout_proportional_legend_svg", {"layout": "VC_Anchor_Test", "x": 20, "y": 140, "width": 70, "height": 30, "kind": "column_scale", "title": "mm"})
T("add_layout_leader_callout", {"layout": "VC_Anchor_Test", "x": 20, "y": 175, "width": 48, "height": 14, "anchor_x": 85, "anchor_y": 195, "title": "Line 1\nLine 2", "subtitle": "Sub A\nSub B", "curved": True, "arrow": True})
_cs_ring = T("add_layout_custom_svg", {"layout": "VC_Anchor_Test", "x": 120, "y": 175, "width": 52, "height": 52, "preset": "key_ring_clock", "item_id": "cs_ring_t"})
assert os.path.isfile(_cs_ring["path"])
_cs_leg = T("add_layout_custom_svg", {"layout": "VC_Anchor_Test", "x": 20, "y": 200, "width": 72, "height": 44, "preset": "editorial_legend_card", "params": {"title": "LEGEND", "sections": [{"heading": "Group", "rows": [{"kind": "dot_pair", "color": "#1d5fa3", "label": "Finds"}]}]}})
assert os.path.isfile(_cs_leg["path"])
_cs_sb = T("add_layout_custom_svg", {"layout": "VC_Anchor_Test", "x": 100, "y": 235, "width": 60, "height": 18, "preset": "scale_bar_editorial", "params": {"labels": ["0", "500", "1,000 km"], "north_arrow": True}})
assert os.path.isfile(_cs_sb["path"])
from PIL import Image as _PILImg
_art_tmp = os.path.join(out, "test_white_art.png")
_im_t = _PILImg.new("RGB", (64, 64), (255, 255, 255))
for _xx in range(20, 44):
    for _yy in range(20, 44):
        _im_t.putpixel((_xx, _yy), (30, 50, 70))
_im_t.save(_art_tmp)
_ill_res = T("add_layout_illustration", {"layout": "VC_Anchor_Test", "x": 150, "y": 20, "width": 30, "height": 30, "image_path": _art_tmp, "remove_bg": "white", "caption": "Test art"})
assert os.path.isfile(_ill_res["path"]) and _ill_res["remove_bg"] == "white"
_vc_res = T("add_layout_view_cone", {
    "layout": "VC_Anchor_Test", "map_id": "vc_mini", "camera_xy": [115.21, -8.675], "camera_crs": "EPSG:4326",
    "heading": 0.0, "fov": 50.0, "label": "direction of map view", "north_label": "N", "item_id": "vc_anchored",
})
assert _vc_res.get("anchored_to") == "vc_mini" and "camera_mm" in _vc_res
QgsProject.instance().removeMapLayer(_p3d_lyr.id())
QgsProject.instance().removeMapLayer(_ov_line.id())

print("tools count check:", len(tools.TOOLS))
assert len(tools.TOOLS) == 101, f"Expected 101 tools, got {len(tools.TOOLS)}"

# Qt5 / Qt6 GUI lifecycle check (AIAgentPlugin, AgentDock, dialogs, theme, eventFilter)
from qgis.PyQt.QtCore import Qt as _Qt, QEvent as _QEvent
from qgis.PyQt.QtGui import QKeyEvent as _QKeyEvent
from qgis.PyQt.QtWidgets import QMainWindow as _QMainWindow
from qgis_copilot import classFactory as _classFactory
from qgis_copilot.session_dialog import SessionManagerDialog as _SessionDlg
from qgis_copilot.skills_dialog import SkillsDialog as _SkillsDlg

class _GuiIface(Iface):
    def __init__(s):
        super().__init__()
        s.w = _QMainWindow()
        s._docks = []
        s._acts = []
    def mainWindow(s): return s.w
    def addDockWidget(s, area, dock_w): s.w.addDockWidget(area, dock_w); s._docks.append(dock_w)
    def removeDockWidget(s, dock_w): s.w.removeDockWidget(dock_w)
    def addToolBarIcon(s, act): s._acts.append(act)
    def removeToolBarIcon(s, act): pass
    def addPluginToMenu(s, menu, act): pass
    def removePluginMenu(s, menu, act): pass
    def messageBar(s):
        class _MB:
            def pushInfo(self, *a): pass
            def pushWarning(self, *a): pass
        return _MB()

_orig_iface = qgis.utils.iface
_gui_iface = _GuiIface()
qgis.utils.iface = _gui_iface
_plug = _classFactory(_gui_iface)
_plug.initGui()
assert _plug.dock is not None
_plug.dock._set_theme_mode("dark")
_plug.dock._set_theme_mode("light")
_plug.dock._set_theme_mode("auto")
_sd = _SessionDlg(_plug.dock.session_manager, _gui_iface.mainWindow())
_sd._refresh_table()
_sd.close()
_skd = _SkillsDlg(_gui_iface.mainWindow())
_skd._refresh_list()
_skd.close()
_ev = _QKeyEvent(_QEvent.Type.KeyPress, _Qt.Key.Key_Return, _Qt.KeyboardModifier.ControlModifier)
_triggered = []
_plug.dock._run = lambda: _triggered.append(True)
assert _plug.dock.eventFilter(_plug.dock.prompt, _ev) is True and _triggered == [True]
_plug.unload()
_gui_iface.w.close()
app.processEvents()
qgis.utils.iface = _orig_iface

# Clean up test temp dir and QGIS runtime cleanly (prevents Qt6 shutdown crash)
QgsProject.instance().clear()
tools._HEADLESS_CANVAS = None
qgis.utils.iface = None
del _gui_iface, _orig_iface
app.processEvents()
skills._rmtree_safe(out, ignore_errors=True)
app.exitQgis()

print("All smoke test assertions PASSED!")
