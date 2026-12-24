#!/usr/bin/env python3
"""Generate shared listings, skill metadata, READMEs and host adapters."""

from __future__ import annotations

import argparse
import filecmp
import json
import shutil
import tempfile
from pathlib import Path
from string import Template

import yaml

from repository_metadata import (
    CLAUDE_COMMAND_SKILLS,
    ClaudeOverlay,
    RepositoryMetadata,
    load_claude_overlay,
    load_listing,
    load_repository_metadata,
    openai_interface,
)


ROOT = Path(__file__).resolve().parents[1]
MCP_URL = "https://mcp.sent.dm/mcp"
GENERATED_TREES = (
    Path("skills"),
    Path("assets"),
    Path("plugins/sent"),
    Path("claude-plugins/sent"),
)
GENERATED_FILES = (
    Path("README.md"),
    Path("packages/sent/README.md"),
    Path("packages/sent/plugin.json"),
    Path("chatgpt-app-submission.json"),
    Path("plugin.json"),
    Path("mcp.json"),
    Path("public-surface.json"),
    Path(".agents/plugins/marketplace.json"),
    Path(".claude-plugin/marketplace.json"),
)


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, value: dict) -> None:
    data = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def copy_tree(source: Path, destination: Path) -> None:
    shutil.copytree(
        source,
        destination,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
    )


def reset_tree(path: Path, output_root: Path) -> None:
    resolved_root = output_root.resolve()
    resolved_parent = path.parent.resolve()
    if resolved_root != resolved_parent and resolved_root not in resolved_parent.parents:
        raise RuntimeError(f"refusing to replace path outside output root: {path}")
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def apply_claude_overlay(claude_root: Path, overlay: ClaudeOverlay, public_surface: dict) -> None:
    tools = {name: tool for name, tool in public_surface["tools"].items() if name not in overlay.withheld_tools}
    write_json(claude_root / "public-surface.json", {**public_surface, "tools": tools})
    for relative, edits in overlay.edits.items():
        path = claude_root / relative
        if not path.is_file():
            raise RuntimeError(f"Claude overlay target does not exist: {relative}")
        text = path.read_text(encoding="utf-8")
        for index, (find, replace) in enumerate(edits, 1):
            matches = text.count(find)
            if matches != 1:
                raise RuntimeError(f"Claude overlay edit {relative}#{index} matched {matches} times; expected exactly 1")
            text = text.replace(find, replace)
        path.write_text(text, encoding="utf-8")


def render_skill_files(package: Path, skills: dict[str, dict[str, str]]) -> None:
    """Only the frontmatter and UI fields are generated. Preserve workflow bodies verbatim."""
    for name, fields in skills.items():
        skill = package / "skills" / name
        path = skill / "SKILL.md"
        source = path.read_text(encoding="utf-8")
        _, separator, body = source.partition("\n---\n")
        if not source.startswith("---\n") or not separator:
            raise ValueError(f"{path}: missing frontmatter delimiters")
        frontmatter = yaml.safe_dump(
            {"name": name, "description": fields["description"]},
            allow_unicode=True, sort_keys=False, width=float("inf"),
        )
        text = f"---\n{frontmatter}---\n{body}"
        if text != source:
            path.write_text(text, encoding="utf-8")
        ui = skill / "agents" / "openai.yaml"
        ui.parent.mkdir(exist_ok=True)
        values = "".join(
            f"  {key}: {json.dumps(fields[key], ensure_ascii=False)}\n"
            for key in ("display_name", "short_description", "default_prompt")
        )
        ui.write_text("interface:\n" + values, encoding="utf-8")


def render_readme(
    shared: Path, manifest: dict, skills: dict[str, dict[str, str]],
    metadata: RepositoryMetadata, overlay: ClaudeOverlay, *, repository: bool = False, claude: bool = False,
) -> str:
    columns = ["Skill", "Use for"]
    if repository:
        columns.append("Example searches and requests")
    columns.append("Path")
    rows = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    tools = []
    by_owner = metadata.tools_by_owner
    withheld = set(overlay.withheld_tools)
    for name, fields in skills.items():
        link = f"skills/{name}/SKILL.md"
        cells = [f"`{name}`", fields["short_description"]]
        if repository:
            cells.append(fields["examples"])
        cells.append(f"[`{link}`]({link})")
        rows.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
        names = by_owner.get(name, set())
        if claude:
            names = names - withheld
        if names:
            label = fields["display_name"].replace("|", "\\|")
            if name == "sent-agents":
                label += " (when enabled)"
            tools.append(f"| {label} | " + ", ".join(f"`{tool}`" for tool in sorted(names)) + " |")

    standard = set(metadata.tools)
    hosted = standard - withheld
    active = hosted if claude else standard
    agents = by_owner["sent-agents"]
    development = (shared / "development.md").read_text(encoding="utf-8") if repository else ""
    skills_install = ""
    if not claude:
        instructions = (shared / "skills-install.md").read_text(encoding="utf-8").strip()
        skills_install = " " + Template(instructions).substitute(repository=manifest["repository"])
    template = Template((shared / "README.md").read_text(encoding="utf-8"))
    interface = manifest["extensions"]["com.openai"]["interface"]
    return template.substitute(
        description=manifest["description"], repository=manifest["repository"],
        support=interface["supportURL"], privacy=interface["privacyPolicyURL"], terms=interface["termsOfServiceURL"],
        endpoint=MCP_URL, skill_count=len(skills),
        skill_table="\n".join(rows), tool_table="\n".join(["| Skill | Tools |", "|---|---|", *tools]),
        base_count=len(active - agents), total_count=len(active),
        claude_base=len(hosted - agents), claude_total=len(hosted),
        development=development, skills_install=skills_install,
    ).rstrip() + "\n"


def build(output_root: Path, source_root: Path = ROOT) -> None:
    commands = source_root / "adapter-sources" / "claude" / "commands"
    shared = source_root / "adapter-sources" / "shared"
    metadata = load_repository_metadata(source_root)
    claude_overlay = load_claude_overlay(source_root, metadata)
    marketplace, skills = load_listing(source_root)
    mismatch = set(metadata.skills) ^ skills.keys()
    if mismatch:
        raise ValueError(f"skills.json and package skill IDs differ: {sorted(mismatch)}")

    # --check builds an isolated copy, including files with hand-written sections.
    package = output_root / "packages" / "sent"
    if source_root != output_root:
        copy_tree(source_root / "packages" / "sent", package)
    portable_manifest = read_json(package / "plugin.json")
    portable_mcp = read_json(package / "mcp.json")
    public_surface = read_json(package / "public-surface.json")
    version = metadata.version
    endpoint = portable_mcp["mcpServers"]["sent"]["url"]
    if endpoint != MCP_URL:
        raise RuntimeError(f"unexpected Sent MCP URL: {endpoint}")

    interface = openai_interface(marketplace)
    portable_manifest.update(
        description=marketplace["description"], keywords=marketplace["keywords"], homepage=marketplace["website_url"],
    )
    portable_manifest.setdefault("extensions", {}).setdefault("com.openai", {})["interface"] = interface
    write_json(package / "plugin.json", portable_manifest)

    submission = read_json(source_root / "chatgpt-app-submission.json")
    submission["app_info"].update(
        display_name=marketplace["display_name"], subtitle=marketplace["short_description"],
        description=marketplace["chatgpt_description"],
    )
    write_json(output_root / "chatgpt-app-submission.json", submission)
    render_skill_files(package, skills)

    readme_args = (shared, portable_manifest, skills, metadata, claude_overlay)
    (output_root / "README.md").write_text(render_readme(*readme_args, repository=True), encoding="utf-8")
    (package / "README.md").write_text(render_readme(*readme_args), encoding="utf-8")

    root_skills = output_root / "skills"
    root_assets = output_root / "assets"
    reset_tree(root_skills, output_root)
    reset_tree(root_assets, output_root)
    copy_tree(package / "skills", root_skills)
    copy_tree(package / "assets", root_assets)
    write_json(output_root / "plugin.json", portable_manifest)
    write_json(output_root / "mcp.json", portable_mcp)
    write_json(output_root / "public-surface.json", public_surface)

    codex_root = output_root / "plugins" / "sent"
    claude_root = output_root / "claude-plugins" / "sent"
    reset_tree(codex_root, output_root)
    reset_tree(claude_root, output_root)

    copy_tree(package / "skills", codex_root / "skills")
    copy_tree(package / "assets", codex_root / "assets")
    copy_tree(package / "skills", claude_root / "skills")
    copy_tree(package / "assets", claude_root / "assets")
    command_root = claude_root / ".claude" / "commands"
    command_root.mkdir(parents=True)
    for command, name in CLAUDE_COMMAND_SKILLS.items():
        path = commands / f"{command}.md"
        template = path.read_text(encoding="utf-8")
        placeholder = '"$short_description"'
        if template.count(placeholder) != 1:
            raise ValueError(f"{path}: expected exactly one {placeholder} placeholder")
        short = json.dumps(skills[name]["short_description"], ensure_ascii=False)
        (command_root / path.name).write_text(template.replace(placeholder, short), encoding="utf-8")
    shutil.copy2(package / "README.md", codex_root / "README.md")
    (claude_root / "README.md").write_text(render_readme(*readme_args, claude=True), encoding="utf-8")
    for adapter_root in (codex_root, claude_root):
        shutil.copy2(package / "LICENSE", adapter_root / "LICENSE")
        write_json(adapter_root / "public-surface.json", public_surface)
    apply_claude_overlay(claude_root, claude_overlay, public_surface)

    common = {
        "name": "sent",
        "version": version,
        "description": portable_manifest["description"],
        "author": portable_manifest["author"],
        "homepage": portable_manifest["homepage"],
        "repository": portable_manifest["repository"],
        "license": portable_manifest["license"],
        "keywords": portable_manifest["keywords"],
    }
    codex_manifest = {
        **common,
        "skills": "./skills/",
        "mcpServers": "./.mcp.json",
        "interface": interface,
    }
    adapter_mcp = {
        "mcpServers": {
            "sent": {
                "type": "http",
                "url": endpoint,
            }
        }
    }
    write_json(codex_root / ".codex-plugin" / "plugin.json", codex_manifest)
    write_json(codex_root / ".mcp.json", adapter_mcp)

    claude_manifest = {
        **common,
        "documentationUrl": marketplace["website_url"],
        "supportUrl": marketplace["support_url"],
        "privacyPolicyUrl": marketplace["privacy_policy_url"],
        "termsOfServiceUrl": marketplace["terms_of_service_url"],
        "commands": "./.claude/commands",
        "skills": "./skills",
        "mcpServers": "./.mcp.json",
    }
    write_json(claude_root / ".claude-plugin" / "plugin.json", claude_manifest)
    write_json(claude_root / ".mcp.json", adapter_mcp)

    write_json(
        output_root / ".agents" / "plugins" / "marketplace.json",
        {
            "name": "sent",
            "interface": {"displayName": marketplace["display_name"]},
            "plugins": [
                {
                    "name": "sent",
                    "source": {"source": "local", "path": "./plugins/sent"},
                    "policy": {
                        "installation": "AVAILABLE",
                        "authentication": "ON_INSTALL",
                    },
                    "category": marketplace["category"],
                }
            ],
        },
    )
    write_json(
        output_root / ".claude-plugin" / "marketplace.json",
        {
            "name": "sent",
            "owner": portable_manifest["author"],
            "metadata": {
                "description": marketplace["marketplace_description"],
                "version": version,
            },
            "plugins": [
                {
                    "name": "sent",
                    "source": "./claude-plugins/sent",
                    "description": portable_manifest["description"],
                    "category": marketplace["category"],
                }
            ],
        },
    )


def compare_tree(expected: Path, actual: Path) -> list[str]:
    if not actual.exists():
        return [f"missing generated tree: {actual.relative_to(ROOT)}"]
    comparison = filecmp.dircmp(expected, actual)
    errors: list[str] = []
    prefix = actual.relative_to(ROOT)
    errors.extend(f"missing generated path: {prefix / name}" for name in comparison.left_only)
    errors.extend(f"unexpected generated path: {prefix / name}" for name in comparison.right_only)
    errors.extend(f"type mismatch: {prefix / name}" for name in comparison.common_funny)
    for name in comparison.common_files:
        if not filecmp.cmp(expected / name, actual / name, shallow=False):
            errors.append(f"generated file differs: {prefix / name}")
    for name, child in comparison.subdirs.items():
        errors.extend(compare_tree(expected / name, actual / name))
    return errors


def check() -> None:
    with tempfile.TemporaryDirectory(prefix="sent-adapters-") as temp_dir:
        expected_root = Path(temp_dir)
        build(expected_root)
        errors: list[str] = []
        for relative in GENERATED_TREES:
            errors.extend(compare_tree(expected_root / relative, ROOT / relative))
        skill_files = [
            path.relative_to(expected_root)
            for name in ("SKILL.md", "agents/openai.yaml")
            for path in (expected_root / "packages/sent/skills").glob(f"*/{name}")
        ]
        for relative in (*GENERATED_FILES, *skill_files):
            expected = expected_root / relative
            actual = ROOT / relative
            if not actual.exists():
                errors.append(f"missing generated file: {relative}")
            elif expected.read_bytes() != actual.read_bytes():
                errors.append(f"generated file differs: {relative}")
        if errors:
            raise SystemExit(
                "Adapter drift detected:\n- " + "\n- ".join(errors)
                + "\nEdit copy in adapter-sources/shared/ and run python3 scripts/generate_adapters.py."
            )
    print("Generated listings, READMEs, skill metadata and adapters match their sources.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if generated files drift")
    args = parser.parse_args()
    if args.check:
        check()
    else:
        build(ROOT)
        metadata = load_repository_metadata(ROOT)
        print(f"Generated repository-root, Codex, and Claude packages for sent {metadata.version}.")


if __name__ == "__main__":
    main()
