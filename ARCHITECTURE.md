# MEDUSA Analyzer: Project Structure and Architecture

MEDUSA Analyzer follows a modular architecture developed in Python, designed to facilitate maintainability, code reuse, and the incorporation of new features without requiring substantial changes to the rest of the application.

## 1. Separation Between Frontend and Backend

The project is divided into two main layers, separating the graphical user interface from the processing logic:

- **Frontend:** contains all elements related to the graphical user interface (GUI), developed using PySide6 (Qt). It includes the different screens, visual components, navigation systems, input validation, analysis configuration, and result visualization.
- **Backend:** contains the data processing logic, analysis algorithms, conversion functions, file reading and writing operations, and result generation. It primarily relies on MEDUSA Kernel and scientific Python libraries such as NumPy, SciPy, and MNE.

This separation allows the graphical interface to be modified without altering the processing algorithms, and enables existing analysis methods to be updated or new ones to be incorporated without necessarily modifying the user interface. It also facilitates backend testing independently of the GUI.

## 2. Experiment-Based Organization

The frontend is organized into functional units internally referred to as **experiments (`experiments`)**. Each experiment represents an independent tool or feature within MEDUSA Analyzer:

- `converter`: conversion and organization of recordings.
- `eeg`: EEG signal processing and analysis.
- `plot_features`: visualization of extracted features.
- `plot_erp`: visualization of event-related potentials.
- `explorer`: exploration of recordings and metadata.

Each experiment is further divided into modules corresponding to the individual screens that make up its workflow. For example, the EEG processing experiment is organized into the following stages:

| Stage | Functionality |
| --- | --- |
| Load Data | Loading, validation, and selection of recordings. |
| Preprocessing | Configuration of signal preprocessing. |
| Segmentation | Definition of epochs and experimental conditions. |
| Features | Selection and configuration of analysis parameters. |
| Report | Review and storage of the configuration. |
| Run Experiment | Execution of the analysis protocol. |

```mermaid
flowchart TD
    A[Load Data] --> B[Preprocessing]
    B --> C[Segmentation]
    C --> D[Features]
    D --> E[Report]
    E --> F[Run Experiment]
    F --> G[Backend: processing and analysis]
```

Each screen has its own widget and encapsulates the logic associated with that stage. All screens within the same experiment share a common state (`state`), allowing information and configuration settings to be passed between stages.

In the EEG workflow, the Report step writes a JSON representation of the shared `state` to `config.json` in the results directory before advancing to Run Experiment. The file records the input paths and the selected preprocessing, segmentation, and feature extraction settings. Keeping `config.json` with the results makes it possible to review the settings and repeat the analysis using the original recordings.

In addition, each experiment has two configuration files:

- **`info.json`:** defines the experiment information, its screens, and the organization of its workflow.
- **`defaults.json`:** specifies the default configuration values and parameters.

The experiment discovery system uses these definitions to build the pages and register their routes. This approach facilitates the incorporation of new experiments without requiring changes to the overall application architecture.

## 3. Widget Reuse Through Inheritance

One of the fundamental principles of MEDUSA Analyzer development is **to avoid code duplication through the reuse of common components and object-oriented programming**.

Many experiments share similar functionality, although each may have specific requirements. For example, both an EEG processing experiment and a result visualization experiment require a data loading screen (*Load Data*).

Rather than implementing these screens entirely from scratch, a common widget is defined to provide the shared visual structure and functionality. Each experiment then implements its own widget by inheriting from the base class and extending or overriding the methods that need to be adapted.

```mermaid
flowchart TD
    A[Load Data: common widget]
    A --> B[EEG Processing: Load Data]
    A --> C[Plot Features: Load Data]
    A --> D[Plot ERP: Load Data]
```

*Conceptual diagram of widget reuse through inheritance; it does not necessarily represent the exact class names used in the repository.*

This approach offers several advantages:

- Reduced code duplication.
- Visual and functional consistency across experiments.
- Centralized bug fixes and improvements.
- Easier development of new modules.
- Reduced maintenance effort.

**Whenever possible, general functionality should be implemented in the common widget, reserving experiment-specific widgets for their particular requirements.** Before creating a new component, check whether an existing component can be reused or extended.

## 4. Common Modules and Components

In addition to the experiments, MEDUSA Analyzer includes shared components that provide functionality across the entire application:

| Component | Functionality |
| --- | --- |
| **Router** | Registration of screens and management of access to the different application pages. |
| **Navigator** | Management of navigation between the different stages of an experiment. |
| **Workflow Shell** | Common workflow structure and control of progression between screens through mechanisms such as `can_continue`. |
| **Worker** | Execution of computationally expensive tasks outside the GUI thread using `QThreadPool`, with signals for progress, logging, results, errors, and completion. |
| **Validators** | Validation of files, data structures, and user-provided configurations. |
| **Widgets** | Reusable graphical components and base classes for experiment screens. |
| **Plots** | Common components for generating, customizing, and exporting scientific plots. |
| **Utils** | General-purpose utility functions. |

These components centralize functionality that would otherwise need to be implemented separately in each experiment. The responsibilities of Router and Navigator are described at a conceptual level.

## 5. Repository Organization

The simplified project structure can be represented as follows:

```text
MEDUSA Analyzer/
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
│   │   │   │       ├── eeg_load_data_widget.py
│   │   │   │       ├── eeg_preprocessing_widget.py
│   │   │   │       ├── eeg_segmentation_widget.py
│   │   │   │       ├── eeg_report_widget.py
│   │   │   │       ├── eeg_run_experiment_widget.py
│   │   │   │       └── ...
│   │   │   ├── plot_features/
│   │   │   ├── plot_erp/
│   │   │   └── explorer/
│   │   ├── widgets/
│   │   │   ├── plots/
│   │   │   ├── workflow_shell.py
│   │   │   └── ...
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

The directory tree is representative rather than an exhaustive inventory of files. In addition to the application code, the repository includes:

- **`tests/`:** automated tests for application logic, adapters, and user interface components.
- **`sample_data/`:** generation and use of sample data.
- **`tools/`:** auxiliary tools for development, data generation, and distribution.
- **`docs/`:** technical and operational documentation.
- **`requirements.txt`:** project dependencies.
- **`main.spec`:** PyInstaller configuration for packaging the application.

## 6. Development Philosophy

The development of MEDUSA Analyzer should follow a set of fundamental principles:

- **Modularity:** each experiment and each screen should constitute a distinct functional unit.
- **Reusability:** prioritize the use and extension of existing components over the creation of new ones.
- **Separation of concerns:** keep the graphical user interface and processing logic separate.
- **Scalability:** facilitate the incorporation of new experiments, signal modalities, and algorithms.
- **Consistency:** maintain a consistent visual design, code structure, and behavior throughout the application.
- **Maintainability:** centralize shared functionality so that improvements and bug fixes benefit the entire software application.
- **Reproducibility:** store analysis configurations and appropriately structure the resulting outputs.

Ultimately, **the incorporation of a new feature should not be regarded as the development of an independent application within MEDUSA Analyzer, but rather as an extension of its existing architecture**, making the most of previously established components, tools, and conventions.

---

*This document is based on the MEDUSA Analyzer technical report dated November 27, 2026, and on the design guidelines concerning widget inheritance and common components. The diagrams are conceptual. The technical report identifies issues that still require validation and correction; this document describes the architecture and its development principles and does not certify the correctness of all implementations.*
