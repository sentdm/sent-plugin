# Contributing

Contributions must be suitable for a public repository and safe to distribute as an agent plugin.

## Public-data policy

Never commit:

- credentials, tokens, authorization headers, private keys, or local environment files;
- real customer, contact, message, KYC, billing, or account data;
- private repository links, internal-system names, unpublished operational procedures, or non-public roadmap details;
- local filesystem paths, private network addresses, or production-only diagnostic output;
- generated archives or operating-system metadata.

Use synthetic fixtures with reserved `example.com` addresses and fictional or reserved phone numbers. If a change is based on non-public material, rewrite it against public documentation and remove source-specific identifiers before opening a pull request.

## Development workflow

Edit shared copy in [`adapter-sources/shared/`](adapter-sources/shared/). The generator writes the repository, portable package, Codex and Claude READMEs.

| Edit | Controls |
|---|---|
| [`marketplace.json`](adapter-sources/shared/marketplace.json) | Plugin descriptions, keywords, listing URLs, ChatGPT copy and featured skills |
| [`skills.json`](adapter-sources/shared/skills.json) | Skill descriptions, display names, short descriptions, starter prompts and README examples |
| [`README.md`](adapter-sources/shared/README.md) | Shared README text, installation and FAQs |
| [`development.md`](adapter-sources/shared/development.md) | Repository-only development instructions |

The plugin `description` also opens each README. The `short_description` supplies the Codex summary and ChatGPT subtitle. Use `long_description` for Codex, `chatgpt_description` for ChatGPT and `marketplace_description` for the Claude marketplace. The generator replaces `$skill_count` with the number of skills. Pick two or three `featured_skills` by ID to reuse their default prompts. Include at least two specialist skills without MCP tools.

Keep release fields such as `version` in `packages/sent/plugin.json`. Edit ChatGPT tools, annotations, test cases and category in `chatgpt-app-submission.json`. The generator only changes the display name, subtitle and description in that file.

Tool tables and counts come from `packages/sent/public-surface.json`. Claude applies `adapter-sources/claude/overlay.yaml` to the shared content. Each text replacement must match once.

Regenerate and validate before committing.

```bash
python3 scripts/generate_adapters.py
python3 scripts/generate_adapters.py --check
python3 scripts/check_release.py
python3 scripts/test_release.py
python3 scripts/test_validation_gates.py
python3 scripts/test_fixtures.py
python3 scripts/test_contracts.py
python3 scripts/test_live_contract.py
python3 scripts/test_mcp_catalog.py
claude plugin validate . --strict
claude plugin validate ./claude-plugins/sent --strict
```

`check_release.py` runs `validate.py` and simulates both directory packages. Add notes by version in `adapter-sources/openai/release-notes.json`. See the [release checklist](docs/PUBLIC_RELEASE.md) before uploading. The Claude README omits the optional CLI steps in `adapter-sources/shared/skills-install.md`.

Commit generated files with their sources. The read-only `--check` command lists stale paths and fails CI if any differ.

## Check the MCP catalog

Compare a complete `tools/list` JSON export with the plugin using `python3 scripts/check_mcp_catalog.py --catalog /path/to/catalog.json`. Use `--client claude` for hosted Claude and `--agents` for an account with Agents access. These flags select the expected catalog. The server determines actual access.

The weekly workflow tracks the public page separately. For authenticated discovery, configure the `SENT_MCP_TOKEN` Actions secret and set `SENT_MCP_CLIENT` (`standard` or `claude`) and `SENT_MCP_AGENTS` (`true` or `false`) to match that connection. Defaults are `standard` and `false`. Without a token the job reports a skip.

Review changes to top-level argument names, types and required fields in `schemas/sent/mcp-inputs.json`. Check annotations against `chatgpt-app-submission.json`. The monitor also compares the hosted recipient limit. Run `python3 scripts/test_mcp_catalog.py` for all four combinations.

## Adding or changing a skill

1. Add an entry to `adapter-sources/shared/skills.json`. Its position determines the README order. Use `description` for routing intent, domain terms, errors and boundaries.
2. Write a `short_description` of 25 to 64 characters for the skill card, README catalog and any Claude command. Include the exact `$skill-name` in `default_prompt`.
3. Edit the workflow below the frontmatter in `packages/sent/skills/<skill-name>/SKILL.md`. For a new skill, start with frontmatter containing `name` and `description`. The generator fills both fields and writes `agents/openai.yaml`.
4. Put references and tested utilities in the skill’s `references/` and `scripts/` directories. Use synthetic fixtures.
5. Add positive, negative and overlap cases to `evals/<skill-name>.yaml`. Update the `sent` dispatcher and regenerate.
