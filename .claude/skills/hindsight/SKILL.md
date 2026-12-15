---
name: hindsight
description: Store project conventions, decisions, and learnings for the harness2 repository in its dedicated Hindsight bank `harness2`. Use to recall context before non-trivial tasks and to retain what worked.
---

# Hindsight Memory Skill (Cloud, bank: `harness2`)

You have persistent memory via **Hindsight Cloud** at `https://hindsight.92.5.61.12.sslip.io`.
This skill is scoped to this repository: every command targets the bank **`harness2`**, which holds
knowledge about this codebase only. Do not store general or unrelated knowledge here — other projects
use their own banks.

Credentials come from `~/.hindsight/config` (`api_url`, `api_key`); never hardcode or commit them.

## Commands

### Recall memories

Use `memory recall` BEFORE starting tasks to get relevant context:

```bash
hindsight memory recall harness2 "project conventions and coding standards"
hindsight memory recall harness2 "how does the ingress pipeline work"
hindsight memory recall harness2 "what issues have we encountered before"
```

### Store a memory

Use `memory retain` to store what you learn:

```bash
hindsight memory retain harness2 "Tests run with NODE_ENV=test; the sqlite store needs a fresh tmp dir per run"
hindsight memory retain harness2 "Build failed on Node 18, works on Node 20" --context learnings
hindsight memory retain harness2 "Activity ingestion expects UTC timestamps" --context procedures
```

### Reflect on memories

```bash
hindsight memory reflect harness2 "How should I approach changes to the activity-lab ingest path?"
```

### Inspect the bank

```bash
hindsight memory list harness2 --limit 20 -o json
hindsight memory observation-tree harness2
```

Bank `harness2` currently does not exist on the server; the first `retain` creates it
(verified: a bank created by `retain` answers `200` with an empty item list until extraction
completes, and a nonexistent bank returns `404 Not found`).

## What to store here

- Project conventions: layout, build/test commands, lint and format rules, branch and PR conventions.
- Architecture decisions and their rationale, module boundaries, integration points.
- Procedure outcomes: commands that worked or failed and why, workarounds, configuration that fixed an issue.
- Bugs encountered and their solutions, performance findings, version and dependency constraints.

## What NOT to store here

- Secrets, API keys, tokens, `.env` contents.
- Personal preferences unrelated to this codebase.
- Knowledge belonging to other projects — they have their own banks.

## Best practices

1. Recall first, before planning a non-trivial change.
2. Be specific: store `npm test requires --experimental-vm-modules`, not `tests need a flag`.
3. Include the outcome, not just the action: what worked AND what did not.
4. Store immediately when you discover something durable, in one short sentence.
5. Never delete or `clear` the bank without explicit user approval.
