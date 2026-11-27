# AGENTS.md — MEDUSA Analyzer

## 1. Purpose and scope

This document provides project context and general instructions for AI agents and coding assistants working in the MEDUSA Analyzer repository.

Before analyzing, creating, modifying, or refactoring code, agents must read this document and **`code_conventions.md`**, located in the repository root. The latter defines the coding conventions, documentation, and refactoring conventions that must be followed throughout development.

The objective is not merely to produce functional code, but also to maintain architectural consistency, facilitate the evolution of the project, and preserve the scientific correctness of its analyses.

## 2. Project overview

MEDUSA Analyzer is a desktop application designed to facilitate, automate, and standardize the processing, analysis, and visualization of neurophysiological signals. It is primarily intended for researchers and professionals in biomedical engineering, neuroscience, and clinical research, regardless of their programming expertise.

Its main objective is to provide an integrated working environment in which advanced signal-processing techniques can be applied through an intuitive graphical user interface, without requiring users to develop custom code for each analysis.

The project aims to:

- Facilitate access to advanced biosignal processing and analysis methodologies.
- Standardize data organization and analysis protocols.
- Automate the processing of large collections of recordings.
- Promote scientific reproducibility by storing analysis configurations and results.
- Facilitate the exploration, interpretation, and visualization of results.
- Provide an extensible platform for incorporating new signal modalities, algorithms, and visualization tools.

MEDUSA Analyzer is part of the MEDUSA ecosystem and relies on MEDUSA Kernel as its specialized neurophysiological signal-processing and analysis engine.

## 3. Functionalities and modules

The application is organized into functional units internally referred to as **experiments (`experiments`)**. It currently includes five main experiments:

| Experiment | Directory | Functionality |
| --- | --- | --- |
| Converter | `converter/` | Converts recordings from different devices, file formats, and databases into a common format, organizing them according to a structure based on BIDS (Brain Imaging Data Structure). |
| Explorer | `explorer/` | Enables the inspection of neurophysiological recordings and their associated metadata. |
| EEG Processing | `eeg/` | Configures and executes batch EEG processing pipelines, including filtering, re-referencing, segmentation, artifact rejection, resampling, and extraction of statistical, spectral, nonlinear, and functional connectivity features. |
| Plot Features | `plot_features/` | Explores and visualizes extracted features, allowing users to define groups, select features and channels, generate different types of plots, and export figures. |
| Plot ERP | `plot_erp/` | Visualizes event-related potentials (ERPs) across different experimental conditions, channels, and groups. |

The general workflow connects recording conversion and organization with signal processing and subsequent visualization of the results. Explorer provides an independent recording inspection functionality.

The project is under active development. Currently, the processing module focuses on EEG, and the visualization modules are still under development. The architecture is intended to support future extensions to other biosignal modalities, such as MEG. Do not assume that these extensions have already been implemented.

## 4. Technologies and dependencies

MEDUSA Analyzer is developed in **Python**. Its main libraries and technologies are:

| Technology | Responsibility |
| --- | --- |
| PySide6 (Qt) | Graphical user interface, widgets, signals and slots, configuration wizards, navigation, and background task management. |
| MEDUSA Kernel | Specialized signal-processing algorithms and neurophysiological feature extraction. |
| NumPy | Array operations, signal representation, and numerical computing. |
| SciPy | Digital signal processing and scientific computing. |
| MNE-Python | Reading and converting neurophysiological recordings from different file formats. |
| pandas | Tabular data and metadata management. |
| Matplotlib and Seaborn | Scientific plotting, visualization, and figure export. |
| PyInstaller | Packaging and distribution of the application as an executable. |

Refer to `requirements.txt` for the dependencies and version requirements defined in the repository. Before introducing a new dependency, check whether the required functionality can be implemented using existing dependencies.

## 5. Project architecture

### 5.1. Separation between frontend and backend

The application maintains a strict separation between the graphical user interface and the processing logic:

- **Frontend (`medusa_analyzer/frontend/`):** PySide6-based graphical user interface, screens, widgets, navigation, experiment configuration, GUI input validation, and visualization of results.
- **Backend (`medusa_analyzer/backend/`):** data conversion, file reading and writing, signal processing, feature extraction, and scientific computation.

**Mandatory rules:**

- Backend signal-processing modules must not import PySide6 or depend on GUI components.
- Widgets and GUI event handlers must not directly implement mathematical signal-processing algorithms.
- The frontend must collect and validate configuration parameters, invoke backend functions, and present the results.
- Computationally expensive operations must run outside the main GUI thread, reusing the existing `Worker` and `QThreadPool` infrastructure where appropriate.
- The backend must be usable and testable without launching the graphical user interface.

### 5.2. Organization into experiments and screens

Each frontend experiment is located in `medusa_analyzer/frontend/experiments/` and is organized around the following components:

- `info.json`: defines the experiment and the screens that constitute its workflow.
- `defaults.json`: defines default values and configuration parameters.
- `widgets/`: contains experiment-specific Python modules implementing individual screens.

Each screen must encapsulate the logic associated with its particular workflow step. For example, EEG Processing includes screens for data loading, preprocessing, segmentation, feature selection, configuration review, and analysis execution.

All screens within the same experiment share a `state` instance to transfer data and configuration parameters. State keys, types, and semantics must remain consistent across frontend and backend consumers.

Experiment discovery, page registration, and workflow navigation must be integrated into the existing mechanisms. Do not create parallel navigation systems for new experiments.

### 5.3. Widget reuse through inheritance

**Reusing existing components is a fundamental principle of the project.** Before creating a new screen or widget, inspect the base classes available in `frontend/widgets/` and the implementations of other experiments.

When multiple screens share functionality, use a common widget that encapsulates their shared visual structure and behavior. Experiment-specific widgets must inherit from this base class and extend or override only the elements that require customization.

For example, the Load Data screens of EEG Processing, Plot Features, and Plot ERP may share a common data-loading structure while specializing file selection and validation for their respective inputs. This example illustrates the design pattern; verify the actual class names and inheritance hierarchies before modifying the code.

- Do not duplicate entire widgets to introduce minor variations.
- Do not implement general functionality in a subclass when it belongs in the base class.
- When modifying a shared class, inspect all experiments that use it and prevent regressions.
- Maintain consistent appearance and behavior across the application's tools.

### 5.4. Shared components

Reuse the application's shared mechanisms instead of developing independent alternatives:

| Component | General responsibility |
| --- | --- |
| Router | Page registration and access to application screens. |
| Navigator | Navigation between screens and workflow steps. |
| Workflow Shell | Common wizard structure and control of progression between steps (`can_continue`). |
| Worker | Execution of tasks outside the main GUI thread and communication of progress, results, and errors. |
| Validators | Validation of data, file structures, and configuration parameters. |
| Common widgets | Reusable graphical components and base classes. |
| Plots | Reusable plotting and figure-export components. |
| Utils | Shared utility functions. |

These responsibilities are indicative; inspect the actual implementations before using or modifying their interfaces.

## 6. Repository structure

The following tree provides a simplified overview of the main repository paths:

```text
MEDUSA Analyzer/
├── AGENTS.md
├── code_conventions.md
├── main.py
├── medusa_analyzer/
│   ├── main.py
│   ├── frontend/
│   │   ├── app.py
│   │   ├── experiments/
│   │   │   ├── converter/
│   │   │   ├── eeg/
│   │   │   │   ├── info.json
│   │   │   │   ├── defaults.json
│   │   │   │   └── widgets/
│   │   │   ├── explorer/
│   │   │   ├── plot_features/
│   │   │   └── plot_erp/
│   │   ├── widgets/
│   │   │   ├── plots/
│   │   │   └── workflow_shell.py
│   │   ├── validation/
│   │   ├── worker.py
│   │   └── utils.py
│   └── backend/
│       ├── converter/
│       ├── experiments/
│       │   └── eeg_run_pipeline.py
│       └── io/
├── tests/
├── sample_data/
├── tools/
├── docs/
├── requirements.txt
└── main.spec
```

This tree is illustrative rather than an exhaustive inventory. Both instruction documents are shown in their intended locations in the repository root. Verify the actual repository structure before creating files or modifying paths.

## 7. Coding and documentation conventions

**Mandatory reference: [`code_conventions.md`](./code_conventions.md).** Read the entire document before writing or refactoring code. Do not replace its instructions with generic coding conventions or assume that the following summary is exhaustive.

In particular:

- Respect the separation of concerns and the modular organization of the project.
- Follow the Single Responsibility Principle (SRP) and avoid monolithic files.
- Write module headers, docstrings, and comments in clear technical English.
- Document actual internal dependencies in Python module headers.
- Use type hints and NumPy-style docstrings.
- Document the dimensions, axes, units, inputs, and outputs of scientific computations.
- For complex refactoring tasks, follow the dependency analysis, architectural design, and contract definition phases described in `code_conventions.md`. During the scaffolding phase, do not implement complete function bodies until implementation is explicitly requested.

If the conventions file is unavailable, report its absence rather than inventing its requirements.

## 8. Agent development guidelines

### Before modifying code

1. Inspect the affected files, their dependencies, existing usages, and relevant tests.
2. Determine whether the change belongs to an individual experiment, a shared component, or the backend.
3. Check whether an existing function, class, widget, or algorithm can be reused.
4. For broad architectural or scientific changes, explain the proposed approach and affected contracts before implementing the changes, following the established refactoring protocol.

### During development

- Limit changes to the requested objective and preserve existing modifications unrelated to the task.
- Maintain the experiment structure, widget inheritance, and shared navigation and execution mechanisms.
- Prioritize MEDUSA Kernel functions and existing utilities over duplicate implementations.
- Preserve compatibility with existing interfaces, configurations, and output formats unless changing them is explicitly part of the task.
- Do not silently change algorithms, default values, units, dimensions, frequency bands, segmentation procedures, or analysis criteria. If a change affects the scientific meaning of a result, justify and document it.
- Keep names and identifiers consistent across the GUI, configuration files, backend, and visualization modules.
- Report errors and partial results explicitly; do not conceal failures behind a successful execution status.

### Before completing a task

- Review all changes and verify compliance with `code_conventions.md`.
- Run relevant tests and add or update test cases when behavior changes.
- Where applicable, verify that GUI configurations correspond to the computations actually performed and that derived outputs can be consumed by the visualization modules.
- For scientific changes, validate results against known cases or appropriate numerical references rather than relying solely on the absence of exceptions.
- Report what was changed, which tests were run, their results, and any limitations or outstanding tasks. Do not claim that a check was performed unless it was actually executed.

## 9. Running and testing the application

Refer to the current repository dependencies and documentation. The following commands correspond to the Windows PowerShell environment described in the technical report and assume that a `.venv` virtual environment has already been configured:

```powershell
# Launch the application
.\.venv\Scripts\python.exe main.py

# Run tests without displaying Qt windows
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v

# Check the consistency of installed dependencies
.\.venv\Scripts\python.exe -m pip check
```

For distribution and packaging, refer to `docs/build_windows.md`, `tools/build_windows.ps1`, and `main.spec`. Adapt commands to the available environment and do not assume that tests or builds are successful without checking their results.

## 10. Development philosophy

MEDUSA Analyzer must evolve as a single coherent, modular, maintainable, and extensible platform. Adding a new functionality should not be approached as developing an independent application within MEDUSA Analyzer, but rather as extending its existing architecture.

Ease of use must not come at the expense of transparency, reproducibility, or scientific rigor in signal processing.

**Fundamental principle: before creating new code, check whether existing code can be reused, extended, or improved, while always respecting the separation between frontend and backend.**
