#!/usr/bin/env python3
"""Check discovery metadata without executing any Sent tool.

Exit codes: 0 match, 1 drift, 2 invalid input or unavailable discovery.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from repository_metadata import load_claude_overlay, load_repository_metadata

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "schemas/sent/mcp-inputs.json"
HINTS = ("readOnlyHint", "openWorldHint", "destructiveHint")


def expected_catalog(*, claude: bool, agents: bool) -> dict:
    metadata = load_repository_metadata(ROOT)
    withheld = load_claude_overlay(ROOT, metadata).withheld_tools if claude else {}
    inputs = json.loads(INPUTS.read_text())
    submission = json.loads((ROOT / "chatgpt-app-submission.json").read_text())["tools"]
    if inputs.keys() != metadata.tools.keys() or submission.keys() != inputs.keys():
        raise ValueError("Plugin, input manifest and submission must name the same tools")

    if claude:
        send = inputs["messages.send"]
        for field in ("text", "mediaUrls", "subject"):
            del send["properties"][field]
        send["required"] = ["template", "to"]
        send["maxRecipients"] = 1

    return {
        name: {**shape, "annotations": submission[name]["annotations"]}
        for name, shape in inputs.items()
        if name not in withheld and (agents or not name.startswith("agents."))
    }


def input_type(schema: dict) -> str:
    # The SDK may encode an optional property as either T or [T, null].
    kind = schema.get("type")
    if isinstance(kind, list):
        return "|".join(sorted(t for t in kind if t != "null"))
    if "anyOf" in schema:
        return "|".join(sorted(input_type(t) for t in schema["anyOf"] if t.get("type") != "null"))
    return kind or "unspecified"


def observed_catalog(tools: list) -> dict:
    result = {}
    if not isinstance(tools, list):
        raise ValueError("Expected a tools/list array")
    for tool in tools:
        name = tool["name"]
        if not isinstance(name, str) or not name or name in result:
            raise ValueError("Missing or duplicate tool name")
        schema = tool["inputSchema"]
        properties = schema.get("properties", {})
        hints = tool.get("annotations") or {}
        result[name] = {
            "properties": {key: input_type(value) for key, value in properties.items()},
            "required": sorted(schema.get("required", [])),
            "annotations": {key: hints.get(key) for key in HINTS},
        }
        if name == "messages.send" and "maxItems" in properties.get("to", {}):
            result[name]["maxRecipients"] = properties["to"]["maxItems"]
    return result


def compare(expected: dict, actual: dict) -> dict:
    changed = {}
    for name in sorted(expected.keys() & actual.keys()):
        before, after = expected[name], actual[name]
        if before != after:
            changed[name] = {
                field: {"expected": before.get(field), "observed": after.get(field)}
                for field in sorted(before.keys() | after.keys())
                if before.get(field) != after.get(field)
            }
    return {
        "added": sorted(actual.keys() - expected.keys()),
        "removed": sorted(expected.keys() - actual.keys()),
        "changed": changed,
    }


def review_writes(catalog: dict) -> list[str]:
    """Flag changes that need Claude annotation review without reclassifying tools."""
    return sorted(
        name for name, shape in catalog.items()
        if shape["annotations"].get("readOnlyHint") is False
        and shape["annotations"].get("destructiveHint") is False
    )


def directory_findings(tools: list, *, claude: bool) -> dict:
    """Extra review checks for real tools/list exports. Never execute a tool."""
    findings = {}
    for tool in tools:
        name = tool["name"]
        hints = tool.get("annotations") or {}
        issues = []
        if len(name) > 64:
            issues.append("name exceeds 64 characters")
        title = tool.get("title") or hints.get("title")
        if not isinstance(title, str) or not title.strip():
            issues.append("missing title")
        if not isinstance(tool.get("description"), str) or not tool["description"].strip():
            issues.append("missing description")
        if not all(isinstance(hints.get(key), bool) for key in HINTS):
            issues.append("missing Boolean hints")
        if hints.get("readOnlyHint") and hints.get("destructiveHint"):
            issues.append("read-only and destructive")
        if any(key.casefold() in {"method", "httpmethod", "http_method"}
               for key in tool["inputSchema"].get("properties", {})):
            issues.append("check for a generic HTTP executor")
        if issues:
            findings[name] = issues
    if claude:
        for name in review_writes(observed_catalog(tools)):
            findings.setdefault(name, []).append("check modification or deletion with destructiveHint=false")
    return findings


def saved_tools(path: Path) -> list:
    document = json.loads(path.read_text())
    result = document.get("result", document)
    if result.get("nextCursor"):
        raise ValueError("Incomplete tools/list export")
    return result["tools"]


async def list_all(client) -> list:
    tools = []
    cursor = None
    seen = set()
    while True:
        page = await client.list_tools(cursor=cursor)
        tools.extend(tool.model_dump(by_alias=True, exclude_none=True) for tool in page.tools)
        cursor = page.next_cursor
        if not cursor:
            return tools
        if cursor in seen:
            raise ValueError("Repeated tools/list cursor")
        seen.add(cursor)


async def discover(token: str) -> list:
    from mcp import Client
    from mcp.client.oauth import BearerAuth

    if not token:
        raise ValueError("Missing MCP bearer token")
    async with Client("https://mcp.sent.dm/mcp", auth=BearerAuth(token), cache=None) as client:
        return await list_all(client)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--catalog", type=Path, help="complete tools/list result or JSON-RPC response")
    source.add_argument("--token-stdin", action="store_true", help="read a bearer token on stdin for live discovery")
    parser.add_argument("--client", choices=("standard", "claude"), default="standard")
    parser.add_argument("--agents", action="store_true", help="expect agent tools on this connection")
    parser.add_argument("--directory", action="store_true", help="also report public directory metadata findings")
    args = parser.parse_args()
    expected = expected_catalog(claude=args.client == "claude", agents=args.agents)
    try:
        if args.token_stdin:
            tools = asyncio.run(asyncio.wait_for(discover(sys.stdin.read().strip()), timeout=45))
        else:
            tools = saved_tools(args.catalog)
        actual = observed_catalog(tools)
    except Exception as exc:
        # Never include a server response, request headers or credential in CI logs.
        print(f"Cannot read MCP catalog ({type(exc).__name__}). Check the input or connection.", file=sys.stderr)
        return 2
    diff = compare(expected, actual)
    if args.directory:
        diff["directory_findings"] = directory_findings(tools, claude=args.client == "claude")
    print(json.dumps({"client": args.client, "agents": args.agents, "count": len(actual), **diff}, indent=2))
    return int(any(diff.values()))


if __name__ == "__main__":
    raise SystemExit(main())
