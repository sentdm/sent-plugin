#!/usr/bin/env python3
"""Offline regression checks for client-specific MCP discovery."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mcp import Client
from mcp.server import MCPServer
from mcp.types import ListToolsResult, Tool, ToolAnnotations

import check_mcp_catalog as catalog

AGENTS = {"agents.create", "agents.get", "agents.update", "agents.add_contacts"}
HIDDEN = {"sender_profiles.create", "sender_profiles.delete", "conversations.get", "contacts.opt_out", "agents.add_contacts"}


class CatalogTests(unittest.TestCase):
    def test_client_and_account_matrix(self):
        root = catalog.ROOT
        full = set(json.loads((root / "public-surface.json").read_text())["tools"])
        self.assertEqual({n for n in full if n.startswith("agents.")}, AGENTS)
        for claude, agents, count in [(False, False, 37), (False, True, 41), (True, False, 33), (True, True, 36)]:
            with self.subTest(claude=claude, agents=agents):
                adapter = "claude-plugins" if claude else "plugins"
                shipped = set(json.loads((root / adapter / "sent/public-surface.json").read_text())["tools"])
                expected = catalog.expected_catalog(claude=claude, agents=agents)
                self.assertEqual(len(expected), count)
                self.assertEqual(shipped, full - (HIDDEN if claude else set()))
                self.assertEqual(expected.keys(), shipped if agents else shipped - AGENTS)
                for shape in expected.values():
                    self.assertLessEqual(set(shape["required"]), shape["properties"].keys())
                send = expected["messages.send"]
                self.assertEqual(send.get("maxRecipients"), 1 if claude else None)
                self.assertEqual("template" in send["required"], claude)
                self.assertEqual(set(send["properties"]) & {"text", "subject", "mediaUrls"},
                                 set() if claude else {"text", "subject", "mediaUrls"})

    def test_normalize_optional_types_and_find_drift(self):
        expected = catalog.expected_catalog(claude=False, agents=False)
        # Handwritten tools/list fixture independent of the checked-in manifest.
        number = {
            "name": "numbers.list",
            "inputSchema": {"type": "object", "properties": {
                "profileId": {"type": ["string", "null"]},
                "country": {"anyOf": [{"type": "null"}, {"type": "string"}]},
            }},
            "annotations": {"readOnlyHint": True, "openWorldHint": False, "destructiveHint": False},
        }
        self.assertEqual(catalog.observed_catalog([number])["numbers.list"], expected["numbers.list"])
        number["inputSchema"]["properties"]["country"] = {"type": "integer"}
        number["inputSchema"]["required"] = ["country"]
        number["annotations"]["openWorldHint"] = True
        observed = catalog.observed_catalog([number, {"name": "extra", "inputSchema": {}}])
        diff = catalog.compare(expected, observed)
        self.assertEqual(diff["added"], ["extra"])
        self.assertIn("webhooks.list", diff["removed"])
        self.assertEqual(set(diff["changed"]["numbers.list"]), {"properties", "required", "annotations"})

    def test_incomplete_or_duplicate_catalog_is_invalid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "page.json"
            path.write_text(json.dumps({"result": {"tools": [], "nextCursor": "more"}}))
            with self.assertRaises(ValueError):
                catalog.saved_tools(path)
        with self.assertRaises(ValueError):
            catalog.observed_catalog([{"name": "example", "inputSchema": {}}] * 2)

    def test_directory_checks_strings_and_boolean_types(self):
        tool = {"name": "query", "title": 1, "description": ["Example"],
                "inputSchema": {"properties": {"httpMethod": {}}},
                "annotations": {"readOnlyHint": 1, "openWorldHint": False, "destructiveHint": False}}
        self.assertCountEqual(catalog.directory_findings([tool], claude=False)["query"], [
            "missing title", "missing description", "missing Boolean hints", "check for a generic HTTP executor"
        ])

    def test_conditional_tools_do_not_mask_unknown_additions(self):
        standard = catalog.expected_catalog(claude=False, agents=False)
        enabled = catalog.expected_catalog(claude=False, agents=True)
        self.assertEqual(set(catalog.compare(standard, enabled)["added"]), AGENTS)
        self.assertFalse(any(catalog.compare(standard, standard).values()))
        self.assertNotIn("templates.update", enabled)

    def test_claude_send_constraints_are_checked(self):
        expected = catalog.expected_catalog(claude=True, agents=False)
        tool = {"name": "messages.send", "annotations": expected["messages.send"]["annotations"],
                "inputSchema": {"type": "object", "properties": {
                    "to": {"type": "array", "maxItems": 1}, "template": {"type": "object"},
                    "channel": {"type": "array"}, "idempotencyKey": {"type": "string"},
                    "scheduledAt": {"type": "string"}, "profileId": {"type": "string"},
                }, "required": ["to", "template"]}}
        self.assertEqual(catalog.observed_catalog([tool])["messages.send"], expected["messages.send"])
        tool["inputSchema"]["properties"]["to"]["maxItems"] = 2
        self.assertIn("maxRecipients", catalog.compare(expected, catalog.observed_catalog([tool]))["changed"]["messages.send"])


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_discovery_without_invoking_tools(self):
        server = MCPServer("catalog-fixture")
        calls = []

        @server.tool(name="account.get", annotations=ToolAnnotations(
            readOnlyHint=True, openWorldHint=False, destructiveHint=False
        ))
        def account(profileId: str | None = None) -> str:
            calls.append(profileId)
            return "unused"

        with patch("mcp.Client", return_value=Client(server, cache=None)) as connect:
            actual = catalog.observed_catalog(await catalog.discover("synthetic"))
        self.assertEqual(connect.call_args.args, ("https://mcp.sent.dm/mcp",))
        self.assertEqual(calls, [])
        self.assertEqual(actual["account.get"], catalog.expected_catalog(claude=False, agents=False)["account.get"])

    async def test_pages_and_wire_names(self):
        client = AsyncMock()
        first = ListToolsResult(tools=[], nextCursor="p2")
        second = ListToolsResult(tools=[Tool(name="account.get", inputSchema={"type": "object"})])
        client.list_tools.side_effect = [first, second]
        result = await catalog.list_all(client)
        self.assertIn("inputSchema", result[0])
        client.list_tools.assert_awaited_with(cursor="p2")
        client.list_tools.side_effect = [first, first]
        with self.assertRaises(ValueError):
            await catalog.list_all(client)


if __name__ == "__main__":
    unittest.main(verbosity=2)
