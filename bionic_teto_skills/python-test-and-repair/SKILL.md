---
name: python-test-and-repair
description: Diagnose Python errors and test failures, repair code with minimal changes, and verify behavior with the project's existing unittest or pytest setup and Ruff when available.
---

# Python Test and Repair

## Before testing
1. Inspect the project root, README, `pyproject.toml`, `pytest.ini`, `setup.cfg`, requirements files, and existing test layout when present.
2. Check `git status --short`; do not overwrite or remove user changes.
3. Identify the project's intended Python interpreter and virtual environment. On Windows, use the existing environment if present; do not assume a global Python installation is the project interpreter.
4. Inspect the relevant source and test files before editing.

## Diagnose first
- Reproduce the issue with the narrowest relevant test or command.
- Read the complete relevant traceback and test output. Locate the underlying cause rather than patching only the last visible error.
- Separate pre-existing failures from regressions introduced by a new change whenever baseline results are available.
- If failure details are missing, ask for the traceback or use available project tools to gather them; do not invent results.

## Test and repair loop
1. Make the smallest fix that addresses the root cause.
2. Run a syntax check on the changed Python file when appropriate, for example `python -m py_compile path/to/module.py`.
3. Run focused tests first, using the project's existing runner. Examples, only when appropriate for that repository:
   - `python -m pytest path/to/test_file.py`
   - `python -m unittest path.to.test_module`
   - `python -m unittest discover`
4. Run Ruff on changed files if Ruff is already available and configured, for example `python -m ruff check path/to/module.py`. Use the project's configured lint command when it differs.
5. Run a broader test suite only when practical and safe. Avoid running deployment, destructive integration, or externally connected tests without approval.
6. Read every result. If a repair causes another failure, diagnose and correct it; do not repeatedly change unrelated code.

## Dependency and command safety
- Do not install, upgrade, or remove packages without asking the user first.
- Do not run scripts whose side effects are unclear. Inspect them before execution.
- Never dump `.env` files, credentials, or private environment-variable values into output.
- Do not change tests simply to hide a real bug, skip failing cases without justification, or weaken assertions to obtain a green result.
- In the Teto project, treat `hands.py` as a guarded desktop-control utility, not a test runner. Do not run desktop actions unless the user specifically requested them and all confirmation/failsafe protections remain enabled.

## Final report
Report:
- Root cause, or the best-supported current diagnosis.
- Files changed and why.
- Exact test/lint/syntax commands actually executed.
- Pass/fail results, including failures that existed before the fix when known.
- Any untested paths, unavailable dependencies, or remaining risks.
