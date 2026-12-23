# AGENTS.md — MEDUSA Analyzer

## Reuse existing code first

- Trace the closest working example from its caller to its implementation. Check the relevant tests and search for existing functions, widgets, validators, data models, workers and MEDUSA Kernel routines before writing code.
- Prefer calling or configuring an existing component. If it almost fits, consider a small, backward-compatible extension and check all affected callers. Add a new implementation only when the existing ones cannot meet the requirement. Explain the gap briefly.
- Keep one implementation of shared logic. Pass differences as explicit arguments. Avoid copied code, branches on process names and hardcoded application state.

## Fix defects at their source

- Reproduce the failure when possible and trace it to the first point where actual behavior diverges from the expected behavior. Fix the responsible component and check its callers.
- Never hide a defect by swallowing exceptions, bypassing validation, inventing defaults or adding special cases downstream just to make a workflow run.
- If the root cause is unclear or the fix falls outside the approved scope, explain the evidence and ask before proceeding. Use a temporary workaround only with explicit approval and state its limitations.
- Verify the original failure with a regression test when feasible and check that previously valid inputs still work.

## Ask before adding or changing functionality

- Inspect the repository and prepare a proposal first. Before making edits that add functionality or change existing behavior, summarize what will change, what you will reuse, what you need to add and any impact on existing users or saved data.
- Ask the user to confirm the proposal and **wait for explicit approval**. This applies even when the initial request names the feature. A request to investigate, a suggestion or silence does not count as approval.
- Cover the whole proposed change in one question. Once approved, proceed within that scope without asking about each function or file. If the user has already approved that exact proposal, proceed directly.
- If a new requirement or an unexpected behavior change emerges, pause that part and ask about the difference. Leave unrelated improvements untouched.
- Read-only analysis and documentation-only edits do not require feature approval. Keep the separate checkpoints of the refactoring workflow.

## Select the appropriate skill

Resolve paths from the repository root. Loading a skill never authorizes a behavior change.

### Explicit refactoring of one Python file

Load [analyzer-refactoring](skills/analyzer-refactoring/SKILL.md) **only** when the user explicitly invokes the refactoring workflow and identifies one specific `.py` file. A direct request such as “Vamos a refactorizar `medusa_analyzer/frontend/router.py`” or “Usa `$analyzer-refactoring` con `router.py`” qualifies if the file is unambiguous.

If the target is missing or ambiguous, ask which file to use before starting. Follow the three phases and their confirmation points. The final deliverable consists of headers and docstrings only.

Never infer this request from a file attachment, a review, an explanation, a documentation request, a bug fix or the need to edit existing code.

### Adding or extending functionality

Automatically consult [analyzer-development](skills/analyzer-development/SKILL.md) when adding a feature or extending existing functionality. Use it as a coding and documentation guide. Apply it to the approved implementation without starting the three-phase workflow.

If a task explicitly includes both workflows, keep their scopes separate. Approval of a refactoring proposal does not approve a feature. For other tasks, apply the repository rules without automatically loading either skill.

## Python conventions

- Write module headers, docstrings, comments and technical documentation in English.
- Keep EEG/MEG processing independent of PySide6 widgets. Keep numerical routines pure and update widgets on the GUI thread.
- Let a high-level function show the workflow. Delegate cohesive subtasks and self-contained algorithms to helpers.
- Keep trivial blocks of about 3–5 lines inline. Consider extracting cohesive blocks around 20–25 lines. Reuse an existing helper even for a short operation.
- Keep the diff focused on the request. Verify the affected behavior and report what you tested and any remaining uncertainty.
- Before closing a task, review `git diff` and `git status --short` to identify every Python file added by the task, including untracked files. Check each new module header against [analyzer-development](skills/analyzer-development/SKILL.md), including the required sections and `Component Hierarchy:` when applicable.
