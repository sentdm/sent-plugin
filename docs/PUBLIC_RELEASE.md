# Sent release checks

Run the local checks first. Record portal results, live tests and approval separately for each directory. A successful simulation leaves those steps open.

## Build and inspect the candidate

- [ ] Keep `sent` as the plugin name. Raise `version` in `packages/sent/plugin.json` above the published version. Add the matching entry in `adapter-sources/openai/release-notes.json`.
- [ ] Review the shared listing, skill descriptions and prompts in `adapter-sources/shared/`. Confirm the README catalogs link every skill and explain installation, OAuth, data use, confirmation and support.
- [ ] Regenerate and run the same checks as [CI](../.github/workflows/validate.yml). Use Claude Code 2.1.287 or later.

```bash
python3 scripts/generate_adapters.py
python3 scripts/generate_adapters.py --check
python3 scripts/check_release.py --write
python3 scripts/test_release.py
python3 scripts/test_validation_gates.py
python3 scripts/test_fixtures.py
python3 scripts/test_contracts.py
python3 scripts/test_live_contract.py
python3 scripts/test_mcp_catalog.py
for skill in packages/sent/skills/*; do skills-ref validate "$skill"; done
claude plugin validate . --strict
claude plugin validate ./claude-plugins/sent --strict
```

`check_release.py` runs `validate.py`, builds and reopens the OpenAI ZIP, checks the Claude folder and estimates repository archive limits. It includes new, non-ignored files in the working tree. Without `--write` it discards the ZIP. It never uploads, authorizes or calls a Sent tool.

- [ ] Check the public commit on the default branch. Verify license, provenance, synthetic fixtures and clean CI. Exclude credentials, private files and build artifacts. Check root discovery files and both marketplace paths. Run `npx skills add https://github.com/sentdm/sent-plugin --list` against the published source.
- [ ] Run the [freshness workflow](../.github/workflows/documentation-freshness.yml) on the release commit. Resolve drift or conflicts in the JSON report. Record skipped checks. Verify Sent's public website, support, privacy, terms, documentation and MCP URLs.
- [ ] Compare the ZIP endpoints with [Sent OAuth discovery](https://mcp.sent.dm/.well-known/oauth-authorization-server). To check a saved response, pass `--oauth-metadata /path/to/discovery.json` to `check_release.py`.
- [ ] Complete product, security, privacy and legal review. Keep reviewer access and internal findings outside the repository.

## OpenAI plugin for ChatGPT and Codex

Follow the [package guide](https://developers.openai.com/plugins/build/plugins) and [submission steps](https://developers.openai.com/plugins/deploy/submission). Check the [plugin guidelines](https://developers.openai.com/plugins/plugin-guidelines) before review.

- [ ] Confirm the owning organization, verified identity, global project and `api.apps.read` and `api.apps.write` access. Use the existing plugin for updates. Check that no review is active.
- [ ] Upload only `dist/sent-<version>-openai.zip`. Its root contains `plugin.json`, `mcp.json`, skills and assets. Local manifests stay portable. The ZIP adds the OpenAI OAuth declaration, review cases and release notes. Exclude app mappings, hooks, headers, keys, secrets and reviewer instructions.
- [ ] Check the imported name, subtitle, category, publisher, icon, starter prompts, countries and translations. Verify claims against available tools and account requirements. Resolve metadata and skill scan findings. Test instruction following, wrong-skill prompts and errors on ChatGPT desktop, mobile and Codex.
- [ ] Verify the single `sent` server at `https://mcp.sent.dm/mcp`. Serve the exact plain-text challenge at the portal URL without replacing another challenge. Connect over OAuth with dynamic client registration. Inspect the scan for missing or held tools, stale schemas, side effects, retry behavior, permissions and all three Boolean hints. Check UI origins, CSP and iframe justification if applicable.
- [ ] Review data returned by each tool against the privacy policy. Check tax IDs and restricted data in verification workflows. Review payment links and automatic recharge against the ban on digital credit sales. Confirm that each tool has a specific purpose and respects user intent.
- [ ] In Review details, supply a dedicated sample account, login URL and workspace instructions. Test access from outside the company network without MFA, emailed links or codes. Seed approved templates, a sample contact named Demo Taylor, voice and SMS numbers and recent activity.
- [ ] Run all five positive and three negative cases from `chatgpt-app-submission.json`. Compare actual tools and results. Record a walkthrough and add its accessible URL privately. Check version notes. Fix imported cases in source and rebuild the ZIP.
- [ ] Resolve required findings, complete attestations and submit. Publish only after approval. Verify the listing and install from a new conversation.
- [ ] Resubmit listing or skill edits as a complete versioned ZIP. For tool changes at the same URL and auth, rescan and preserve live schemas while updates are held. For URL or OAuth changes, keep the server key, stage the full configuration, reconnect, rescan and explicitly publish the MCP update. Plan for OAuth reconnection.

## Claude plugin bundle

Use the [plugin checklist](https://claude.com/docs/plugins/pre-submission-checklist) and the [developer portal](https://claude.ai/directory/manage).

- [ ] Select **Plugin bundle** and the exact public branch or tag. Submit only `claude-plugins/sent`. Verify the commit, path capitalization, distinctive name, publisher, version and directory links. Check for reserved names, look-alikes and invisible characters.
- [ ] Verify the GitHub archive stays below 50 MiB compressed, 256 MiB unpacked and 10,000 entries. Keep plugin files below 5 MiB. Check portable filenames and paths, regular files, case collisions, archive attributes, symlinks, submodules, LFS pointers and OS metadata.
- [ ] Keep the plugin at 512 files or fewer and non-image, non-font files below 256 KiB to avoid review holds. Check the license and at least 40 README words outside code fences. Disclose scripts, data sent, destinations and retrieved data. Use readable source and Markdown image links.
- [ ] Check `.claude-plugin/plugin.json`, `.mcp.json`, skill and command YAML and relative paths. Sent uses one HTTPS server. Check for unexpected hooks, downloads, ambient credentials and package installers. If introducing a launcher, review exact pins, lockfiles, allowed tools and registry rules before shipping.
- [ ] Compare real prompts with and without the plugin using `claude plugin eval`. Check installation, tool availability and output on every supported Claude surface.
- [ ] Run **Validate** on the exact commit. Fix blockers and refusal findings, then push and revalidate. Review warnings and policy holds separately. Track the post-submit security scan for each picked-up commit in **Versions**. Verify the published version and reinstall.

## Claude MCP connector

A separate connector submission follows the [connector checklist](https://claude.com/docs/connectors/building/review-criteria). Plugin validation cannot certify the server.

- [ ] Compare complete `tools/list` exports with `python3 scripts/check_mcp_catalog.py --directory --catalog /path/to/tools.json --client claude`. Repeat with `--agents` on an enabled account. Use `--client standard` for the OpenAI variants. The flags set expectations only.
- [ ] Expect 37 standard tools or 41 with Agents. Hosted Claude exposes 33 or 36. Verify exclusions for `sender_profiles.create`, `sender_profiles.delete`, `contacts.opt_out`, `conversations.get` and `agents.add_contacts`. Test one recipient, no MARKETING templates and organization quotas. Claude Code follows the overlay instructions on the standard server.
- [ ] Check titles, names of at most 64 characters and narrow descriptions. Split reads and writes. Reject mixed HTTP executors. Name the API in custom query descriptions. Review `readOnlyHint` for reads and `destructiveHint` for changes and deletions. Remove hidden instructions, promotional text and unrelated tool directives.
- [ ] Exercise every tool in MCP Inspector and as a Claude custom connector with authorized test data. Verify useful errors, bounded responses and data minimization. Exclude access to Claude memory, chats and user files. Confirm API ownership and domain alignment. Check for unsupported asset transfers and AI media generation.
- [ ] Provide public documentation by launch, review allowed origins for `ui/open-link` and accept applicable terms. Complete **Test & launch**. Provide test access privately if requested. Confirm listing status and any Verified-only embedded UI requirements.
