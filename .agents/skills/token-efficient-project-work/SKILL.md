---
name: token-efficient-project-work
description: Keep repository work context-efficient by reusing maintained project docs, searching narrowly, and recording only durable decisions. Use when continuing or handing off an existing codebase task.
---

# Token-efficient project work

## Start with the source of truth

1. Read the nearest `AGENTS.md` first. Treat it as compact project memory, not a transcript.
2. Search filenames and relevant symbols before opening files. Use `rg --files` and targeted `rg` queries, then read only the sections needed for the change.
3. Reuse setup, architecture, and method notes already in `README.md` or focused docs. Link to those sections instead of copying them into prompts, code comments, or another document.
4. Ask only for information that is both missing from the repository and necessary to proceed.

## Keep memory and context small

- Keep `AGENTS.md` to stable decisions, constraints, commands, and unresolved work that a future contributor would otherwise rediscover.
- Put full setup instructions, schemas, and research methods in their natural docs. Add a short pointer from `AGENTS.md`; do not duplicate the material.
- Update memory only when a durable fact changes. Remove stale notes instead of appending a history of every action.
- When delegating, pass the goal, relevant paths, constraints, and expected output only. Do not paste whole files when a path and targeted excerpt will do.

## Prefer the smallest adequate change

Use the simplest code and fewest dependencies that meet the requirement. Reuse existing functions and formats before adding a framework, abstraction, generated copy, or new document. Keep code review and validation proportional to the change, while preserving correctness and security.
