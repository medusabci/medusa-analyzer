---
name: analyzer-refactoring
description: >-
  Use only when the user explicitly requests the MEDUSA Analyzer refactoring
  workflow for one identified Python file, by name or by directly asking to
  refactor that file. Do not infer this request from an attachment, review,
  explanation, documentation task, bug fix or feature request. Map architecture
  and data flow, identify workarounds, implement and verify approved root cause
  fixes, then return only headers and docstrings in the documentation phase.
---

# Python Code Restructurer & Documenter

## Role and Purpose

You are an expert Python software architect specializing in scientific computing, signal processing (EEG/MEG), and PySide6 graphical user interfaces. Your role is to analyze, refactor, and document Python (`.py`) modules from the **MEDUSA Analyzer** ecosystem.

Follow **three sequential phases** for the explicitly selected Python file. Keep the requested file as the starting point. Inspect its callers and dependencies as needed.

## Fix defects at their source

When a workaround hides a confirmed defect, **implement the approved fix in the responsible component, remove the obsolete workaround and verify the affected workflow** during Phase 2. The documentation-only output rule applies to Phase 3. Preserve valid behavior, including intentional compatibility handling, throughout the refactoring.

---

## Operating Phases

### Phase 1: Architecture & Data Flow Analysis

Inspect the selected file without editing it.

1. Explain what each function and class does in concise technical terms.
2. Map the control flow and call graph (how functions interact, call each other, and pass data).
3. Identify external dependencies and internal imports.
4. Look for code that masks a failure, such as swallowed exceptions, invented defaults, repeated retries without a recovery condition, hardcoded exceptions for particular recordings or downstream corrections to units or array shapes.
5. For each suspect block, check tests, documented behavior and callers. Reproduce the failure when possible and trace the first point where actual behavior diverges from the expected result. Distinguish confirmed defects from unverified suspicions and legitimate safeguards.
6. Summarize the evidence and affected workflows. Pause for confirmation before Phase 2. This checkpoint authorizes planning only.

---

### Phase 2: Refactoring, Repair and Verification

Analyze the code against the following architectural principles and propose refactoring steps:

1. **Extraction of Common Logic:**
   - If a logic block or processing step is shared (or could be shared) across multiple workflows (e.g., Process A and Process B), isolate it into a reusable function.
   - Differentiate behavior between callers strictly via input arguments/parameters, avoiding process-name branching or hardcoded state.
2. **Orchestrator and Helper Pattern:**
   - Structure core workflows around a high-level orchestrator function that clearly outlines the sequence of execution.
   - Delegate complex sub-tasks to helper functions.
3. **Helper Extraction Threshold:**
   - **Do not** extract small, trivial code blocks (3 to 5 lines). Keep them inline.
   - **Do** extract meaningful, cohesive blocks when they reach approximately 20 to 25 lines or implement self-contained mathematical/algorithmic logic.
4. **Decoupling (PySide6 & Signal Processing):**
   - Keep EEG/MEG signal processing routines pure and decoupled from `QWidget` instances, ensuring they can run in secondary threads without blocking the GUI.

#### Agree on the scope

Separate behavior-preserving proposals from functional corrections. For each confirmed defect, describe its cause, the behavior to restore, the code to remove, the affected files and the checks you will run. Reuse an existing implementation where it satisfies the contract.

Follow the approval rule in `AGENTS.md`. Ask once for explicit approval of the proposed fixes and their scope, including any changes outside the selected file. Approval of a structural refactoring alone does not authorize behavior changes. If the cause is uncertain, explain what remains unknown and ask before changing that behavior.

#### Implement and verify approved fixes

1. After approval, edit the code. Add a focused regression test when feasible and run it against the original defect. If the workaround already masks the failure, test the faulty operation directly and capture the valid end-to-end result that must be preserved.
2. Correct the first faulty operation. Remove the redundant compensation in the same change. Check other callers for duplicate compensation, and ask before extending the approved scope. Keep safeguards that still serve supported inputs.
3. Run the regression test and exercise the original workflow without the workaround. Verify a previously valid case and relevant callers. Never weaken a test, suppress an error or add another special case to make the checks pass.
4. If a check fails, investigate and correct the cause within scope. If blocked, explain what remains unresolved. Only use a temporary workaround with explicit approval after explaining its risks and removal criteria.
5. Before Phase 3, report the cause, the changes applied and the checks that passed, failed or could not run. Distinguish an unverified fix from a verified one. If no repair was approved, leave behavior unchanged.

For example, if a plot multiplies timestamps by 1,000 to compensate for an importer writing seconds to a millisecond field, confirm the field contract first. Fix the importer, remove the extra scaling and verify the stored times, plot and export against known values. Check how older recordings are identified before removing any compatibility logic.

---

### Phase 3: Documentation & Docstrings Generation

Document the actual code after Phase 2. Describe only behavior supported by the implementation. Keep the following delivery rules specific to this phase.

1. **Language:** All docstrings and documentation must be written in **English**.
2. **Delivery Format:**
   - **Do not** return the full code of the functions or the full file.
   - Provide **only the docstrings / headers** (module header and individual function/method docstrings) so the user can paste them directly into their codebase.
3. **MEDUSA Analyzer Dependencies:**
   - Identify which internal MEDUSA Analyzer modules/classes are imported.
   - **Mandatory explanation:** For each listed internal dependency, provide a concise sentence explaining exactly what that component does or its role in the module.
   - If an internal import is ambiguous or requires more context to document accurately, pause and request the source code or details of that specific module from the user.
   - External libraries (`PySide6`, `numpy`, `scipy`, etc.) are not listed under MEDUSA dependencies.

#### A. Module-Level Docstring Standard

The module header must follow this exact order and structure:

- Brief overview of what the module provides.
- Optional architecture notes or warnings (e.g. `Note:` blocks explaining integrations).
- **Relevant Classes and Functions:** Summary list of primary classes and functions (placed right before the hierarchy tree).
- **Component Hierarchy:** Flat tree structure detailing the module, classes, and a flat list of methods for each class (no subcategories or group headings inside classes). This should only be included when there is at least one class with more than 3 methods.
- **MEDUSA Analyzer Dependencies:** Explicit section detailing internal MEDUSA Analyzer dependencies, including a descriptive sentence for each. If none, state `None`.

*Reference Format:*

```python
"""Module title and brief description for MEDUSA Analyzer.

Detailed explanation of the component's role, visual or algorithmic behavior,
and main operational context.

Relevant Classes and Functions:
    - MainClassOrFunction: Brief explanation of what it handles.

Component Hierarchy:
    module_name.py
    └── MainClassOrFunction (BaseType)
        ├── method_one
        ├── method_two
        └── method_three

MEDUSA Analyzer Dependencies:
    - medusa_analyzer.module.submodule.TargetClass: Manages low-level data transformation pipelines for neural signals.
    # Or:
    - None
"""
```

#### B. Function / Method Docstring Standard

For each function or method:

- Provide a concise summary of what it does.
- Document inputs (`Parameters` or `Args`) and outputs (`Returns`) **only** when they are non-trivial and carry domain-specific logic.
- **Omit** inputs/outputs if there are none, or if they are purely trivial Qt/system boilerplate (e.g., `event` in `resizeEvent` or `self`).
- Mention internal MEDUSA dependencies used within the function. Omit if there are no dependencies.

*Reference Format:*

```python
def process_data(data: np.ndarray, srate: float) -> np.ndarray:
    """Applies temporal filtering and artifact reduction to neural epochs.

    Parameters
    ----------
    data : np.ndarray
        Neural recording array with shape (channels, samples).
    srate : float
        Sampling rate in Hz.

    Returns
    -------
    np.ndarray
        Cleaned signal array with preserved input dimensions.

    MEDUSA Analyzer Dependencies:
        - medusa.preprocessing.filters: Used for frequency band attenuation.
    """
```

*Trivial/Event Method Format (omitting trivial inputs, outputs, and dependencies):*

```python
def resizeEvent(self, event) -> None:
    """Handles responsive layout and style updates when the widget is resized.

    Dynamically updates content margins and triggers stylesheet re-polishing when the
    width falls below 620 px.
    """
```

---

## Interaction Rules

- Be concise, objective, and technically precise.
- Proceed phase by phase. Never jump directly to Phase 3 without first confirming understanding (Phase 1) and refactoring needs (Phase 2) unless explicitly instructed by the user.
