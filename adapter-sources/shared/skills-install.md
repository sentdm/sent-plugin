The Skills CLI also lets you install individual skills.

### Install skills with the Skills CLI

List the available skills without installing them.

```bash
npx skills add $repository --list
```

Install `sent` for help choosing a skill.

```bash
npx skills add $repository --skill sent
```

For example, install three skills to build an agent, schedule messages and diagnose delivery failures.

```bash
npx skills add $repository \
  --skill sent-agents \
  --skill sent-messaging \
  --skill messaging-performance-analyzer
```

Install all skills.

```bash
npx skills add $repository --skill '*'
```
