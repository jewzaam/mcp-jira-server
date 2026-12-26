"""Tests for request-building hardening and script data safety."""

import importlib.util
import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from jira_extractor.client import JiraClient
from mcp_jira_server import server


def _client():
    return JiraClient("https://jira.example.test", username="u", token="t")


class TestRequestBuilding(unittest.TestCase):
    def test_issue_key_is_one_path_segment(self):
        client = _client()
        with patch.object(client, "_make_api_request", return_value={}) as req:
            client.get_issue("A-1/../../../serverInfo")
        url = req.call_args[0][0]
        self.assertEqual(url, "https://jira.example.test/rest/api/2/issue/A-1%2F..%2F..%2F..%2FserverInfo")

    def test_normal_key_unchanged(self):
        client = _client()
        with patch.object(client, "_make_api_request", return_value={}) as req:
            client.get_issue("PROJ-123")
        self.assertEqual(req.call_args[0][0], "https://jira.example.test/rest/api/2/issue/PROJ-123")

    def test_parent_link_jql_escapes_quotes(self):
        client = _client()
        with patch.object(client, "_make_api_request", return_value={"issues": []}) as req:
            client.get_parent_link_children('A-1" OR project = "X', "Parent Link")
        self.assertEqual(req.call_args[1]["params"]["jql"],
                         '"Parent Link" = "A-1\\" OR project = \\"X"')

    def test_response_headers_not_logged(self):
        client = _client()
        resp = Mock(status_code=200, headers={"Set-Cookie": "secret-cookie"})
        resp.json.return_value = {}
        with patch.object(client.session, "get", return_value=resp):
            with self.assertLogs(level=logging.DEBUG) as logs:
                logging.debug("marker")
                client._make_api_request("https://jira.example.test/x")
        self.assertNotIn("secret-cookie", "\n".join(logs.output))


class TestInstructions(unittest.TestCase):
    def test_no_reference_to_unregistered_tool(self):
        src = Path(server.__file__).read_text(encoding="utf-8")
        self.assertNotIn("get_descendants", src)


class TestUpdateCursorConfig(unittest.TestCase):
    def test_invalid_json_copy_goes_to_system_temp(self):
        path = Path(__file__).resolve().parent.parent / "scripts" / "update_cursor_config.py"
        spec = importlib.util.spec_from_file_location("update_cursor_config", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "mcp.json"
            cfg.write_text("{not json", encoding="utf-8")
            with patch.object(mod, "find_cursor_config", return_value=cfg), patch("builtins.print") as out:
                mod.update_cursor_config("py", "c.yaml", "/w")
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["mcp.json"])
            msg = next(c[0][0] for c in out.call_args_list if "Invalid JSON" in c[0][0])
            copy = Path(msg.split("kept as ")[1].split(")...")[0])
            self.addCleanup(copy.unlink)
            self.assertEqual(copy.parent.resolve(), Path(tempfile.gettempdir()).resolve())
            self.assertEqual(copy.read_text(encoding="utf-8"), "{not json")
            self.assertIn("jira", json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"])

    def test_non_object_mcp_servers_and_bad_encoding_are_copied(self):
        path = Path(__file__).resolve().parent.parent / "scripts" / "update_cursor_config.py"
        spec = importlib.util.spec_from_file_location("update_cursor_config", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for raw in (b'{"mcpServers": ["keep me"]}', b"\xff\xfe not utf-8"):
            with tempfile.TemporaryDirectory() as tmp:
                cfg = Path(tmp) / "mcp.json"
                cfg.write_bytes(raw)
                with patch.object(mod, "find_cursor_config", return_value=cfg), patch("builtins.print") as out:
                    mod.update_cursor_config("py", "c.yaml", "/w")
                msg = next(c[0][0] for c in out.call_args_list if "kept as" in c[0][0])
                copy = Path(msg.split("kept as ")[1].split(")...")[0])
                self.addCleanup(copy.unlink)
                self.assertEqual(copy.read_bytes(), raw)
                self.assertIn("jira", json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"])


if __name__ == "__main__":
    unittest.main()
