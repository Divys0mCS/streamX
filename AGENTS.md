# Repository instructions for engineering agents

## Mission
Build a web-first, authorized-media OTT platform incrementally. Support movies, episodic series, and eventually synchronized watch rooms and live broadcasts. This is an educational engineering project, not a production service or a clone of a proprietary platform. Use only self-created, public-domain or explicitly licensed assets; do not extract streams, credentials, keys or protected content from third-party services.

## Source of truth
Read `README.md`, `docs/ARCHITECTURE.md`, `docs/REQUIREMENTS.md`, `docs/TECH_STACK.md`, `docs/ROADMAP.md`, `docs/DATABASE.md`, `docs/API_SPECIFICATION.md`, `docs/SECURITY.md`, `docs/TESTING.md`, `docs/DECISIONS.md` and `docs/PROGRESS.md`. The Eraser diagram is a conceptual reference; the repository documents govern implementation. Report conflicts and prefer the smaller, secure, testable scope; do not silently change decisions. Proposed contracts may be revised through a documented decision before implementation.

## Scope control
- Initial authorization: Phase 0 only. Implement one named milestone at a time; initial task is P0.1. Later phases and milestones require explicit user instruction. Do not treat a roadmap as permission to implement everything.
- Inspect the existing repository and environment first. Preserve existing user work; do not reset, overwrite, delete, or force-push unrelated changes. If an existing architecture conflicts with this package, report the conflict and propose an incremental approach.
- Keep app code, media delivery, and real-time control separate. Use HTTP for media segments; WSS for control events. Start local and modular; no microservices, Kafka, Kubernetes or paid cloud services by default.
- Do not create external accounts, deploy publicly, provision paid infrastructure, publish media, push changes or access real user data without explicit authorization. Do not bypass device or platform security controls. No secrets in source, logs, fixtures or reports.
- Use supported, mutually compatible dependency versions, pin reproducible dependencies and commit lockfiles when applicable. Do not invent installed tools or pretend commands ran. Never silently downgrade security controls to make tests pass.
- Prefer clear readable code, typed interfaces, bounded inputs, explicit errors, migrations, and automated tests. Do not claim unfinished stubs or mocks are completed production features. Use mocks only where explicitly appropriate and label them.
- Document commands for Windows PowerShell and a POSIX shell where practical. Prefer Docker Compose for reproducible services later; use minimal native tools for Phase 0.

## Execution protocol
1. Read instructions and inspect `git status`, project tree, runtime versions and availability of relevant tools; avoid scanning unrelated directories.
2. State the active milestone, plan, acceptance criteria and assumptions. Proceed with reversible local work; ask only for a genuine blocker or consequential authorization.
3. Implement only that milestone; keep changes focused. Run relevant tests and lint/type checks. Never hide failures or fabricate results.
4. Update `docs/PROGRESS.md`, relevant documentation and decisions; include exact commands, actual outcomes, limitations and what remains. A test not run is not a pass.
5. Stop at the milestone boundary. Provide a concise handoff report with changed files, reproduction instructions, architecture explanation, evidence, blockers and proposed next milestone. Do not advance automatically. Do not commit or push unless asked.

## Usage-efficient execution policy

- Minimize token consumption, reasoning overhead and tool calls.
- Inspect only files directly relevant to the current task.
- Reuse existing code, architecture, dependencies and validation evidence.
- Avoid redundant repository scans and repeated successful tests.
- Run targeted tests during implementation and consolidated regressions at checkpoints.
- Batch related operations wherever practical.
- Avoid unnecessary refactoring, abstractions and dependencies.
- Generate screenshots only when essential. No recordings unless requested.
- Keep documentation updates minimal.
- Avoid lengthy progress messages and completion reports. Keep final reports under 300 words where practical and cover changes, test results, blockers and Git status.
- Stop investigating noncritical blockers after reasonable attempts.
- Do not execute unrelated tasks or expand milestone scope.
- Preserve security, correctness and data integrity.

## Git identity

Before committing in streamX, verify that both `git var GIT_AUTHOR_IDENT` and `git var GIT_COMMITTER_IDENT` show `Divys0mCS <242837493+Divys0mCS@users.noreply.github.com>` for commits authorized under the repository owner's identity. Verify the authenticated GitHub account separately before repository operations that require authentication. Preserve legitimate collaborator and AI attribution. Never rewrite history or force-push to change attribution.

## Definition of done
Acceptance criteria met with evidence; documented reproducible setup; no known critical security defects in the implemented scope; no exposed secrets; user-facing errors handled; tests actually run or an explicit blocker recorded. Explain what the user should manually verify, then stop.
