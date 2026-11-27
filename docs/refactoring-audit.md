# MEDUSA Analyzer — Architecture audit and refactoring plan

Audit baseline: Windows, Python 3.13.13, repository revision `d524b84`.

- [A. Executive summary](#a-executive-summary)
- [B. Current architecture](#b-current-architecture)
- [C. Documented versus implemented architecture](#c-documented-versus-implemented-architecture)
- [D. Issue inventory](#d-issue-inventory)
- [E. Proposed target architecture](#e-proposed-target-architecture)
- [F. Documentation strategy](#f-documentation-strategy)
- [G. Testing and validation](#g-testing-and-validation)
- [H. Roadmap](#h-roadmap)
- [I. Detailed tasks](#i-detailed-tasks)
- [J. Independent bug backlog](#j-independent-bug-backlog)
- [K. Open decisions](#k-open-decisions)
- [L. Scope and limitations](#l-scope-and-limitations)

## A. Executive summary

Preserve the five manifest-driven experiments, the common workflow shell, and the shared worker infrastructure. The highest refactoring risk lies in the implicit contract between EEG configuration, derivative files, and both plotting workflows. Establish compatibility and numerical baselines before moving the writer, scientific stages, and plot preparation. Keep bug corrections in their own review queue.

The offscreen startup check constructed all five workflows. The existing suite ran 148 tests, with 146 passing, one failure and one error. Dependency consistency passed. The proposed work is incremental and awaits team approval.

## B. Current architecture

```mermaid
flowchart TD
    Entry["main.py → package main → app.run"] --> Window["MainWindow"]
    Window --> Router["Router and dashboard"]
    Window --> Discovery["Experiment discovery and widget resolution"]
    Discovery --> Manifest["info.json and defaults.json"]
    Discovery --> Shell["WorkflowShell and Navigator"]
    Router --> Shell
    Shell --> State["Shared state per experiment"]
    Shell --> Steps["Experiment widgets"]
    Steps --> Worker["Worker / TaskRunner / Qt signals"]
    Worker --> Backend["EEG and Converter backend"]
    Worker --> Prep["Some frontend result preparation"]
    Backend --> Files["Config, sidecars and derivatives"]
    Files --> Plots["Plot Features and Plot ERP"]
```

- The launcher calls `freeze_support()`. `MainWindow` eagerly constructs enabled workflows and logs and skips pages that fail construction. Router switches application pages. Navigator switches workflow steps. WorkflowShell coordinates `changed`, `can_continue`, `before_next`, and `on_step_activated`. [Launcher](../main.py) · [App](../medusa_analyzer/frontend/app.py#L68) · [Discovery](../medusa_analyzer/frontend/experiments/__init__.py#L40) · [Shell](../medusa_analyzer/frontend/widgets/workflow_shell.py#L190)
- Worker injects progress and log callbacks and emits result or error followed by finished. TaskRunner uses the global Qt thread pool. The shared run widget interprets a result dictionary with `valid=False` as a failure. [Worker](../medusa_analyzer/frontend/worker.py#L20) · [Run widget](../medusa_analyzer/frontend/widgets/run_experiment.py#L110)

| Experiment | Current flow |
| --- | --- |
| Converter, 2 steps | Regular source inspection or Other Database scan → mapping preview and conversion context where applicable → per-file conversion using MNE and MEDUSA → dataset files and sidecar promotion. [Mapping](../medusa_analyzer/backend/converter/other_database.py#L204) · [Conversion](../medusa_analyzer/backend/converter/run_conversion.py#L339) |
| EEG Processing, 6 steps | Dataset inventory → preprocessing settings → segmentation settings → feature selection → Report writes full state to `config.json` → worker runs preprocessing, rejection, band filtering, segmentation, resampling, features and output writing. [Pipeline](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L14) |
| Explorer, 1 step | File selection → direct `Recording.load` in the UI callback → embedded MEDUSA inspector, including private upstream controls. [Explorer](../medusa_analyzer/frontend/experiments/explorer/widgets/explorer_explore_file_widget.py#L38) |
| Plot Features, 6 steps | Load derivatives and stored config → groups and assignments → feature selection → indexed preparation and PSD, scatter or violin plots. A Qt timer schedules the draw, including synchronous preparation. [Visualization](../medusa_analyzer/frontend/experiments/plot_features/widgets/plot_features_visualization_widget.py#L509) |
| Plot ERP, 5 steps | Shared plot grouping and assignment workflow → epoch discovery, indexing and reduction → worker-backed recalculation, request snapshots and stale-result handling → aligned group summaries and ERP plot. [ERP visualization](../medusa_analyzer/frontend/experiments/plot_erp/widgets/plot_erp_visualization_widget.py#L635) |

Supporting components include dashboard cards, QSS and style assets, input validators, editable tables, filter previews, progress overlays, report/run widgets and plot exporters. PyInstaller collects resources and dynamically imported modules. The sample and EDF generators are auxiliary tools. Two legacy migration scripts under `tests/` are outside normal unittest discovery.

Adding a screen already has a clear entry point. Adding a metric can affect defaults, controls, computation, output identifiers and plot availability. New formats can span discovery, conversion, validation and reader compatibility. New plots span defaults, controls, preparation and rendering.

## C. Documented versus implemented architecture

| Reference | Audit result |
| --- | --- |
| Architecture §§1–2, frontend/backend split | EEG and Converter delegate their run steps. Dataset inspection, filter preview, result aggregation and Explorer loading expose boundary exceptions. |
| §2, manifests and workflow | All five experiments and the documented EEG sequence are implemented. `info.json` drives page construction. `defaults.json` configures screen behavior and defaults. |
| §2, persisted Report | Confirmed. Plotting consumes the serialized state. Current documentation omits filename, array, legacy reader and provenance contracts. |
| §3, inheritance | The diagram is conceptual. EEG and Converter use `LoadDataWidget` actions. Plot Features and ERP share `PlotWorkflowLoadDataWidget` and group/assignment components. |
| §4, shared infrastructure | Router, Navigator, shell, worker, validators, plots and utilities exist. Optional hooks, result interpretation, synchronous paths and ERP cache lifecycles need documentation. |
| §5, backend I/O | The local EDF reader is exported. Active Converter external reads use MNE. Dynamic imports and resource collection also deserve documentation. |
| §6, extensibility and reproducibility | These are design goals. The manifests contain no MEG experiment, public plugin API or versioned reproducibility manifest. |

The guidance describes strict separation as current architecture and also establishes it as a rule. The implementation has exceptions. The conventions require an exact dependency header, while several existing headers use other wording. The conventions explicitly reject arbitrary size limits. [Architecture](../ARCHITECTURE.md) · [Agent instructions](../AGENTS.md) · [Code conventions](../CODE_CONVENTIONS.md)

## D. Issue inventory

| ID | Status and evidence |
| --- | --- |
| D01 | **Confirmed boundary violation.** Headless BIDS filesystem inspection and EEG grouping live in the frontend. [EEG inventory](../medusa_analyzer/frontend/experiments/eeg/widgets/experiment_bids_validation.py#L44) · [Validator](../medusa_analyzer/frontend/validation/bids_validator.py#L36) |
| D02 | **Confirmed cohesion and documentation gap.** The 799-line EEG module combines orchestration, scientific stages, results and diagnostics. Its 303-line entry point and wildcard metrics import obscure dependencies. [Pipeline](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L14) · [Writer](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L527) · [Metrics](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L662) |
| D03 | **Confirmed coupling, potential race.** Report persists workflow state and the EEG worker receives the live dictionary. Plotting depends on the serialized form. A runtime race was not reproduced. [Report](../medusa_analyzer/frontend/widgets/report.py#L238) · [Submission](../medusa_analyzer/frontend/experiments/eeg/widgets/eeg_run_experiment_widget.py#L25) |
| D04 | **Confirmed mixed responsibilities.** The 2,537-line segmentation widget module contains diagrams, controls, state normalization and domain validation. [Normalization](../medusa_analyzer/frontend/experiments/eeg/widgets/eeg_segmentation_widget.py#L1292) · [Validation](../medusa_analyzer/frontend/experiments/eeg/widgets/eeg_segmentation_widget.py#L2347) |
| D05 | **Confirmed science/presentation coupling.** The Qt filtering module also computes SciPy filter responses. Preview and applied-filter equivalence needs characterization. [Preview](../medusa_analyzer/frontend/widgets/filtering.py#L193) · [Applied preprocessing](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L628) |
| D06 | **Confirmed result/presentation coupling.** BasePlot handles indexing, parsing and aggregation. PSD, scatter and violin expose direct and prepared-data loaders. ERP handles legacy epoch normalization and computes summaries in its renderer. [Features](../medusa_analyzer/frontend/widgets/plots/base_plot.py#L347) · [Epochs](../medusa_analyzer/frontend/widgets/plots/epoch_data.py#L168) · [ERP](../medusa_analyzer/frontend/widgets/plots/erp_plot.py#L20) |
| D07 | **Confirmed execution differences, performance risk.** Explorer loads synchronously. Plot Features prepares data in its timer-driven draw path. ERP uses a worker for recalculation. WorkflowShell pumps Qt events on some activations. Profile before changing scheduling. [Explorer](../medusa_analyzer/frontend/experiments/explorer/widgets/explorer_explore_file_widget.py#L56) · [Features](../medusa_analyzer/frontend/experiments/plot_features/widgets/plot_features_visualization_widget.py#L509) · [Shell](../medusa_analyzer/frontend/widgets/workflow_shell.py#L190) |
| D08 | **Confirmed Converter cohesion issue.** Mapping, preview, scan policy, collisions, writing and metadata share one module. Source adaptation and artifact translation share another. Sidecar promotion mutates output. [Builder](../medusa_analyzer/backend/converter/other_database.py#L267) · [MNE adapter](../medusa_analyzer/backend/converter/run_conversion.py#L180) · [Promotion](../medusa_analyzer/backend/converter/prune_output.py#L125) |
| D09 | **Confirmed worker contract inconsistency.** Worker overwrites callback keyword arguments. Some callers still supply UI callbacks. Errors travel through exceptions, log roles and result dictionaries. [Worker](../medusa_analyzer/frontend/worker.py#L29) · [EEG caller](../medusa_analyzer/frontend/experiments/eeg/widgets/eeg_run_experiment_widget.py#L25) |
| D10 | **Confirmed convention gaps.** Of 87 package Python files, 17 had a module docstring and zero used the exact prescribed heading. This count includes initializers and aliases. Spanish comments, incomplete annotations and undocumented scientific contracts are concrete examples. [App](../medusa_analyzer/frontend/app.py#L12) · [Segmentation](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L413) |
| D11 | **Confirmed setup and build gap.** The tracked tree has a Windows guide but no README. Kernel is commit-pinned while most requirements are lower bounds. The spec has an unused `data_patterns` declaration and a suspected output-layout mismatch. [Requirements](../requirements.txt) · [Spec](../main.spec#L45) · [Build script](../tools/build_windows.ps1#L25) |
| D12 | **Cleanup candidates.** Name searches found no additional tracked call sites for the private legacy derivatives loader, run alias or exported local EDF reader. Dynamic and downstream usage still needs verification. [Legacy loader](../medusa_analyzer/frontend/widgets/plot_workflow/load_data_widget.py#L254) · [Run alias](../medusa_analyzer/frontend/widgets/run_experiment.py#L135) · [EDF reader](../medusa_analyzer/backend/io/edf_loader.py#L51) |
| D13 | **Confirmed verification gap.** Existing tests cover widgets and scientific helpers, with two baseline failures and no established Converter → EEG → both plots artifact test. Legacy migration scripts use machine-specific paths. [Pipeline tests](../tests/test_eeg_run_pipeline.py) · [ERP tests](../tests/test_plot_erp.py) · [Migration script](../tests/convert_medusa_old_to_new.py#L6) |

The graph of resolved absolute internal imports showed no cycles. Relative and dynamic imports remain to be checked. The audit established observed uses for the major dependencies and provides no basis to remove one.

## E. Proposed target architecture

```text
medusa_analyzer/
  main.py
  frontend/
    app.py, dashboard.py, router.py, navigator.py, worker.py
    experiments/<experiment>/{info.json,defaults.json,widgets/}
    validation/                 Qt and user-input validation
    widgets/plot_workflow/      shared loading and assignment UI
    widgets/plots/              rendering, styling and export
  backend/
    converter/                  source adaptation, mapping, conversion
    experiments/
      eeg_run_pipeline.py       existing entry point and orchestration
      eeg/                      scientific stages and job inputs
    io/                         dataset and derivative I/O
    results/                    feature and epoch preparation
```

- Keep the per-experiment dictionary for navigation and screen coordination. Record key owners and snapshot the consumed fields when submitting an EEG job. Preserve the persisted configuration and callable compatibility with adapters.
- Frontend calls backend. Backend receives arrays, metadata, explicit settings and plain callbacks. Rendering consumes prepared observations and keeps figure state and styling. Preserve route and widget reference strings, public imports and supported formats.
- Use manifests and existing widgets for new screens. Localize metric computation and test the output where a metric becomes plottable. Add format support through the applicable source adapter and verify sidecars. Introduce modality-specific abstractions when there is a concrete workflow to support.

| Decision | Trade-off and recommendation |
| --- | --- |
| Raw state vs typed job inputs | Documented dictionaries are cheap but weak at the worker boundary. A typed snapshot adds a focused adapter. A global model would touch all workflows. Start with the EEG job boundary. |
| Shared vs distinct result preparation | A generic loader can reduce duplication but has to combine different shapes and weighting rules. Keep feature and epoch paths and share proven identity/file utilities. |
| In-process vs service | A separate service offers process isolation and adds IPC and deployment work. The existing desktop packaging favors an in-process backend. |
| Worker reuse vs new job framework | Current Worker and TaskRunner cover common jobs. A new framework would add lifecycle behavior. Reuse existing workers and review scheduling changes individually after profiling. |
| Release constraints vs tooling migration | Capturing resolved release versions aids repeatability with little disruption. Constraints require an update policy. Defer dependency-tool migration pending a release decision. |

## F. Documentation strategy

1. Add a README for setup, launch, offscreen tests, supported environments and formats, and links to architecture and packaging.
2. Update architecture as boundaries stabilize. Include discovery/state and Converter → EEG → plots diagrams and one extension example for each major seam.
3. Record producer and consumer responsibilities for `config.json`, naming and identity, units and axes, sampling rates, weights, NaN handling and legacy compatibility.
4. Follow the existing technical English, NumPy docstring, type hint and actual dependency rules in touched modules. Document scientific assumptions, exceptions, side effects, algorithm ownership and references when they explain behavior.
5. Ask the team to clarify rules for trivial modules, dynamic dependencies, headless validation and public APIs. Consider checking the header convention on touched substantive modules. Confirm the language policy for the Spanish Windows guide.
6. Keep implementation, contract tests and adjacent documentation in the same review. Publish broader guides after the boundaries they describe stabilize.

## G. Testing and validation

### Checks performed

- Python 3.13.13 from `venv`, `QT_QPA_PLATFORM=offscreen`, and `python -B -m unittest discover -s tests`. 148 ran, 146 passed, one failed and one errored. Shutdown emitted a resource warning.
- Offscreen construction registered `dashboard`, `converter`, `experiment:eeg`, `explorer`, `plot-erp` and `plot-features`.
- `python -B -m pip check` reported no broken requirements. AST parsing succeeded for all 116 tracked Python files.

### Baseline to implement

- Use a compact synthetic Converter → EEG → both plots fixture with known events, multiple channels and multiple recordings. Cover accepted historical representations.
- Compare paths, keys, time units, sample rates, channel order, event identities, array shapes and finite/NaN masks. Use exact checks for structure and declared per-metric tolerances for numeric values. Record resolved scientific dependency versions.
- Characterize filtering, onset and duration segmentation, nested events, rejection, resampling, PSD dependencies, single channels and empty conditions. Distinguish current-behavior fixtures from independently derived scientific references.
- Test manifest resolution, navigation hooks, Report persistence, worker signal ordering, and stale plot results with deterministic synchronization. Compare plot artist data. Check drag/drop, visual parity and responsiveness manually where needed.
- Record both known failures and run relevant tests after each task and the full suite at integration gates. Keep existing unittest infrastructure. Verify packaging through a clean Windows build and frozen startup separately.

## H. Roadmap

| Phase | Tasks and gate |
| --- | --- |
| 1. Baseline and contracts | TEST-001 through TEST-003 and ARCH-001. Agree on compatibility and numerical baselines and record known failures. |
| 2. I/O and execution boundaries | IO-001, IO-002 and JOB-001. Verify paths and both consumers after each change. |
| 3. Scientific and presentation separation | EEG-001, EEG-002, UI-001, UI-002, PLOT-001 and PLOT-002. Compare numerical outputs and figures. |
| 4. Experiment cohesion | CONV-001, CONV-002 and EXP-001. Consider PLOT-003 after profiling and UX approval. |
| 5. Documentation and release verification | DOC-001, DOC-002 and BUILD-001. CLEAN-001 and QA-001 are optional. |

Review and validate each task independently. Preserve existing entry points through extractions so a task can be reverted without migrating a schema. Review dependency and interface proposals before separately authorizing scaffolding or implementation.

## I. Detailed tasks

The evidence IDs refer to the linked findings in section D. Complexity estimates are relative. Risk refers to behavior, artifacts, compatibility or scientific results.

| Task and priority | Evidence, objective and affected scope | Dependencies, complexity, risk and side effects | Validation and acceptance |
| --- | --- | --- | --- |
| **TEST-001** · Startup and worker baseline · Essential | D07, D09, D13. Add offscreen checks for discovery, route construction, hook ordering and worker signals in the app, shell and worker tests. | None. Medium complexity, low risk. Event-loop timing may introduce flakiness. | All five workflows construct. Success, error and finish sequences and navigation gates pass with deterministic synchronization. |
| **TEST-002** · Derivatives and reader characterization · Essential | D02, D03, D06, D13. Exercise EEG writer, derivative config, feature and epoch readers with temporary and approved legacy fixtures. | K determines legacy coverage. Medium complexity, low runtime risk. Fixtures may encode incorrect suffix or event assumptions. | Both consumers read generated outputs. Assert identities, paths, payloads, shapes and units. Record the suffix discrepancy before altering expectations. |
| **TEST-003** · EEG numerical characterization · Essential | D02, D04, D05. Add analytical references and current-behavior cases around processing stages and selected metrics. | Parallel with TEST-002. Medium–high complexity, low runtime risk. Golden data can overfit a dependency stack. | State units, axes, versions and tolerances. Cover empty events, single channels, rejection, resampling and representative metrics. |
| **ARCH-001** · Ownership and compatibility · Essential | D01–D09. Approve state ownership, dependency directions, public surfaces, and EEG/Converter/result interfaces in architecture and conventions. | K. Medium complexity, low runtime risk. Excessive detail can constrain local changes. | Approved current/target diagrams and contract tables for recording, job and derivative data. |
| **IO-001** · Headless dataset inventory · Essential | D01. Move BIDS inventory and EEG grouping behind backend interfaces. Scope validator, grouping function and EEG load action. | ARCH-001, TEST-001. Medium complexity and risk. Sidecar precedence, grouping and warnings are sensitive. | Headless execution and equal inventory, groups, selected records and diagnostics via current UI action. |
| **IO-002** · Isolate EEG writer · Essential | D02, D06. Extract `save_outputs` path and payload rules while keeping the callable. Leave diagnostics in orchestration. | TEST-002, ARCH-001. Medium complexity, high compatibility risk. Suffix, write order and overwrite behavior matter. | Matching relative trees and decoded payloads. Both consumers discover expected outputs. |
| **JOB-001** · Explicit EEG job input · Essential | D03, D09. Snapshot consumed state with typed inputs and remove redundant callback arguments. Scope run widget, callable boundary and worker tests. | ARCH-001, TEST-001/002. Medium complexity and risk. Legacy defaults and fallbacks may be observable. | Later UI edits leave the submitted job unchanged. Supported callers, saved configuration, progress and status match baseline. |
| **EEG-001** · Extract preprocessing and segmentation stages · Essential | D02, D05. Move processing functions behind cohesive Qt-free interfaces with compatibility imports. | TEST-003, JOB-001. Medium–high complexity, high scientific risk. Axes, boundaries, sampling and normalization matter. | Arrays, masks, time axes, stage order and pipeline artifacts match fixtures. |
| **EEG-002** · Extract feature computation · Recommended | D02. Move `compute_parameters` and settings access. Verify explicit imports from pinned Kernel. | TEST-002/003. Medium complexity, high scientific risk. PSD dependencies and band-specific writes can change. | Statistical, spectral, nonlinear and connectivity cases match, including PSD needed internally but unselected. |
| **UI-001** · Separate segmentation rules · Recommended | D04. Extract pure normalization and validation, keeping diagrams and control wiring in the widget. | ARCH-001 and segmentation/TEST-003 fixtures. Medium–high complexity, medium risk. Restored configs and mode transitions matter. | Equal saved payload, validation feedback, continuation gating and event selections. Pure rules test headlessly. |
| **UI-002** · Move filter preview numerics · Recommended | D05. Extract response calculation from `filtering.py` and describe the mapping to applied filter settings. | TEST-003 and EEG-001 interface. Medium complexity and scientific risk. Nyquist and grid behavior can drift. | FIR/IIR response, frequency grid and validation messages match baseline through the existing screen. |
| **PLOT-001** · Extract feature result preparation · Essential | D06. Move index, readers and grouped preparation from BasePlot. Preserve renderer-facing interfaces. | TEST-002, ARCH-001. Medium–high complexity, high compatibility risk. MAT/JSON, IDs and grouping are sensitive. | Supported fixtures produce equivalent observations and plot artist values. |
| **PLOT-002** · Extract ERP preparation and summaries · Essential | D06, D07. Move epoch I/O, reductions, time alignment and summary math to headless modules. Keep Qt scheduling and draw ownership. | TEST-002, ARCH-001. Medium–high complexity, high scientific risk. Interpolation, weighting, fallback units and caches matter. | Within-/between-subject traces, counts, time axes, dispersion, bands and stale-result behavior match. |
| **CONV-001** · Separate mapping from execution · Recommended | D08. Extract pure Other Database mapping and preview while keeping context types and execution entry points. | ARCH-001 and existing mapping tests. Medium complexity and risk. Ordering and collision handling can drift. | Same mappings, eligible files, preview rows and duplicate handling through the current dialog and run steps. |
| **CONV-002** · Isolate source adapters · Recommended | D08. Move MNE-to-MEDUSA adaptation and annotation translation out of the Converter writer. Preserve dispatch and promotion policy. | ARCH-001 and round-trip fixtures. Medium complexity, high compatibility risk. Units, timing and channel metadata matter. | Same recording fields, event rows, inherited sidecars and partial-conversion behavior. |
| **EXP-001** · Isolate Explorer integration · Recommended | D07. Encapsulate upstream inspector internals in the frontend and supply a headless recording load callable. | TEST-001 and Kernel support policy. Low–medium complexity, medium risk. Control visibility and widget replacement are observable. | Load, error and replacement behavior match. Private upstream dependencies are documented. |
| **PLOT-003** · Profile and move costly feature preparation · Conditional | D07. Profile after PLOT-001. With approval, use Worker and stale-request protection. Scope features visualization. Review Explorer scheduling separately. | PLOT-001, TEST-001 and UX approval. Medium complexity and risk. Queued results may reorder updates. | Equal outputs and approved behavior under rapid changes and failures. Measured stall improves on the agreed workload. |
| **DOC-001** · Onboarding and architecture · Essential | D10, D11. Add README and align architecture diagrams, dependency directions and extension guidance with source. | ARCH-001. Low–medium complexity, low risk. Current and future diagrams can be confused. | Developer can follow setup, launch and tests. Each path and diagram reflects the state it describes. |
| **DOC-002** · Data and scientific reference · Essential | D02–D06, D10. Document producer/consumer contracts beside stable stages and apply source standards in the corresponding reviews. | TEST-002/003 and relevant boundary tasks. Medium complexity, low runtime risk. Incorrect axes or units can mislead users. | Each artifact names producer, consumers, axes, units, compatibility and a fixture. |
| **BUILD-001** · Windows release verification · Essential | D11. Verify the installed environment, PyInstaller output, ZIP layout and frozen discovery. Scope requirements, spec, script and guide. | Release policy decision. Medium complexity and risk. Resource omissions and machine-specific assumptions affect releases. | Reproducible commands and frozen smoke results documented. Any build behavior correction gets its own approval. |
| **CLEAN-001** · Legacy surface and tool placement · Optional, postpone | D12, D13. Investigate legacy loader, run alias, EDF export, unused spec variable and migrations individually. | ARCH-001 and compatibility confirmation. Low–medium complexity, medium risk. Downstream dependencies may be invisible. | Evidence-backed disposition per candidate. Targeted coverage for approved removals and documented invocation for retained tools. |
| **QA-001** · Targeted architecture checks · Optional, postpone | D10, D13. Add relative-import-aware backend check and manifest smoke check. Consider CI after environment decisions. | ARCH-001, TEST-001, BUILD-001. Low–medium complexity, low risk. Overbroad rules can generate false positives. | Checks catch example forbidden dependencies and broken widget references on the supported environment. |

## J. Independent bug backlog

| ID | Evidence and status | Impact on refactoring |
| --- | --- | --- |
| BUG-001 | **Confirmed test failure.** The band-power test expects `.mpl`; writer uses `.json`. [Test](../tests/test_eeg_run_pipeline.py#L113) · [Writer](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L592) | Agree on the supported suffix before changing test or product. |
| BUG-002 | **Confirmed test error.** The drag test calls missing private MIME methods. Implementation creates the payload in `_EditableRow._start_drag` and decodes through `_drag_source_index`. Native drag behavior remains unverified. [Test](../tests/test_table.py#L110) · [Implementation](../medusa_analyzer/frontend/widgets/table.py#L501) | Affects the green test baseline. Confirm runtime behavior before disposition. |
| BUG-003 | **Confirmed by control flow.** EEG may catch per-file errors, emit success-style completion and return `None`, which the run widget treats as success. [EEG](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L305) · [UI](../medusa_analyzer/frontend/widgets/run_experiment.py#L110) | Characterize current results before changing the job interface. |
| BUG-004 | **Confirmed by control flow.** `build_recording` can raise before `subj_id` is assigned. The handler can reference an unbound or stale identifier. [Load](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L63) · [Handler](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L254) | Relevant to failure and partial-result cases. |
| BUG-005 | **Confirmed interface inconsistency.** EEG callbacks default to `None` and are invoked unconditionally. The Qt worker supplies them. [Signature](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L14) | Establish expected direct-call behavior before changing it. |
| BUG-006 | **Suspected scientific and serialization issues.** Review duration-epoch concatenation, rejection masks and empty groups, and possible overwrite of the broadband PSD payload by the general writer branch. [Rejection](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L185) · [Duration](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L478) · [PSD](../medusa_analyzer/backend/experiments/eeg_run_pipeline.py#L575) | Needs branch fixtures and verification against pinned Kernel contracts. |
| BUG-007 | **Suspected ERP unit ambiguity.** The legacy time reader infers seconds from timestamp magnitude if explicit units are absent. [Reader](../medusa_analyzer/frontend/widgets/plots/epoch_data.py#L307) | Obtain historical fixtures before any interpretation change. |
| BUG-008 | **Suspected packaging mismatch.** The spec builds an EXE with binaries and data and no COLLECT step. The script expects a nested distribution and has no immediate PyInstaller exit-code check. [Spec](../main.spec#L83) · [Script](../tools/build_windows.ps1#L32) | Requires a clean Windows build for confirmation. |
| BUG-009 | **Confirmed metadata inconsistency.** Regular Converter sets `BIDSVersion` to `MEDUSA-derived BIDS`; Other Database sets it to `1.9.0`. Interoperability impact is unverified. [Regular conversion](../medusa_analyzer/backend/converter/run_conversion.py#L447) · [Other Database](../medusa_analyzer/backend/converter/other_database.py#L586) | Confirm the compatibility claim before changing files or validation. |

## K. Open decisions

1. Which legacy formats, filename conventions and public import paths have downstream users? Which real files can serve as compatibility fixtures?
2. Does Converter promise an Analyzer-specific BIDS-derived layout, an external BIDS-compatible workflow, or separate modes?
3. Which recordings, Kernel build and numerical tolerances define the release baseline? Who approves rejection, resampling and ERP weighting expectations?
4. Are MEG, new feature families, headless batch use or external extension authors concrete near-term use cases?
5. May costly GUI paths gain asynchronous loading behavior after profiling?
6. Is Windows x64 with Python 3.13 the release baseline? What frozen layout and dependency resolution policy should be supported?
7. What are the intended outcomes for BUG-001 and BUG-002? Should developer documentation be English, with the Windows guide retained in Spanish?

## L. Scope and limitations

- The audit inventoried 157 tracked paths and structurally inspected all 116 tracked Python files, including tests, tooling, scripts and initializers. It examined the reference docs, manifests, configurations, dependency and packaging inputs, and the source boundaries cited above. No tracked README or nested AGENTS instructions were found.
- Whole-tree coverage was structural. Detailed semantic inspection concentrated on the cited boundaries. Binary artwork and design assets were inventoried. Their internal contents and rendering were outside the checks.
- The audit did not build the frozen release, run native GUI interactions or migration scripts, profile large data, or run a complete scientific batch on representative real recordings. Installed dependency consistency was checked, while upstream implementation and untracked recordings were outside project-source scope.
- Relative/dynamic imports, downstream callers, packaging, ERP legacy units and suspected numerical issues require targeted verification. The target assumes the in-repository desktop experiment model remains in use.
- The original audit left the working tree unchanged and observed two pre-existing IDE configuration edits. This Markdown records the audit and proposal for team review.
