"""Read and encode subject-level covariates for group comparisons.

Relevant Classes and Functions:
- Covariate: Declares the type and optional reference for a selected column.
- ParticipantTable: Holds validated TSV rows by their original BIDS subject ID.
- read_participants_tsv: Finds and validates the table used for adjustment.
- covariate_values: Reads typed values for one subject or reports missing data.
- encode_covariates: Builds centered numeric columns and categorical indicators.

MEDUSA Analyzer Dependencies:
- None
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Sequence

import numpy as np


_PARTICIPANT_ID = re.compile(r"sub-[A-Za-z0-9+]+")


class ParticipantsFileRequiredError(FileNotFoundError):
    """Signal that the default table is absent and a path can be supplied."""

    def __init__(self, expected_path: Path | None = None):
        """Keep the missing default path available to the file selector."""
        self.expected_path = expected_path
        message = f"No participants.tsv found at {expected_path}." if expected_path else "Select a participants.tsv file."
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class Covariate:
    """Specify a numeric value or categorical level used as the model reference."""

    name: str
    kind: Literal["numeric", "categorical"]
    reference: float | str | None = None


@dataclass(frozen=True, slots=True)
class ParticipantTable:
    """Store the source path, available columns and rows keyed by BIDS ID."""

    path: Path
    columns: tuple[str, ...]
    rows: dict[str, dict[str, str]]


def read_participants_tsv(
    derivatives_path: str | Path | None = None, *, participants_path: str | Path | None = None,
) -> ParticipantTable:
    """Read a UTF-8 TSV from the parent of the active derivatives folder or an explicit path.

    Raises
    ------
    ParticipantsFileRequiredError
        If the default table is absent or no source path is available.
    ValueError
        If the chosen table is malformed, has invalid BIDS IDs or contains duplicates.
    OSError
        If the chosen table cannot be read.
    """
    if participants_path is None:
        if derivatives_path is None:
            raise ParticipantsFileRequiredError()
        path = Path(derivatives_path).parent / "participants.tsv"
    else:
        path = Path(participants_path)

    rows = {}
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, delimiter="\t", strict=True)
            columns = tuple(next(reader, ()))
            if ("participant_id" not in columns or any(not name.strip() for name in columns)
                or len(set(columns)) != len(columns)):
                raise ValueError(f"{path} must have unique, nonempty headers including participant_id.")
            for fields in reader:
                if len(fields) != len(columns):
                    raise ValueError(f"{path}, line {reader.line_num}: expected {len(columns)} fields.")
                row = dict(zip(columns, fields))
                subject_id = row["participant_id"]
                if not _PARTICIPANT_ID.fullmatch(subject_id):
                    raise ValueError(f"{path}, line {reader.line_num}: invalid participant_id {subject_id!r}.")
                if subject_id in rows:
                    raise ValueError(f"{path}, line {reader.line_num}: duplicate participant_id {subject_id!r}.")
                rows[subject_id] = row
    except FileNotFoundError as error:
        if participants_path is None:
            raise ParticipantsFileRequiredError(path) from error
        raise
    except (csv.Error, UnicodeError) as error:
        raise ValueError(f"Invalid UTF-8 TSV at {path}: {error}") from error
    return ParticipantTable(path, columns, rows)


def covariate_values(
    row: dict[str, str] | None, covariates: Sequence[Covariate],
) -> tuple[tuple[float | str, ...], tuple[str, ...]]:
    """Convert a participant row to typed values and collect all exclusion reasons."""
    if row is None:
        return (), ("Participant is absent from the TSV.",)
    values = []
    reasons = []
    for covariate in covariates:
        text = row[covariate.name].strip()
        if text.casefold() in {"", "n/a"}:
            reasons.append(f"Missing covariate {covariate.name}.")
        elif covariate.kind == "categorical":
            values.append(text)
        else:
            try:
                numeric = float(text)
            except ValueError:
                numeric = math.nan
            if math.isfinite(numeric):
                values.append(numeric)
            else:
                reasons.append(f"Invalid numeric covariate {covariate.name}.")
    return tuple(values), tuple(reasons)


def encode_covariates(
    rows: Sequence[tuple[float | str, ...]], covariates: Sequence[Covariate],
) -> tuple[np.ndarray, tuple[tuple[str, float | str], ...]]:
    """Build model columns in specification order and return the references used."""
    columns = []
    references = []
    for covariate, values in zip(covariates, zip(*rows)):
        reference = covariate.reference
        if covariate.kind == "numeric":
            numeric = np.asarray(values, dtype=float)
            reference = float(np.mean(numeric)) if reference is None else float(reference)
            columns.append(numeric - reference)
        else:
            levels = sorted(set(values))
            reference = levels[0] if reference is None else reference
            if reference not in levels:
                raise ValueError(f"Reference {reference!r} for {covariate.name} is absent from the analysis sample.")
            if len(levels) == 1:
                raise ValueError(f"Covariate {covariate.name} has only one category in the analysis sample.")
            columns.extend([value == level for value in values] for level in levels if level != reference)
        references.append((covariate.name, reference))
    return np.column_stack(columns).astype(float), tuple(references)
