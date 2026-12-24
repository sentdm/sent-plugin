#!/usr/bin/env python3
"""Simulate the Sent directory packages from the working tree without uploading."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import urljoin

import yaml
from jsonschema import Draft202012Validator, ValidationError

import validate
from check_mcp_catalog import expected_catalog, review_writes

ROOT = validate.ROOT
PORTABLE = validate.PACKAGE.relative_to(ROOT)
CLAUDE = validate.CLAUDE_ADAPTER.relative_to(ROOT)
MIB = 1024 * 1024
OS_FILES = {".ds_store", "thumbs.db", "desktop.ini", "__macosx"}
DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)
ENDPOINTS = {
    "authorizationUrl": ("authorization_endpoint", "/oauth/authorize"),
    "tokenUrl": ("token_endpoint", "/oauth/token"),
    "registrationUrl": ("registration_endpoint", "/oauth/register"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_path(path: Path, seen: dict) -> None:
    for part in path.parts:
        require(part.casefold() not in OS_FILES and not part.startswith("._") and not DEVICE.fullmatch(part)
                and not any(unicodedata.category(char) in {"Cc", "Cf"} for char in part)
                and not part.endswith((" ", ".")) and not re.search(r'[<>:"/\\|?*\x00-\x1f]', part),
                f"Nonportable file name: {path}")
    for item in (path, *path.parents):
        if item != Path("."):
            previous = seen.setdefault(unicodedata.normalize("NFC", item.as_posix()).casefold(), item)
            require(previous == item, f"Case collision: {previous} and {item}")


def candidate_files() -> list[Path]:
    """Estimate GitHub archive limits from tracked and new, non-ignored files."""
    paths = []
    entries = {}
    size = 0
    with tempfile.TemporaryFile() as archive:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for file in validate.repository_files():
                path = file.relative_to(ROOT)
                require(not file.is_symlink(), f"Symlink in candidate: {path}")
                if not file.exists():  # Deleted from this working tree.
                    continue
                require(file.is_file(), f"Submodule or irregular file: {path}")
                check_path(path, entries)
                with file.open("rb") as stream:
                    require(not stream.read(64).startswith(b"version https://git-lfs.github.com/spec/"),
                            f"LFS pointer: {path}")
                size += file.stat().st_size
                require(len(entries) < 10_000 and size < 256 * MIB, "Claude repository size or entry limit")
                if path.name == ".gitattributes":
                    for line in file.read_text().splitlines():
                        if not line.strip() or line.lstrip().startswith("#"):
                            continue
                        keys = {v.split("=")[0].lstrip("-!") for v in line.split()[1:]}
                        require(not keys & {"export-ignore", "export-subst"}, f"Archive rewrite in {path}")
                        if path.is_relative_to(CLAUDE) or CLAUDE.is_relative_to(path.parent):
                            require(not keys & {"filter", "ident", "working-tree-encoding", "eol", "crlf"},
                                    f"Content rewrite in {path}")
                bundle.write(file, path.as_posix())
                paths.append(path)
        compressed = archive.tell()
    require(compressed < 50 * MIB, "Claude repository archive reaches 50 MiB")
    print(f"Repository estimate: {len(entries)} entries, {size} bytes, {compressed} bytes compressed")
    return paths


def package_files(paths: list[Path], folder: Path) -> dict[str, bytes]:
    files = {}
    for path in paths:
        if not path.is_relative_to(folder):
            continue
        name = path.relative_to(folder).as_posix()
        require((ROOT / path).stat().st_size < 5 * MIB, f"File reaches 5 MiB: {path}")
        data = (ROOT / path).read_bytes()
        require(not data.startswith(b"version https://git-lfs.github.com/spec/"), f"LFS pointer: {path}")
        require(b"\0" not in data, f"Unexpected binary file: {path}")
        data.decode("utf-8")  # Sent ships only readable text and SVG.
        files[name] = data
    for skill in validate.EXPECTED_SKILLS:
        require(f"skills/{skill}/SKILL.md" in files, f"{folder} missing skill {skill}")
    return files


def check_claude(files: dict[str, bytes]) -> None:
    require(len(files) <= 512, "Claude review hold: more than 512 files")
    manifest = json.loads(files[".claude-plugin/plugin.json"])
    require(manifest["name"] == "sent" and manifest["version"] == validate.VERSION
            and manifest["author"]["name"] == "Sent" and manifest["description"].strip(), "Claude identity")
    require(not manifest.keys() & {"experimental", "hooks", "lspServers"}, "Unexpected Claude component")
    for field, value in (("commands", "./.claude/commands"), ("skills", "./skills"), ("mcpServers", "./.mcp.json")):
        require(manifest.get(field) == value, f"Claude component path: {field}")
    require(json.loads(files[".mcp.json"]) == {"mcpServers": {"sent": {"type": "http", "url": validate.MCP_URL}}},
            "Expected the single hosted Claude MCP server without headers or commands")
    require(files.get("LICENSE", b"").strip() or manifest.get("license"), "Claude license missing")
    prose = re.sub(r"^ *(```|~~~).*?^ *\1[^\n]*$", "", files["README.md"].decode(), flags=re.M | re.S)
    require(len(re.findall(r"\b\w+\b", prose)) >= 40, "Claude README needs 40 words outside code blocks")
    for name, data in files.items():
        require(name in {"README.md", "LICENSE", "public-surface.json", ".claude-plugin/plugin.json", ".mcp.json"}
                or name.startswith(("assets/", "skills/", ".claude/commands/")), f"Unexpected Claude file: {name}")
        require(not set(Path(name).parts) & {"node_modules", ".npmrc", "uv.toml", "bunfig.toml", "hooks", ".app.json"},
                f"Review Claude dependencies or hooks in {name}")
        require(name.endswith(".svg") or len(data) < 256 * 1024, f"Claude review hold: {name} reaches 256 KiB")
        if name.endswith("/SKILL.md") or name.startswith(".claude/commands/"):
            require(data.startswith(b"---\n"), f"Missing Claude front matter: {name}")
            _, header, body = data.decode().split("---", 2)
            description = yaml.safe_load(header).get("description")
            require(isinstance(description, str) and description.strip(), f"Claude description: {name}")
            require(not re.search(r"!`|^```!", body, re.M), f"Review executable Claude instructions: {name}")


def openai_auth(discovery: dict | None = None) -> dict:
    auth = {"type": "oauth", "client": {"mode": "dcr"}}
    for key, (remote_key, path) in ENDPOINTS.items():
        auth[key] = urljoin(validate.MCP_URL, path)
        if discovery is not None:
            require(discovery.get(remote_key) == auth[key], f"Sent OAuth discovery drift: {remote_key}")
    return auth


def review_cases(submission: dict) -> dict:
    result = {"positive": [], "negative": []}
    for kind, field in (("positive", "test_cases"), ("negative", "negative_test_cases")):
        for case in submission[field]:
            item = {"description": case["description"], "prompt": case["user_prompt"],
                    "expected_behavior": case["expected_output"]}
            for key in ("tools_triggered", "expected_output_url", "file_attachment_urls"):
                if case.get(key) is not None:
                    item[key] = case[key]
            result[kind].append(item)
    return result


def openai_zip(files: dict[str, bytes], notes: dict, submission: dict) -> bytes:
    # Agent Plugins 1.0.0 disallows server extensions. Add them only to the OpenAI upload.
    plugin = json.loads(files["plugin.json"])
    mcp = json.loads(files["mcp.json"])
    extension = plugin["extensions"]["com.openai"]
    require(set(plugin["extensions"]) == {"com.openai"} and set(extension) == {"interface"},
            "Unexpected OpenAI overlay in base package")
    extension["review"] = {"test_cases": review_cases(submission)}
    require(plugin["version"] in notes, f"Add OpenAI release notes for {plugin['version']}")
    extension["publication"] = {"release_notes": notes[plugin["version"]]}
    mcp["mcpServers"]["sent"]["extensions"] = {"com.openai": {"auth": openai_auth()}}
    contents = {**files, "PROVENANCE.md": (ROOT / "PROVENANCE.md").read_bytes()}
    del contents["public-surface.json"]
    for name, obj in (("plugin.json", plugin), ("mcp.json", mcp)):
        contents[name] = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in sorted(contents.items()):
            entry = zipfile.ZipInfo(name)
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def check_openai(data: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        require(len(set(names)) == len(names) and archive.testzip() is None, "Duplicate or corrupt ZIP entry")
        seen = {}
        for name in names:
            parts = Path(name).parts
            require(name in {"plugin.json", "mcp.json", "LICENSE", "PROVENANCE.md", "README.md"}
                    or (name.startswith(("skills/", "assets/")) and not any(p.startswith(".") for p in parts)
                        and Path(name).suffix in {".md", ".yaml", ".json", ".py", ".svg"}),
                    f"Unexpected OpenAI ZIP file: {name}")
            check_path(Path(name), seen)
        require(all(f"skills/{skill}/SKILL.md" in names for skill in validate.EXPECTED_SKILLS), "Missing ZIP skill")
        plugin = json.loads(archive.read("plugin.json"))
        mcp = json.loads(archive.read("mcp.json"))
    Draft202012Validator(validate.load_json(validate.SCHEMAS / "plugin.schema.json")).validate(plugin)
    require(plugin["name"] == "sent" and plugin["version"] == validate.VERSION
            and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", plugin["version"]),
            "Expected the Sent release version in MAJOR.MINOR.PATCH format")
    require(len(plugin["keywords"]) <= 25, "OpenAI permits at most 25 keywords")
    require(all(word.strip() for word in plugin["keywords"]), "Empty discovery keyword")
    author = plugin["author"]
    require(plugin["description"].strip() and len(plugin["description"]) <= 4000
            and 0 < len(author["name"]) <= 120 and len(author.get("email", "")) <= 320
            and max(len(author["url"]), len(plugin["homepage"])) <= 2048, "OpenAI publisher or description limit")
    ext = plugin["extensions"]["com.openai"]
    require(set(ext) == {"interface", "review", "publication"}, "Unexpected OpenAI extension, apps or hooks")
    ui = ext["interface"]
    expected_ui = validate.openai_interface(validate.load_listing(ROOT)[0])
    for field, limit in (("displayName", 30), ("shortDescription", 30), ("longDescription", 4000), ("developerName", 80)):
        require(ui[field].strip() and len(ui[field]) <= limit, f"OpenAI {field} limit")
    require(ui["category"].strip() and len(ui["capabilities"]) <= 20
            and all(0 < len(v) <= 120 for v in ui["capabilities"]), "OpenAI category or capabilities")
    prompts = ui["defaultPrompt"]
    require(len(set(prompts)) == len(prompts) <= 3 and all("@" not in p and 0 < len(p) <= 128 for p in prompts),
            "Expected up to three unique OpenAI prompts without mentions")
    for key in ("logo", "composerIcon"):
        require(ui[key].startswith("./assets/") and ui[key][2:] in names, f"Missing ZIP asset: {key}")
    require(mcp == {"$schema": validate.MCP_SCHEMA_ID, "mcpServers": {"sent": {
        "type": "streamable-http", "url": validate.MCP_URL, "extensions": {"com.openai": {"auth": openai_auth()}}
    }}}, "OpenAI requires Sent OAuth DCR and no headers, credentials or other servers")
    require(ui == expected_ui, "ZIP interface differs from the shared listing")
    require(set(ext["review"]) == {"test_cases"} and set(ext["publication"]) == {"release_notes"}
            and ext["publication"]["release_notes"].strip(), "OpenAI review fields or release notes")
    cases = ext["review"]["test_cases"]
    require(set(cases) == {"positive", "negative"}, "Unexpected OpenAI case group")
    for kind, count in (("positive", 5), ("negative", 3)):
        require(len(cases[kind]) == count, f"Expected {count} {kind} review cases")
        for case in cases[kind]:
            require(case.keys() <= {"description", "prompt", "tools_triggered", "expected_behavior",
                                    "file_attachment_urls", "expected_output_url"}, "Unexpected review field")
            require(all(isinstance(case.get(k), str) and case[k].strip()
                        for k in ("description", "prompt", "expected_behavior")) and len(case["description"]) <= 4000,
                    f"Incomplete {kind} review case")
            if kind == "positive":
                tools = {name.strip() for name in case["tools_triggered"].split(",")}
                require(tools <= validate.EXPECTED_TOOLS, "Unknown review tool")
            else:
                require("tools_triggered" not in case, "Negative review case requests tools")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="keep the checked OpenAI ZIP in dist/")
    parser.add_argument("--oauth-metadata", type=Path, help="compare a saved public Sent OAuth discovery response")
    args = parser.parse_args()
    validate.main()
    if args.oauth_metadata:
        openai_auth(validate.load_json(args.oauth_metadata))
        print("Sent OAuth discovery matches the upload.")
    paths = candidate_files()
    claude = package_files(paths, CLAUDE)
    check_claude(claude)
    print(f"Claude plugin: {CLAUDE}, {len(claude)} files")
    data = openai_zip(package_files(paths, PORTABLE),
                      validate.load_json(ROOT / "adapter-sources/openai/release-notes.json"),
                      validate.load_json(ROOT / "chatgpt-app-submission.json"))
    check_openai(data)
    print(f"OpenAI ZIP: {len(data)} bytes, SHA256 {hashlib.sha256(data).hexdigest()}")
    print("OpenAI review materials: 5 positive and 3 negative cases packaged, not executed.")
    if args.write:
        target = ROOT / "dist" / f"sent-{validate.VERSION}-openai.zip"
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
        print(f"Wrote {target.relative_to(ROOT)}")
    for hosted in (False, True):
        counts = [len(expected_catalog(claude=hosted, agents=enabled)) for enabled in (False, True)]
        print(f"Expected {'hosted Claude' if hosted else 'standard'} tools without/with Agents: {counts[0]}/{counts[1]}")
    writes = review_writes(expected_catalog(claude=True, agents=True))
    if writes:
        print(f"Claude connector review: {len(writes)} writes with destructiveHint=false: {', '.join(writes)}")
    print("OpenAI review: check payment links, automatic recharge and tax ID handling against directory rules.")
    print("Local simulation only. Pending: portal validation, reviewer access, video, policy review and live tool tests.")
    print("See docs/PUBLIC_RELEASE.md before submitting.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, ValidationError, yaml.YAMLError, zipfile.BadZipFile) as exc:
        raise SystemExit(f"Release check failed: {exc}") from exc
