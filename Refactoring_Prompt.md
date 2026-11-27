# MEDUSA Analyzer — Comprehensive Architecture, Code Quality and Documentation Refactoring Plan

## 1. Project context

MEDUSA Analyzer is a software project hosted on GitHub that is currently at an advanced stage of development. From the beginning, the project has been designed with the intention of providing a modular, maintainable, intuitive, and easily scalable architecture.

However, as a consequence of the progressive growth of the project, there may be architectural inconsistencies, modularity issues, unnecessary dependencies, code duplication, violations of development conventions, and implementation decisions that hinder its maintenance and future development.

Furthermore, the current code documentation is insufficient.

Before continuing to introduce new features or address existing functional bugs, we want to conduct a comprehensive review of the project and plan a refactoring process that establishes a solid, coherent, and professional software foundation for future development.

## 2. Working mode: PLAN MODE

You must work exclusively in planning and analysis mode.

During this initial phase, **DO NOT modify any project files, implement changes, fix bugs, reorganize directories, generate documentation within the repository, or make commits.**

Your objective is to thoroughly analyze the current state of the project and provide a detailed, well-justified, and structured work plan.

This plan will subsequently be reviewed and discussed by the development team. Once agreed upon, we will execute the individual tasks progressively, incrementally, and in a controlled manner.

Do not make significant architectural decisions without explaining their advantages, disadvantages, and implications.

Ask us any questions you consider relevant, particularly those whose answers could significantly influence the future architecture of the project. Do not hesitate to request clarification regarding design decisions, technical constraints, development priorities, or expected future functionalities.

## 3. Reference documentation

Before beginning the analysis, locate, read, and thoroughly understand all relevant documentation within the repository, paying particular attention to:

- `AGENTS.md`.
- `Architecture.md`.
- The documents defining the project's Code Conventions.
- README files.
- Any other existing technical or functional documentation.
- Configuration and dependency management files.

Identify any additional instructions applicable to specific directories or modules.

These documents must serve as the starting point for understanding the project's philosophy, objectives, constraints, and development conventions.

However, do not assume that the existing documentation is complete, accurate, or up to date.

**Systematically compare the architecture described in `Architecture.md` with the actual architecture implemented in the repository.**

Identify:

- Documented components that have not been implemented.
- Implemented components that are not documented.
- Discrepancies between the intended design and the actual implementation.
- Violations of established Code Conventions.
- Contradictions between reference documents.
- Architectural decisions that should be reconsidered.
- Conventions that may be insufficient, ambiguous, inconsistent, or counterproductive.

Clearly distinguish between violations of existing conventions and recommendations for improving those conventions.

## 4. Comprehensive repository audit

Conduct an exhaustive analysis of the entire project.

Do not restrict your analysis to the main files, the most relevant modules, or a representative subset of the codebase. Examine all directories, modules, and project-owned files that may have architectural, functional, or documentation relevance.

Build a comprehensive understanding of the software before proposing any refactoring actions.

Explicitly identify any components that you were unable to analyze and explain why. Do not claim to have reviewed components that you have not actually inspected.

### 4.1. Overall architecture

Analyze:

- Directory and file structure.
- Organization of modules and submodules.
- Application entry points.
- Distribution of responsibilities.
- Relationships between components.
- Data and execution flows.
- Configuration and parameter management.
- Application state management.
- Internal and external dependencies.
- Communication between modules.
- Extension mechanisms for introducing new functionalities.
- Architectural consistency across the project.

Determine whether the current architecture is intuitive for a new developer and whether it is easy to understand where each functionality is implemented and where new functionalities should be introduced.

### 4.2. Modularity and separation of concerns

Pay particular attention to:

- Coupling between modules.
- Internal cohesion of components.
- Circular dependencies.
- Unnecessary dependencies.
- Duplicated functionalities.
- Shared or poorly distributed responsibilities.
- Classes, functions, and files with excessive responsibilities.
- Implicit dependencies.
- Inappropriate use of global variables or shared states.
- Insufficient or unnecessary abstractions.
- Component reusability.
- Consistency of interfaces between modules.
- Independence of the different functional modules.

Specifically assess whether there is an appropriate separation, where applicable, between:

- Graphical user interface.
- Application logic.
- Signal processing and analysis logic.
- Data management.
- File input and output.
- Configuration management.
- Results visualization.
- Background task execution.
- Common and reusable components.

Evaluate whether the existing modules follow consistent architectural criteria or whether individual modules have evolved according to different implementation patterns.

Also consider the relationship between MEDUSA Analyzer and its external libraries, avoiding duplication of functionalities that should instead belong to those libraries.

### 4.3. Scalability and extensibility

Analyze how the current architecture would accommodate future extensions, including:

- Introduction of new modules.
- Introduction of new signal processing and analysis methods.
- Support for new data formats.
- Introduction of new parameters and configurations.
- Development of new graphical interfaces.
- Introduction of new visualization methods.
- Reuse of functionalities across modules.
- Onboarding of new developers.

Identify which future developments could require unnecessary changes across multiple components due to limitations in the current architecture.

The objective is to ensure that the project can grow in an organized manner without unnecessarily increasing its complexity.

### 4.4. Code quality and consistency

Review the codebase with particular attention to:

- Compliance with the Code Conventions.
- Naming of files, classes, functions, and variables.
- Code readability.
- Unnecessary complexity.
- Consistency across similar implementations.
- Import organization.
- Management of constants.
- Typing and type annotations.
- Exception handling.
- Message handling and logging.
- Code duplication.
- Potentially obsolete or unused code.
- Excessively large functions and classes.
- Inconsistent design patterns.
- Hardcoded values.
- Resource and dependency management.

Distinguish between issues that have architectural or maintainability implications and those that are merely minor stylistic concerns.

Do not propose large-scale cosmetic changes without a clear justification.

## 5. Documentation audit and improvement

One of the main objectives of this refactoring process is to substantially improve the project's documentation.

Analyze the current state of documentation at different levels.

### 5.1. Source code documentation

Evaluate the existing documentation of:

- Files and modules.
- Classes.
- Methods.
- Functions.
- Input parameters.
- Return values.
- Exceptions.
- Data structures.
- Interfaces between components.
- Signal processing and analysis algorithms.
- Non-obvious implementation decisions.

Propose a consistent documentation standard for the entire project, taking into account the existing Code Conventions.

Documentation should explain both what a component does and, where relevant, why it has been implemented in a particular way.

For components related to signal processing and analysis, also consider the need to document:

- Data dimensions and organization.
- Units of measurement.
- Input and output formats.
- Methodological assumptions.
- Algorithmic constraints.
- Scientific references, where appropriate.

Avoid proposing redundant documentation that merely restates what is already evident from reading the code.

Prioritize useful, accurate, maintainable, and consistent documentation.

### 5.2. Technical and architectural documentation

Evaluate the need to update, expand, or introduce documentation covering:

- Overall architecture.
- Repository organization.
- Module responsibilities.
- Data flows.
- Dependencies between components.
- Internal interfaces.
- Design patterns.
- Guidelines for introducing new modules.
- Guidelines for introducing new functionalities.
- Development environment installation and configuration.
- Development conventions.
- Testing and validation.
- Application packaging and distribution.

Architectural documentation must accurately reflect the actual implementation and facilitate the onboarding of new developers.

Propose architectural diagrams and flowcharts whenever they provide meaningful value.

Respect the project's existing language and documentation conventions. If no clear standard exists, propose one for approval.

## 6. Preservation of existing behavior

The primary objective of this refactoring process is to improve the architecture, modularity, maintainability, code quality, and documentation of the project.

**Fixing existing functional bugs or introducing new functionalities is explicitly outside the scope of this phase.**

Bug fixing will be addressed in a subsequent and independent phase of the project.

If, during the analysis, you identify functional bugs, unexpected behavior, or potential methodological issues:

- Record them separately.
- Specify their location within the codebase.
- Briefly describe the issue.
- Indicate whether the issue is confirmed or merely suspected.
- Evaluate whether it could interfere with the refactoring process.
- Do not include its correction within the current refactoring phase unless it is strictly necessary to unblock an architectural task.

Any exception must be justified and explicitly approved beforehand.

As a general principle, the refactoring process must preserve:

- The current functional behavior of the application.
- Numerical and scientific results.
- Signal processing and analysis algorithms.
- Compatibility with existing data formats.
- User experience.
- Currently implemented functionalities.
- Existing public interfaces, unless changes are explicitly approved.

Scientific methodologies, processing parameters, and analysis criteria must not be modified under the pretext of improving code quality.

## 7. Testing and validation mechanisms

Analyze the existing testing and validation mechanisms within the project.

Determine whether it is currently possible to verify that a refactoring action does not unintentionally alter the behavior of the software.

Evaluate the need to introduce:

- Unit tests.
- Integration tests.
- Regression tests.
- Characterization tests of existing behavior.
- Tests covering the main graphical user interface workflows.
- Numerical result validation.
- Compatibility checks.
- Static analysis and code quality tools.

Pay particular attention to characterization and regression tests that can establish a reliable baseline of the software's behavior before modifications are introduced.

Since MEDUSA Analyzer is a scientific software application for neurophysiological signal analysis, it is particularly important to ensure that architectural changes do not inadvertently alter scientific results.

Testing strategies should be appropriate for the nature and maturity of the project, avoiding unnecessarily complex testing infrastructures.

Clearly distinguish between checks that can be performed during the audit without modifying the repository and those that should be implemented during subsequent refactoring tasks.

## 8. Refactoring principles

All proposals must be guided by the following principles:

- Simplicity.
- Modularity.
- Separation of concerns.
- Low coupling.
- High cohesion.
- Readability.
- Maintainability.
- Scalability.
- Extensibility.
- Consistency.
- Scientific reproducibility.
- Compatibility with existing functionalities.

Consider principles such as SOLID, DRY, KISS, and YAGNI whenever appropriate, but do not apply them dogmatically.

Do not introduce design patterns, architectural layers, interfaces, or abstractions merely because they represent theoretical software engineering best practices.

Avoid overengineering.

Preserve existing architectural elements that are well designed and already work correctly.

Do not propose a complete rewrite of the project if the objectives can be achieved through progressive refactoring.

Every proposed change must provide a clear and tangible benefit to the project.

## 9. Target architecture design

Once the current architecture has been thoroughly understood, propose how the project should be organized after completing the refactoring process.

Describe:

- The proposed directory structure.
- Organization of modules and submodules.
- Responsibilities of each component.
- Permitted dependencies between components.
- Communication mechanisms.
- State management.
- Common and reusable components.
- Extension mechanisms.
- Guidelines for introducing new functionalities.
- Recommended architectural and design patterns.

Whenever multiple reasonable alternatives exist, present the available options, their advantages and disadvantages, and your justified recommendation.

Do not impose a generic software architecture without first evaluating its suitability for MEDUSA Analyzer.

Explicitly compare the current architecture with the proposed target architecture, identifying which elements should be preserved, modified, reorganized, or removed after verifying that they are genuinely unnecessary.

The target architecture should be sufficiently detailed to guide future development and ensure architectural consistency as the project grows.

## 10. Work plan design

The main outcome of this audit must be a structured work plan organized into phases and individual tasks.

The refactoring process will subsequently be implemented incrementally, avoiding large-scale simultaneous modifications.

Each task must have a clearly defined and limited scope and should, whenever possible:

- Be implemented independently.
- Be reviewed individually.
- Be validated before proceeding to the next task.
- Be reversible if necessary.
- Maintain the project in a functional state.
- Minimize conflicts with other tasks.

Organize tasks according to their dependencies, impact, priority, and risk.

Prioritize modifications that establish the foundations required for subsequent tasks.

Avoid, for example, exhaustively documenting components whose architecture will be significantly modified shortly afterward. Integrate component documentation into the corresponding refactoring tasks whenever appropriate.

For each task, provide:

1. Unique identifier (e.g., `ARCH-001`, `MOD-001`, `DOC-001`, or `TEST-001`).
2. Title.
3. Identified problem.
4. Concrete evidence supporting the identified problem.
5. Task objective.
6. Proposed changes.
7. Affected files, directories, and modules.
8. Technical justification.
9. Dependencies on other tasks.
10. Priority.
11. Estimated complexity.
12. Risk level.
13. Potential side effects.
14. Validation strategy.
15. Acceptance and completion criteria.

Tasks must be sufficiently specific so that, during subsequent development sessions, we can provide the corresponding task identifier and request its implementation without having to redefine its scope.

If a task involves too many changes, divide it into smaller subtasks.

Clearly distinguish between:

- Essential changes.
- Recommended changes.
- Optional improvements.
- Improvements that can be postponed.

The plan must be realistic, actionable, and suitable for progressive implementation.

Avoid defining overly broad tasks such as "refactor the entire module" without breaking them down into specific, manageable actions.

## 11. Expected deliverables

Present the results of the audit according to the following structure.

### A. Executive summary

Provide an overall assessment of the current state of the project, including its main strengths, weaknesses, risks, and recommendations.

### B. Current architecture analysis

Describe the architecture actually implemented in the repository, including dependency diagrams and data or execution flows whenever useful.

### C. Comparison between documented and actual architecture

Identify discrepancies between `Architecture.md` and the actual implementation.

### D. Inventory of identified issues

Provide a structured inventory of architectural, modularity, maintainability, code quality, and documentation issues.

Each issue must be supported by concrete evidence from the repository, including file paths, classes, functions, and line numbers whenever applicable.

Distinguish between confirmed issues, potential risks, and opportunities for improvement.

### E. Proposed target architecture

Provide a detailed and justified description of the architecture that should be achieved after the refactoring process.

### F. Documentation strategy

Propose documentation standards, organization, documentation levels, and mechanisms for keeping documentation up to date.

### G. Testing and validation strategy

Propose mechanisms to ensure that the refactoring process does not introduce functional, numerical, or scientific regressions.

### H. Refactoring roadmap

Provide an overview of the proposed phases, their objectives, dependencies, and recommended execution order.

### I. Detailed task breakdown

Provide a comprehensive breakdown of individual tasks according to the criteria established in Section 10.

### J. Independent bug backlog

Provide a separate list of functional bugs, unexpected behaviors, and potential methodological issues identified during the audit that should be addressed in a subsequent phase.

### K. Open questions and pending decisions

Provide a list of questions, architectural alternatives, and decisions that require our involvement before implementation begins.

### L. Audit scope and limitations

Specify:

- Which components and files have been analyzed.
- Which checks have been performed.
- Which components could not be inspected.
- Which assumptions have been made.
- Which conclusions require further verification.

## 12. Final instructions

Be exhaustive, critical, rigorous, and constructive.

Do not merely validate the architectural decisions that have been made so far. Challenge decisions that are insufficiently justified and propose alternatives whenever there is meaningful room for improvement.

At the same time, do not artificially identify problems or propose changes simply for the sake of refactoring.

Base all conclusions on the actual repository and source code, rather than relying exclusively on existing documentation or generic software engineering best practices.

If you require additional information regarding the project's objectives, expected future functionalities, technical constraints, or original design decisions, ask us before finalizing proposals that depend on such information.

The ultimate objective is to transform MEDUSA Analyzer into a professional, robust, intuitive, well-documented, maintainable, and extensible software project that is prepared to evolve over the coming years.

We want to retain control over the refactoring process and review each modification individually. Therefore, prioritize small, well-defined, independently verifiable tasks over large-scale architectural transformations.

**During this initial interaction, conduct the comprehensive audit and provide the proposed work plan only.**

**Do not begin implementing any changes until we have reviewed and approved the plan and explicitly instructed you to execute a specific task.**
