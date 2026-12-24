#!/usr/bin/env python3
"""Exercise directory checks on the actual release files, without a network."""

import io
import json
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path

import check_release as release
from check_mcp_catalog import directory_findings


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        paths = [p.relative_to(release.ROOT) for p in release.validate.repository_files()]
        cls.portable = release.package_files(paths, release.PORTABLE)
        cls.claude = release.package_files(paths, release.CLAUDE)
        cls.submission = release.validate.load_json(release.ROOT / "chatgpt-app-submission.json")
        cls.notes = release.validate.load_json(release.ROOT / "adapter-sources/openai/release-notes.json")

    def build(self):
        return release.openai_zip(self.portable, self.notes, self.submission)

    def test_reproducible_upload(self):
        data = self.build()
        self.assertEqual(data, self.build())
        release.check_openai(data)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(set(archive.namelist()), set(self.portable) - {"public-surface.json"} | {"PROVENANCE.md"})
            self.assertNotIn("extensions", json.loads(self.portable["mcp.json"])["mcpServers"]["sent"])
            auth = json.loads(archive.read("mcp.json"))["mcpServers"]["sent"]["extensions"]["com.openai"]["auth"]
            self.assertEqual(auth["client"], {"mode": "dcr"})
            self.assertEqual(auth["registrationUrl"], "https://mcp.sent.dm/oauth/register")
            ext = json.loads(archive.read("plugin.json"))["extensions"]["com.openai"]
            cases = ext["review"]["test_cases"]
            for kind, key in (("positive", "test_cases"), ("negative", "negative_test_cases")):
                for actual, original in zip(cases[kind], self.submission[key], strict=True):
                    self.assertEqual(actual["prompt"], original["user_prompt"])
                    self.assertEqual(actual["expected_behavior"], original["expected_output"])
            self.assertEqual(ext["publication"]["release_notes"], self.notes[release.validate.VERSION])

    def test_invalid_uploads(self):
        with zipfile.ZipFile(io.BytesIO(self.build())) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}
        invalid_packages = [
            ("plugin.json", lambda p: p.update(keywords=["extra"] * 26), "25 keywords"),
            ("overlay", lambda p: p.update(apps="./.app.json"), "apps or hooks"),
            ("overlay", lambda p: p["review"].update(test_credentials="forbidden"), "review fields"),
            ("overlay", lambda p: p["review"]["test_cases"]["positive"].pop(), "5 positive"),
            ("overlay", lambda p: p["interface"].update(defaultPrompt=["one", "one"]), "unique"),
            ("overlay", lambda p: p["interface"].update(logo="./assets/missing.svg"), "Missing ZIP asset"),
            ("server", lambda s: s.update(headers={"X-Test": "test"}), "OAuth DCR"),
            ("server", lambda s: s["extensions"]["com.openai"]["auth"].pop("tokenUrl"), "OAuth DCR"),
            ("server", lambda s: s["extensions"]["com.openai"]["auth"].update(type="none"), "OAuth DCR"),
            ("hooks/hooks.json", None, "Unexpected OpenAI ZIP file"),
            (".app.json", None, "Unexpected OpenAI ZIP file"),
            ("skills/../escape.md", None, "Unexpected OpenAI ZIP file"),
        ]
        for part, change, reason in invalid_packages:
            with self.subTest(part=part, reason=reason):
                files = original.copy()
                if change:
                    name = "mcp.json" if part == "server" else "plugin.json"
                    document = json.loads(files[name])
                    if part == "overlay":
                        change(document["extensions"]["com.openai"])
                    elif part == "server":
                        change(document["mcpServers"]["sent"])
                    else:
                        change(document)
                    files[name] = json.dumps(document).encode()
                else:
                    files[part] = b"{}"
                output = io.BytesIO()
                with zipfile.ZipFile(output, "w") as archive:
                    for name, data in files.items():
                        archive.writestr(name, data)
                with self.assertRaisesRegex(ValueError, reason):
                    release.check_openai(output.getvalue())

    def test_missing_release_notes_and_discovery_drift(self):
        with self.assertRaisesRegex(ValueError, "release notes"):
            release.openai_zip(self.portable, {}, self.submission)
        with self.assertRaisesRegex(ValueError, "authorization_endpoint"):
            release.openai_auth({"authorization_endpoint": "https://example.org/authorize"})

    def test_claude_folder(self):
        release.check_claude(self.claude)
        for name, data, reason in (
            ("README.md", b"Too short\n```\n" + b"example " * 60 + b"\n```\n", "40 words"),
            (".mcp.json", b'{"mcpServers": {}}', "hosted"),
            ("skills/sent/SKILL.md", b"---\ndescription: [one, two]\n---\n", "description"),
            ("skills/sent/SKILL.md", b"---\ndescription: test\n---\n!`npx test`", "executable"),
            ("skills/large.md", b"x" * (256 * 1024), "256 KiB"),
            ("hooks/hooks.json", b"{}", "Unexpected Claude file"),
            ("package-lock.json", b"{}", "Unexpected Claude file"),
        ):
            with self.subTest(file=name), self.assertRaisesRegex(ValueError, reason):
                release.check_claude({**self.claude, name: data})
        with self.assertRaisesRegex(ValueError, "512"):
            release.check_claude({**self.claude, **{str(i): b"" for i in range(513)}})

    def test_repository_archive_rewrites_and_links(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(release, "ROOT", Path(folder)):
            attrs = Path(folder) / ".gitattributes"
            with patch.object(release.validate, "repository_files", return_value=[attrs]):
                for rule in ("*.md export-ignore", "*.md export-subst", "*.md filter=lfs"):
                    attrs.write_text(rule)
                    with self.subTest(rule=rule), self.assertRaisesRegex(ValueError, "rewrite"):
                        release.candidate_files()
            link = Path(folder) / "linked"
            link.symlink_to(attrs)
            with patch.object(release.validate, "repository_files", return_value=[link]):
                with self.assertRaisesRegex(ValueError, "Symlink"):
                    release.candidate_files()

    def test_unreadable_plugin_files(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(release, "ROOT", Path(folder)):
            path = release.CLAUDE / "skills/test/SKILL.md"
            target = Path(folder) / path
            target.parent.mkdir(parents=True)
            for body, reason in ((b"version https://git-lfs.github.com/spec/v1", "LFS pointer"),
                                 (b"binary\x00data", "binary file"),
                                 (b"x" * (5 * release.MIB), "5 MiB")):
                target.write_bytes(body)
                with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                    release.package_files([path], release.CLAUDE)

    def test_path_portability(self):
        for path in ("con.md", ".DS_Store", "bad.", "bad ", "a:b", "sub/Thumbs.db", "__MACOSX/a",
                     "._LICENSE", "se\u200bnt", "assets/\u202efile"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Nonportable"):
                release.check_path(Path(path), {})
        seen = {}
        release.check_path(Path("skills/one"), seen)
        with self.assertRaisesRegex(ValueError, "Case collision"):
            release.check_path(Path("Skills/two"), seen)
        release.check_path(Path("café"), seen)
        with self.assertRaisesRegex(ValueError, "Case collision"):
            release.check_path(Path("cafe\u0301"), seen)

    def test_directory_findings_are_client_specific(self):
        tool = {"name": "edit", "description": "Edit an existing entry.", "title": "Edit entry",
                "annotations": {"readOnlyHint": False, "openWorldHint": False, "destructiveHint": False},
                "inputSchema": {"type": "object"}}
        self.assertFalse(directory_findings([tool], claude=False))
        self.assertIn("destructiveHint=false", directory_findings([tool], claude=True)["edit"][0])
        tool.update(title="", description="", inputSchema={"properties": {"method": {}}})
        self.assertEqual(len(directory_findings([tool], claude=False)["edit"]), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
