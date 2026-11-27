# MEDUSA Analyzer — Code Conventions

## 1. Purpose and scope

This document defines the coding, documentation and refactoring conventions for MEDUSA Analyzer. It applies to new modules, modifications to existing code and contributions produced by human developers or AI coding agents.

The main objectives are to preserve the modular architecture of the application, prevent code duplication, maintain a strict separation between the graphical interface and scientific processing, and make the code understandable, maintainable and reusable.

## 2. Core architectural principles

### 2.1. Strict separation of concerns (SoC)

MEDUSA Analyzer is divided into two main layers:

| Layer | Location | Responsibility |
| --- | --- | --- |
| Frontend | `medusa_analyzer/frontend/` | PySide6 widgets, windows, signals and slots, event handling, workflow navigation, graphical validation and visualization. |
| Backend | `medusa_analyzer/backend/` | Data conversion, signal-processing algorithms, feature extraction, data input/output and numerical computations using MEDUSA Kernel, NumPy, SciPy, MNE and other scientific libraries. |

The following rules must be respected:

- Signal-processing modules must never import `PySide6` or depend on GUI widgets, Qt signals or graphical application state.
- Mathematical routines, filtering, segmentation and feature extraction must be implemented as GUI-independent Python functions or classes.
- GUI event handlers and slots must not implement raw signal-processing mathematics. They must collect and validate configuration, invoke the appropriate backend routines and present the results.
- Computationally expensive operations must run outside the main GUI thread. Reuse the existing `Worker` and `QThreadPool` infrastructure where applicable rather than implementing an independent execution mechanism for each experiment.
- Backend functions must be usable and testable without initializing the graphical application.

### 2.2. Organization by experiments and screens

The frontend is organized into functional units called experiments, located in `frontend/experiments/`. Each experiment contains its own screen-specific widgets and configuration files.

When adding or modifying an experiment:

- Follow the existing experiment directory structure.
- Implement each GUI screen as a separate, cohesive widget module under the corresponding experiment's `widgets/` directory.
- Use `info.json` to define the experiment and its workflow steps, and `defaults.json` to define its default configuration.
- Use the experiment's shared `state` to transfer data and configuration between workflow screens. Keep the expected keys and their meaning consistent with the existing workflow and backend contracts.
- Integrate the experiment into the existing routing, navigation and workflow infrastructure instead of creating a separate application or navigation system.

### 2.3. Widget reuse and inheritance

Before implementing a new widget, inspect the existing reusable components in `frontend/widgets/` and the widgets of other experiments.

If a screen shares functionality with an existing common widget, its experiment-specific implementation should inherit from that common widget. Shared layout, behavior and methods should remain in the base class. Subclasses should extend or override only the functionality required by the particular experiment.

For example, an EEG Load Data widget and a Plot Features Load Data widget may require different validation and input handling, but their common loading interface should be implemented once in a shared Load Data widget.

```mermaid
flowchart TD
    A[Common Load Data widget] --> B[EEG-specific Load Data widget]
    A --> C[Plot Features-specific Load Data widget]
    A --> D[Plot ERP-specific Load Data widget]
```

*Conceptual inheritance diagram; consult the repository for the actual class names and hierarchies.*

Do not copy and paste complete widgets or reimplement shared logic simply to adapt an existing screen. Reuse common components such as the Router, Navigator, Workflow Shell, Worker, validators, plots and utility functions when appropriate.

### 2.4. Modularity and granularity

- Follow the Single Responsibility Principle (SRP): each module, class and function should have a clearly defined responsibility.
- Avoid monolithic files that combine unrelated responsibilities or mix GUI state management with analytical algorithms.
- Extract cohesive functionality into appropriately located modules. Preserve the existing repository structure rather than introducing parallel layers unnecessarily.
- Use explicit type hints and predictable input/output contracts for functions and methods.
- Prefer existing MEDUSA Kernel algorithms and common project utilities over duplicating their implementations.
- Avoid excessive function decomposition and unnecessary abstraction. Modularity should improve readability, maintainability and reusability rather than increase fragmentation.
- Keep logically related operations within a single cohesive function when extracting them does not provide a clear benefit in terms of readability, testability, maintainability or reuse. A function being used only once is not, by itself, a reason to inline it or extract it.
- Avoid trivial helper functions, unnecessary wrappers and deeply nested chains of function calls. Do not create a separate helper for every intermediate step of a logical operation.
- Prefer a reasonably sized, self-contained and well-documented function over multiple small functions that unnecessarily fragment a single logical operation. Scientific processing workflows should remain easy to follow in execution order.
- Extract helper functions when they represent a distinct responsibility, encapsulate meaningful complexity, enable focused testing or provide genuine reuse. Preserve the separation between frontend and backend.
- Do not enforce arbitrary limits on function length or the number of helper functions. Evaluate granularity based on logical cohesion, clarity and practical maintainability.

## 3. Documentation standards

All newly generated or refactored Python files must follow the documentation standards below. Module headers, class and function docstrings, and inline comments must be written in clear, technical English.

### 3.1. Module-level header

Every Python module must begin with a module-level docstring describing its responsibility, its role within MEDUSA Analyzer and its internal MEDUSA dependencies.

Use the following template:

```python
"""
[Brief, one-line summary of the module's responsibility].

[Detailed description of the module's role within MEDUSA Analyzer].

Internal Dependencies:
    - medusa_analyzer.backend.[module_name]: [Purpose of import]
    - medusa_analyzer.frontend.[module_name]: [Purpose of import]
"""
```

List only the actual internal dependencies of the module, using their real import paths. If no internal dependencies exist, indicate `None`. The example paths are placeholders and do not imply that a module may import both layers. In particular, backend signal-processing modules must not depend on the frontend.

### 3.2. Function and class documentation

Use the **NumPy docstring style** consistently throughout the codebase.

Function and method documentation must include:

- A brief summary of the responsibility and behavior of the function.
- `Parameters`: parameter names, types and descriptions, when applicable.
- `Returns`: returned types and meaning, when applicable.
- `Raises`: relevant exceptions and the circumstances under which they are raised, when applicable.

Class docstrings must describe the purpose of the class and its relevant parameters and attributes using the same style. Function and method signatures must include type hints for parameters and return values.

For scientific routines, explicitly document array dimensions, axis order, units, sampling frequencies and the meaning of returned values whenever relevant. Array shapes must match the actual implementation and its callers.

Example of a documented function contract (illustrative scaffold, not an implemented algorithm):

```python
import numpy as np


def compute_band_power(
    signal: np.ndarray,
    fs: float,
    band: tuple[float, float],
) -> np.ndarray:
    """
    Compute band power for each channel within a frequency interval.

    Parameters
    ----------
    signal : np.ndarray
        Input EEG/MEG data with shape (n_samples, n_channels).
    fs : float
        Sampling frequency in Hz.
    band : tuple of float
        Lower and upper frequency bounds (f_min, f_max) in Hz.

    Returns
    -------
    np.ndarray
        Band power per channel with shape (n_channels,).
    """
    ...
```

The example uses sample-first ordering to match the continuous EEG signal layout described in the technical report. It is not a universal array convention: document and verify the layout expected by each actual routine, including epoched data and MEDUSA Kernel calls.

### 3.3. Inline comments

Write comments in English. Comments should clarify non-obvious implementation choices, scientific assumptions or behavior that is not evident from the code. Keep comments and documentation consistent with the actual implementation whenever code is modified.

## 4. Refactoring execution workflow

When asked to refactor or restructure a legacy or complex module, follow the three phases below sequentially. The initial refactoring deliverable is an architectural proposal and documented scaffold, not a full rewrite.

### Phase 1 — Architecture and dependency mapping

Before proposing code changes, inspect the target module and produce:

1. **Internal call graph:** identify which functions, methods and classes invoke one another.
2. **Critical couplings:** locate the exact places where PySide6 presentation logic intersects with EEG/MEG processing, and identify responsibilities that are unnecessarily combined.
3. **Dependencies:** list external libraries and internal MEDUSA imports; inspect the relevant shared widgets, utilities and backend routines that could be reused.

### Phase 2 — Modular refactoring blueprint

Propose a decoupled module and class architecture that resolves the couplings identified in Phase 1.

- Identify which routines should be extracted into GUI-independent backend modules.
- Identify which functionality should remain in the frontend and which shared widgets can be inherited or extended.
- Specify the responsibilities and expected interfaces of the proposed modules and classes.
- Define how the frontend will invoke the backend, using the existing worker infrastructure or an appropriate Qt worker mechanism without blocking the main GUI thread.
- Explain how the proposal fits into the existing experiment, state and navigation architecture.

### Phase 3 — Contract and documentation scaffolding

Generate only the proposed Python file structures and interface contracts for architectural review.

**Do not generate full function or method bodies in this phase.**

The scaffold must contain:

- Module-level headers documenting internal dependencies.
- Necessary imports and class/function/method signatures with complete type hints.
- Standardized English docstrings in NumPy format.
- `...` or `pass` placeholders instead of full implementations.

Do not migrate or rewrite algorithmic implementations line by line unless explicitly instructed in a subsequent prompt. This restriction applies to Phase 3 of the refactoring workflow; it does not prohibit implementation work that has been expressly requested and authorized separately.

The purpose is to allow human developers to validate architectural boundaries and interface contracts before migrating implementation logic.

## 5. Self-validation checklist

Before finalizing a contribution or refactoring proposal, verify the following:

### Architecture

- [ ] Are PySide6 imports completely isolated from EEG/MEG signal-processing modules?
- [ ] Is raw signal-processing mathematics kept outside GUI event handlers and slots?
- [ ] Does each module have a clearly defined responsibility?
- [ ] Does the proposed code respect the existing experiment and screen structure?
- [ ] Have reusable widgets, shared modules and MEDUSA Kernel functions been considered before creating new code?
- [ ] Are expensive computations kept outside the main GUI thread where applicable?
- [ ] Has excessive function decomposition and unnecessary abstraction been avoided?
- [ ] Does each extracted helper function provide a clear benefit in terms of responsibility, readability, testability, maintainability or reuse?
- [ ] Can the execution flow be understood without navigating through unnecessary layers of function calls?

### Documentation and contracts

- [ ] Does every new or refactored `.py` file begin with a module docstring detailing its actual internal MEDUSA dependencies?
- [ ] Are all module headers, docstrings and inline comments written in English?
- [ ] Are function and method signatures fully type-annotated?
- [ ] Do docstrings follow the NumPy format and document applicable parameters, return values and exceptions?
- [ ] Are scientific array dimensions, axes and units documented consistently with the real implementation?

### Refactoring workflow

- [ ] Have the call graph, critical couplings and dependencies been analyzed before proposing the refactoring?
- [ ] Has a modular architecture been proposed that preserves the existing project conventions?
- [ ] In Phase 3, have full function implementations been omitted and replaced with `...` or `pass`?

## 6. Guiding principle

New functionality must extend the existing MEDUSA Analyzer architecture rather than create an independent system within it. Prioritize reuse, clear responsibilities, explicit scientific and software contracts, and consistency with the existing codebase.

---

*Basis: the supplied `code_conventions.md`, the MEDUSA Analyzer architecture document and the technical report dated 27 November 2026. The original rules have been retained and supplemented with project-specific guidance on experiment organization, widget inheritance, shared components and worker execution. Example import paths have been adapted to the repository layout; example signatures and diagrams are illustrative, not verified public APIs.*
