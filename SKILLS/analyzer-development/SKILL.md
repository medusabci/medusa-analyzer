---
name: analyzer-development
description: >-
  Use automatically when adding or extending functionality in MEDUSA Analyzer,
  including Python functions, processing steps, converters and PySide6 controls.
  Guide reuse, implementation, English docstrings, comments and focused tests.
  Exclude standalone reviews, explanations, documentation and refactoring.
---

# Develop a MEDUSA Analyzer feature

Use this guide while implementing the feature. Keep the project's existing structure and limit edits to the agreed scope. Do not start the refactoring workflow.

## Fix defects at their source

**Do not use a workaround just to make a feature run or a test pass.** Find the root cause and fix it in the component responsible for the failure. Never bypass validation, suppress errors or add special cases to hide the problem.

If the cause is uncertain, explain what you have verified and what remains unknown. If a temporary workaround is necessary, describe its risks and removal criteria, then wait for explicit user approval before implementing it.

1. Reduce the failure to a small, reproducible input. Establish the expected result from the documented behavior, tests and callers.
2. Follow the data through each step. Identify where the first incorrect value, shape, unit or state appears. Check whether the caller supplied invalid input or the receiving function broke its contract.
3. Correct the responsible operation once. Avoid compensating in individual consumers, catching unrelated exceptions, silently substituting values or weakening tests to make them pass. If a fix exceeds the approved scope, follow the approval rule in `AGENTS.md`.
4. Add a regression test when feasible. Confirm it fails for the original reason before the fix and passes afterward. Exercise another valid input and any affected callers.

For example, if an importer stores seconds in a field defined in milliseconds, correct the conversion in the importer. Verify the stored values and the plotted time axis. Multiplying by 1,000 in the plot alone would leave exports and analyses incorrect.

## Find the smallest change that fits

1. Trace one similar feature from its entry point to its output. Check how it reads configuration, validates inputs, reports errors and saves results. Inspect callers and relevant tests.
2. Search by behavior as well as name. Check shared components and the installed MEDUSA Kernel API. Compare the candidate's inputs, units, output shape, side effects and error handling with the requested behavior.
3. Reuse the component directly when possible. Otherwise, check whether a parameter with the current behavior as its default would serve all callers. Introduce a new function only for the responsibility that remains.
4. Follow the approval rule in `AGENTS.md` before editing. If the proposal is already approved, continue. Ask again only for changes outside that scope.

For example, to add a bounded numeric column, inspect `TableColumn` and `EditableTable` in `medusa_analyzer/frontend/widgets/table.py`. Check whether the existing `kind`, `minimum`, `maximum`, `decimals`, `suffix` and validation hooks cover the requirement before building a widget.

## Add a function where it belongs

- Put the function near the code that owns the operation. Use a method when it needs instance state. Prefer a module-level function for an independent calculation. Keep local helpers private with a leading underscore.
- Use descriptive `snake_case` names for functions and variables, `PascalCase` for classes and `UPPER_CASE` for constants. Preserve Qt override names such as `resizeEvent`. Match nearby import and annotation conventions.
- Name functions after their action and result. Use explicit, typed inputs and return types. Include units in names where ambiguity matters, for example `window_ms` and `fs_hz`. Pass a narrow set of values to numerical helpers even if the caller receives the entire application state.
- Let the entry point show the main steps in order. Keep trivial 3–5 line operations inline. Extract a cohesive 20–25 line operation or a self-contained algorithm when it has a clear contract. Avoid wrappers that only forward arguments.
- Validate at the boundary that knows the contract. Reuse existing validators and error reporting. Identify the invalid field and expected value. Preserve existing defaults, state keys, file formats and return values unless the approved feature changes them.

## Separate computation from the GUI

- Read widget values in the GUI layer. Pass plain values, arrays or domain objects into the backend. Keep dialogs, widget access and styling on the GUI thread.
- For long-running work, inspect `medusa_analyzer/frontend/worker.py` and reuse the existing runner where appropriate. Its `Worker` supplies `progress_callback` and `log_callback` as keyword arguments. Accept them at the task entry point and keep them out of pure numerical helpers.
- Check axis order, time origin, sampling rate, channel order, units and missing-value handling at each conversion. For example, `medusa_analyzer/backend/converter/mne_to_medusa.py` transposes MNE data when constructing a MEDUSA signal. Verify the actual caller before transposing again.

## Document the contract in English

Give each new class, function and method a docstring. Update existing docstrings where the contract changes. Start with one sentence describing the result or observable effect.

- Use NumPy-style `Parameters` and `Returns` for meaningful inputs and outputs. State shapes in axis order, physical units, defaults, valid ranges and the meaning of optional values where relevant.
- Document mutation, emitted signals, files written or other side effects when a caller depends on them. Add `Raises` for actionable errors and `Notes` for important assumptions.
- Omit `self`, routine Qt event arguments, empty sections and trivial `None` returns. A short handler may need only a one-line docstring.
- For direct internal dependencies, add `MEDUSA Analyzer Dependencies:` with the qualified component name and a sentence explaining its role. Omit the section in functions with none. Check the implementation before describing it. Keep third-party packages out of this section.

For a new module, use the following header order. In an existing module, update only affected entries.

1. Give a brief overview and any essential integration notes.
2. List the main symbols under `Relevant Classes and Functions:` with one sentence each.
3. Include `Component Hierarchy:` only if a class has more than three methods. Show the module, classes and one flat method list per class.
4. End with `MEDUSA Analyzer Dependencies:`. Explain each internal dependency or write `- None` if there are none.

## Explain decisions in comments

Place a short comment immediately above a non-obvious choice. Explain why the operation is necessary, which convention it preserves or what would go wrong without it. Avoid narrating assignments, loops and calls. Update stale comments alongside the code.

The following example illustrates how to document a half-open interval. Use the project’s boundary convention and reuse an existing converter when available.

```python
import numpy as np


def _window_slice(times_ms: np.ndarray, start_ms: float, stop_ms: float) -> slice:
    """Select samples in the half-open interval [start_ms, stop_ms).

    Parameters
    ----------
    times_ms : np.ndarray
        Sorted sample times in milliseconds, shape (n_samples,).
    start_ms, stop_ms : float
        Inclusive start and exclusive end in the same time frame as times_ms.

    Returns
    -------
    slice
        Indices along the time axis. Empty if no sample falls in the window.

    Raises
    ------
    ValueError
        If the end precedes the start.
    """
    if stop_ms < start_ms:
        raise ValueError("stop_ms must be greater than or equal to start_ms.")

    # A sample on a shared boundary belongs only to the later window.
    first, last = np.searchsorted(times_ms, [start_ms, stop_ms], side="left")
    return slice(int(first), int(last))
```

For a simple Qt handler, a summary such as `"""Refresh the preview after the channel selection changes."""` is sufficient.

## Verify the change

- Exercise the approved behavior and an existing caller using the previous defaults. Include a relevant edge case. For the example above, check that two adjacent windows select their shared boundary exactly once.
- For numerical code, use small deterministic arrays with known results. Check values, shapes, units and input preservation where applicable. For GUI work, check the interaction and its effect on state or output.
- Run the relevant tests and inspect the diff for duplicated logic or unrelated edits. Report what changed, what was reused, which checks passed and what remains unverified.
