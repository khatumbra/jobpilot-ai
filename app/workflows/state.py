"""Typed LangGraph state.

The state holds IDs, scores and flags only. Checkpoints are written to disk, so
keeping resume text and answers out of them means deleting a resume really
deletes the personal data.
"""
from __future__ import annotations

import operator
from typing import Annotated, TypedDict


class JobPilotState(TypedDict, total=False):
    resume_id: int
    run_search: bool
    query: dict
    job_ids: list[int]
    ranked: list[dict]  # [{"job_id", "score", "recommended"}]
    selected_job_id: int | None
    material_ids: dict[str, int]
    application_id: int
    materials_approved: bool
    submission_approved: bool
    submitted: bool
    assist_mode: str
    assist_result: dict
    approval_error: str
    outcome: str
    report: str
    # Annotated with operator.add: each node appends instead of overwriting.
    logs: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
