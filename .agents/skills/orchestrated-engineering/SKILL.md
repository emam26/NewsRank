---
name: orchestrated-engineering
description: Coordinate non-trivial engineering or research work through one accountable lead and small, independent sub-agent tasks when delegation improves speed or review quality.
---

# Orchestrated engineering

## Lead agent owns the result

The primary agent is the orchestrator. It owns the request, repository inspection, scope, architecture, integration, final verification, user updates, and final delivery. It keeps one concise task brief and one source of truth for decisions.

## Delegate only useful slices

- Use sub-agents for substantial, independent work such as a data-protocol audit, a focused implementation in separate files, or an independent review. Keep small or tightly coupled changes with the lead.
- Give each sub-agent a bounded deliverable, relevant file paths, constraints, and a clear read-only or edit scope. Share only the context needed for that slice.
- When the brief and paths are sufficient, spawn with `fork_turns="none"` and pass only that brief; use full history only when earlier conversation materially changes the task.
- Avoid concurrent edits to the same files. The lead resolves disagreements and integrates results; sub-agent output is evidence to review, not automatic approval.
- For ML or research work, ask for primary-source checks, leakage and validity risks, and explicit uncertainty. Do not ask agents to invent citations or results.
- Do not delegate external side effects such as publishing, messaging, or pushing unless the user authorized that exact action.

## Integrate and verify

Review each contribution against the original request and repository guidance. Check interfaces and assumptions between slices, then run the smallest relevant verification that gives useful evidence. Report what was delegated, what was integrated, and any remaining limitation without claiming unobserved test or benchmark results.

## Preserve user time and local data

Do browser, terminal, and repository work directly when tools permit. Ask the user only for steps that require their login, legal acceptance, device interaction, or unavailable permissions. Keep secrets, credentials, private data, and generated local state out of commits. If commit or push cadence is requested, inspect staged changes and make small, reviewable updates at sensible milestones.
