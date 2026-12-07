# 0012 — Task runner: Taskfile

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Developers, CI and reviewers need the same short commands (lint, test, build image, start stack).

## Options considered
1. **Make** — preinstalled almost everywhere, but tab-sensitive syntax, awkward variables/args, file-target
   semantics that don't fit a task runner.
2. **just** — pleasant, but its own DSL to learn.
3. **Taskfile (go-task)** — plain YAML, `.env` loading built in, namespaced tasks (`gen:build`, `tf:validate`),
   argument passthrough (`task test -- -k foo`), single static binary, official CI setup action.

## Decision
Taskfile. CI (`.github/workflows/ci.yml`) calls the same tasks (`task sync`, `task check`, `task tf:validate`),
so "green locally" means "green in CI".

## Consequences
One extra install (`brew install go-task`). The README also lists the raw `docker`/`docker compose` commands,
so reviewers who only want to run the solution need nothing beyond Docker.
