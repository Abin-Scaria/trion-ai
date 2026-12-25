# TRION AI — repository instructions

## Mission
Build a Windows-first personalized system diagnostic assistant. Its value is evidence-based investigation, per-device baselines and verified troubleshooting history, not another Task Manager.

## Start here
Read PROJECT_CONTEXT.md, REQUIREMENTS.md, ARCHITECTURE.md, TECH_STACK.md, ML_STRATEGY.md, AI_AGENT.md, SECURITY.md, ROADMAP.md, DECISIONS.md and PROGRESS.md before implementation. Treat requirements and security constraints as authoritative; record conflicts and ask the owner before changing scope. These are proposed designs, not existing code.

## First session
Inspect only the workspace and relevant tool versions (Python, Node, npm, Git, OS). Do not assume Python 3.12 or a D drive exists. Report environment, blockers, proposed file tree, dependencies, test plan and Phase 1 acceptance criteria. Stop for owner approval before creating application code or installing dependencies. Do not implement later phases without approval.

## Engineering rules
- Prefer small, reviewable changes; inspect existing files and preserve user edits. Never reset or overwrite unrelated work.
- Python: typed functions, explicit units, timezone-aware UTC timestamps, structured errors, dependency injection for telemetry and clocks. TypeScript: strict mode, accessible UI, explicit loading/error/stale states.
- Separate collection, persistence, ML, diagnostics and presentation. Avoid unnecessary frameworks or premature microservices.
- Use real telemetry for the product; fixtures and synthetic data only for labeled tests/demos. Never invent evaluation results.
- Test using mocks for OS-dependent behavior; handle unavailable sensors and access-denied processes. Run relevant tests/lint/build and report actual results, including failures and skipped checks.
- Follow SECURITY.md: local-only by default, read-only diagnostics, no arbitrary shell tools, no secrets or private telemetry in Git or remote AI prompts. Ask before network uploads, installations, elevated operations or destructive changes.
- Update PROGRESS.md and DECISIONS.md after each phase; document run commands, limitations and changes. Do not claim completion without evidence.
- Explain major code and ML decisions so the owner can discuss them in interviews. Do not silently change the stack or product scope.
