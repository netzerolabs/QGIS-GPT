"""Offline policy checks. No QGIS installation or network required."""
import json
import unittest
from unittest.mock import patch
import chatgpt_mcp as bridge


class AdapterTests(unittest.TestCase):
    @patch.object(bridge, "rpc")
    def test_no_sources(self, rpc):
        rpc.return_value = {"project_file": "private", "layers_top_to_bottom": [
            {"name": "Vĩnh Long", "source": "private"}]}
        data = bridge.project_summary()
        self.assertNotIn("private", data)
        self.assertEqual(json.loads(data)["layers"][0]["name"], "Vĩnh Long")

    @patch.object(bridge, "approve", return_value=False)
    @patch.object(bridge, "rpc")
    def test_refusal(self, rpc, approve):
        rpc.return_value = [{"name": "save_project"}]
        with self.assertRaises(PermissionError):
            bridge.qgis_execute("save_project", {})
        rpc.assert_called_once_with("list_tools")
        approve.assert_called_once_with("save_project", {})

    @patch.object(bridge, "approve", return_value=True)
    @patch.object(bridge, "rpc")
    def test_image(self, rpc, approve):
        rpc.side_effect = [[{"name": "snapshot_canvas"}], {"__image__": "YWJj"}]
        image, _ = bridge.qgis_execute("snapshot_canvas", {"width": 800})
        self.assertEqual((image.mimeType, image.data), ("image/png", "YWJj"))
        rpc.assert_called_with("call_tool", {"name": "snapshot_canvas", "arguments": {"width": 800}})
