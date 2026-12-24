## Developer workflow

Edit listing fields in [marketplace.json](adapter-sources/shared/marketplace.json) and skill descriptions and prompts in [skills.json](adapter-sources/shared/skills.json). Change shared sections in the [README template](adapter-sources/shared/README.md). The generator updates all four READMEs, the portable package, the ChatGPT listing and both host adapters.

The [portable package](packages/sent) follows [Agent Plugins 1.0.0](https://agent-plugins.org/). The repository root, [Codex](plugins/sent) and [Claude Code](claude-plugins/sent) use the same skill workflows. Edit those workflows below the frontmatter in `packages/sent/skills/<name>/SKILL.md`. Put routing examples in `evals/<name>.yaml` and update the `sent` dispatcher when routing changes.

Run Claude Code locally from the repository root.

```bash
claude --plugin-dir ./claude-plugins/sent
```

Regenerate the package and check for drift.

```bash
python3 -m pip install -r requirements-dev.txt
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

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for the public-data policy, [`docs/PUBLIC_RELEASE.md`](docs/PUBLIC_RELEASE.md) for the release checklist, and [`SECURITY.md`](SECURITY.md) for security reporting.
