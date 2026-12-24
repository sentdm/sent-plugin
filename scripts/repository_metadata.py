#!/usr/bin/env python3
"""Load canonical release, skill, and public MCP surface metadata."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any


CLAUDE_COMMAND_SKILLS = {
    "mdr-analyze": "messaging-performance-analyzer",
    "rcs-onboard": "rcs-agent-onboarding",
    "sender-plan": "sender-profile-architect",
    "sent": "sent",
    "sms-register": "sms-10dlc-registration",
    "template-ui": "template-builder-ui",
    "waba-auth": "waba-embedded-signup",
    "waba-template": "waba-template-author",
}

MUTATION_CLASSES = {"read_only", "state_changing", "destructive"}
# Security policy is independent of editable public-surface.json. A metadata
# change must never remove a required confirmation check or move it to a skill
# whose instructions do not protect that operation.
REQUIRED_CONFIRMATION_TOOLS = {
    "agents.add_contacts": ("sent-agents", "state_changing"),
    "agents.create": ("sent-agents", "state_changing"),
    "agents.update": ("sent-agents", "state_changing"),
    "channels.whatsapp.signup_link": ("waba-embedded-signup", "state_changing"),
    "contacts.create_many": ("sent-contacts", "state_changing"),
    "contacts.delete": ("sent-contacts", "destructive"),
    "contacts.opt_out": ("sent-contacts", "destructive"),
    "feedback.send": ("sent-feedback", "state_changing"),
    "messages.send": ("sent-messaging", "destructive"),
    "numbers.lookup": ("sent-analytics", "state_changing"),
    "onboarding.auto_charge.set": ("sent-onboarding", "state_changing"),
    "onboarding.business.submit": ("sent-onboarding", "state_changing"),
    "sender_profiles.create": ("sent-profile-provisioning", "state_changing"),
    "sender_profiles.delete": ("sent-profile-provisioning", "destructive"),
    "sender_profiles.update": ("sent-profile-provisioning", "state_changing"),
    "templates.create": ("sent-templates", "state_changing"),
    "templates.delete": ("sent-templates", "destructive"),
}


def openai_interface(catalog: dict[str, Any]) -> dict[str, Any]:
    """Build consistent portable and Codex presentation from listing metadata."""
    fields = {
        "displayName": "display_name", "shortDescription": "short_description",
        "longDescription": "long_description", "developerName": "developer_name",
        "category": "category", "capabilities": "capabilities",
        "websiteURL": "website_url", "supportURL": "support_url",
        "privacyPolicyURL": "privacy_policy_url", "termsOfServiceURL": "terms_of_service_url",
        "defaultPrompt": "default_prompts",
    }
    return {
        **{target: catalog.get(source) for target, source in fields.items()},
        "logo": "./assets/logo.svg", "composerIcon": "./assets/logo.svg",
    }


class MetadataError(ValueError):
    """Raised when canonical repository metadata is missing or malformed."""


@dataclass(frozen=True)
class ToolMetadata:
    owner: str
    mutation: str
    confirmation_required: bool


@dataclass(frozen=True)
class RepositoryMetadata:
    version: str
    skills: tuple[str, ...]
    tools: dict[str, ToolMetadata]

    @property
    def tools_by_owner(self) -> dict[str, set[str]]:
        grouped: dict[str, set[str]] = {}
        for name, tool in self.tools.items():
            grouped.setdefault(tool.owner, set()).add(name)
        return grouped

    @property
    def confirmation_tools(self) -> dict[str, str]:
        return {
            name: tool.owner
            for name, tool in self.tools.items()
            if tool.confirmation_required
        }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise MetadataError(f"could not read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise MetadataError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MetadataError(f"{path}: root must be an object")
    return value


def load_listing(root: Path) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """Resolve shared copy and featured skill prompts for each listing."""
    shared = root / "adapter-sources" / "shared"
    skills = _read_json(shared / "skills.json")
    required = {"description", "display_name", "short_description", "default_prompt", "examples"}
    for name, fields in skills.items():
        if not isinstance(fields, dict) or set(fields) != required:
            raise MetadataError(f"skills.json: {name} requires {sorted(required)}")
        for key, value in fields.items():
            if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
                raise MetadataError(f"skills.json: {name}.{key} must be a non-empty single line")

    catalog = _read_json(shared / "marketplace.json")
    featured = catalog.pop("featured_skills", None)
    if (not isinstance(featured, list) or not 1 <= len(featured) <= 3
            or any(not isinstance(name, str) or name not in skills for name in featured)
            or len(set(featured)) != len(featured)):
        raise MetadataError("marketplace.json: featured_skills must list 1..3 distinct skill IDs")
    if "default_prompts" in catalog:
        raise MetadataError("marketplace.json: select featured_skills to generate default_prompts")
    catalog["default_prompts"] = [skills[name]["default_prompt"] for name in featured]
    for field in ("description", "short_description", "long_description", "chatgpt_description", "marketplace_description"):
        text = catalog.get(field)
        if not isinstance(text, str) or not text.strip():
            raise MetadataError(f"marketplace.json: {field} must be a non-empty string")
        catalog[field] = text.replace("$skill_count", str(len(skills)))
    return catalog, skills


def load_repository_metadata(root: Path) -> RepositoryMetadata:
    package = root / "packages" / "sent"
    plugin = _read_json(package / "plugin.json")
    version = plugin.get("version")
    if not isinstance(version, str) or not version.strip():
        raise MetadataError("packages/sent/plugin.json: version must be a non-empty string")

    skill_root = package / "skills"
    if not skill_root.is_dir():
        raise MetadataError("packages/sent/skills: directory is missing")
    skills = tuple(
        sorted(
            path.name
            for path in skill_root.iterdir()
            if path.is_dir() and (path / "SKILL.md").is_file()
        )
    )
    if not skills:
        raise MetadataError("packages/sent/skills: no canonical skills discovered")

    surface_path = package / "public-surface.json"
    surface = _read_json(surface_path)
    if set(surface) != {"schema_version", "tools"} or surface.get("schema_version") != 1:
        raise MetadataError(f"{surface_path}: expected schema_version 1 and tools")
    raw_tools = surface.get("tools")
    if not isinstance(raw_tools, dict) or not raw_tools:
        raise MetadataError(f"{surface_path}: tools must be a non-empty object")

    tools: dict[str, ToolMetadata] = {}
    for name, value in raw_tools.items():
        if not isinstance(name, str) or not name or not isinstance(value, dict):
            raise MetadataError(f"{surface_path}: every tool entry must be a named object")
        if set(value) != {"owner", "mutation", "confirmation_required"}:
            raise MetadataError(f"{surface_path}: {name} has unsupported or missing fields")
        owner = value.get("owner")
        mutation = value.get("mutation")
        confirmation = value.get("confirmation_required")
        if owner not in skills:
            raise MetadataError(f"{surface_path}: {name} owner {owner!r} is not a canonical skill")
        if mutation not in MUTATION_CLASSES:
            raise MetadataError(f"{surface_path}: {name} has invalid mutation class {mutation!r}")
        if not isinstance(confirmation, bool):
            raise MetadataError(f"{surface_path}: {name} confirmation_required must be boolean")
        if mutation == "read_only" and confirmation:
            raise MetadataError(f"{surface_path}: read-only tool {name} cannot require mutation confirmation")
        if mutation != "read_only" and not confirmation:
            raise MetadataError(f"{surface_path}: {name} must require confirmation under the independent safety policy")
        tools[name] = ToolMetadata(owner, mutation, confirmation)

    for name, (owner, mutation) in REQUIRED_CONFIRMATION_TOOLS.items():
        if tools.get(name) != ToolMetadata(owner, mutation, True):
            raise MetadataError(f"{surface_path}: {name} must retain its owner, mutation class, and confirmation under the independent safety policy")

    return RepositoryMetadata(version=version, skills=skills, tools=tools)


CLAUDE_OVERLAY = Path("adapter-sources") / "claude" / "overlay.yaml"


@dataclass(frozen=True)
class ClaudeOverlay:
    withheld_tools: dict[str, str]
    edits: dict[str, tuple[tuple[str, str], ...]]


def load_claude_overlay(root: Path, metadata: RepositoryMetadata) -> ClaudeOverlay:
    """Load the Claude-only tool withholding and text edits applied to claude-plugins/sent."""
    import yaml

    class UniqueKeyLoader(yaml.SafeLoader):
        """PyYAML keeps the last of two equal keys; here that would drop a whole block of edits unnoticed."""

        def construct_mapping(self, node, deep=False):  # type: ignore[override]
            seen: set[Any] = set()
            for key_node, _ in node.value:
                # Merge keys (`<<: *anchor`) are flattened by the parent and have no constructor here;
                # a non-scalar key is malformed and is left for the parent to report.
                if key_node.tag == "tag:yaml.org,2002:merge" or not isinstance(key_node, yaml.ScalarNode):
                    continue
                key = self.construct_object(key_node, deep=deep)
                if key in seen:
                    raise yaml.constructor.ConstructorError(
                        "while constructing a mapping", node.start_mark,
                        f"found duplicate key {key!r}", key_node.start_mark,
                    )
                seen.add(key)
            return super().construct_mapping(node, deep=deep)

    path = root / CLAUDE_OVERLAY
    try:
        raw = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeyLoader)
    except (OSError, yaml.YAMLError) as exc:
        raise MetadataError(f"could not read {CLAUDE_OVERLAY}: {exc}") from exc
    if not isinstance(raw, dict) or set(raw) != {"withheld_tools", "edits"}:
        raise MetadataError(f"{CLAUDE_OVERLAY}: expected exactly withheld_tools and edits")

    withheld = raw["withheld_tools"]
    if not isinstance(withheld, dict) or not withheld:
        raise MetadataError(f"{CLAUDE_OVERLAY}: withheld_tools must be a non-empty mapping")
    for name, reason in withheld.items():
        if name not in metadata.tools:
            raise MetadataError(f"{CLAUDE_OVERLAY}: withheld tool {name!r} is not in the canonical public surface")
        if not isinstance(reason, str) or not reason.strip():
            raise MetadataError(f"{CLAUDE_OVERLAY}: withheld tool {name} needs a reason")

    raw_edits = raw["edits"]
    if not isinstance(raw_edits, dict):
        raise MetadataError(f"{CLAUDE_OVERLAY}: edits must be a mapping of adapter paths")
    edits: dict[str, tuple[tuple[str, str], ...]] = {}
    for relative, entries in raw_edits.items():
        target = PurePosixPath(str(relative))
        if target.is_absolute() or ".." in target.parts or not target.parts:
            raise MetadataError(f"{CLAUDE_OVERLAY}: edit path {relative!r} must stay inside the Claude adapter")
        if not isinstance(entries, list) or not entries:
            raise MetadataError(f"{CLAUDE_OVERLAY}: {relative} needs a non-empty list of edits")
        pairs = []
        for index, entry in enumerate(entries, 1):
            if (not isinstance(entry, dict) or set(entry) != {"find", "replace"}
                    or not isinstance(entry["find"], str) or not entry["find"]
                    or not isinstance(entry["replace"], str)):
                raise MetadataError(f"{CLAUDE_OVERLAY}: {relative}#{index} needs string find and replace")
            pairs.append((entry["find"], entry["replace"]))
        # Two spellings of one path (`./skills/x` and `skills/x`) normalise to the same key, and the
        # second would silently replace the first.
        if str(target) in edits:
            raise MetadataError(f"{CLAUDE_OVERLAY}: edit path {relative!r} collides with an earlier entry for {target}")
        edits[str(target)] = tuple(pairs)
    return ClaudeOverlay(withheld_tools=dict(withheld), edits=edits)
