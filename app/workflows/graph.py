"""Graph wiring plus start / resume / retry operations.

State is checkpointed to SQLite after every step, so a run waiting for approval
survives a server restart, and a failed step can be retried without repeating
the earlier ones.
"""
from __future__ import annotations

import sqlite3
import uuid
from functools import lru_cache
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy

from app.database.repositories import NotFoundError
from app.utils.config import get_config
from app.utils.logging import get_logger
from app.workflows import nodes
from app.workflows.state import JobPilotState

log = get_logger("workflow")


def build_graph(checkpointer):
    graph = StateGraph(JobPilotState)
    retry = RetryPolicy(max_attempts=3, initial_interval=0.5)
    for name in (
        "parse_resume", "collect_preferences", "deduplicate_jobs", "analyze_jobs", "match_jobs",
        "rank_jobs", "select_job", "generate_materials", "human_review", "application_assistance",
        "submission_approval", "apply_to_job", "confirm_submission", "track", "report",
    ):
        graph.add_node(name, getattr(nodes, name))
    graph.add_node("search_jobs", nodes.search_jobs, retry_policy=retry)

    chain = [START, "parse_resume", "collect_preferences", "search_jobs", "deduplicate_jobs",
             "analyze_jobs", "match_jobs", "rank_jobs"]
    for source, target in zip(chain, chain[1:]):
        graph.add_edge(source, target)

    # Conditional routing. Below-threshold or ineligible jobs never reach application steps.
    graph.add_conditional_edges(
        "rank_jobs",
        lambda s: "select_job" if any(r["recommended"] for r in s["ranked"]) else "report",
        ["select_job", "report"],
    )
    graph.add_conditional_edges(
        "select_job", lambda s: "generate_materials" if s.get("selected_job_id") else "report",
        ["generate_materials", "report"],
    )
    graph.add_edge("generate_materials", "human_review")
    graph.add_conditional_edges(
        "human_review", lambda s: "application_assistance" if s["materials_approved"] else "track",
        ["application_assistance", "track"],
    )
    graph.add_edge("application_assistance", "submission_approval")
    graph.add_conditional_edges(
        "submission_approval",
        lambda s: "apply_to_job" if s["submission_approved"]
        else "submission_approval" if s.get("approval_error") else "track",
        ["apply_to_job", "submission_approval", "track"],
    )
    graph.add_conditional_edges(
        "apply_to_job", lambda s: "track" if s["submitted"] else "confirm_submission",
        ["track", "confirm_submission"],
    )
    graph.add_edge("confirm_submission", "track")
    graph.add_edge("track", "report")
    graph.add_edge("report", END)
    return graph.compile(checkpointer=checkpointer)


@lru_cache(maxsize=4)
def _graph_for(path: str):
    connection = sqlite3.connect(path, check_same_thread=False)
    return build_graph(SqliteSaver(connection)), connection


def get_graph():
    return _graph_for(str(get_config().data_dir / "checkpoints.db"))[0]


def close_graphs() -> None:
    path = Path(get_config().data_dir) / "checkpoints.db"
    if _graph_for.cache_info().currsize:
        _graph_for(str(path))[1].close()
    _graph_for.cache_clear()


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}}


def status(run_id: str, error: str = "") -> dict:
    snapshot = get_graph().get_state(_config(run_id))
    if not snapshot.values:
        raise NotFoundError(f"Workflow run {run_id} was not found")
    waiting = [i.value for task in snapshot.tasks for i in task.interrupts]
    failed = error or next((str(t.error) for t in snapshot.tasks if t.error), "")
    state = "waiting" if waiting else "completed" if not snapshot.next else "error"
    return {
        "run_id": run_id, "status": state, "pending": waiting[0] if waiting else None,
        "next": list(snapshot.next), "error": failed if state == "error" else "",
        "state": snapshot.values,
    }


def _run(run_id: str, payload) -> dict:
    try:
        get_graph().invoke(payload, _config(run_id))
    except Exception as error:  # noqa: BLE001 - checkpoint keeps the progress; user may retry
        log.warning("Workflow %s stopped: %s", run_id, type(error).__name__)
        # ValueError / LookupError messages are written for the user; others may leak details.
        safe = str(error) if isinstance(error, (ValueError, LookupError)) else f"{type(error).__name__} in a step"
        return status(run_id, safe)
    return status(run_id)


def start(resume_id: int | None = None, query: dict | None = None, run_search: bool = True) -> dict:
    run_id = uuid.uuid4().hex
    initial: JobPilotState = {"run_search": run_search, "query": query or {}, "logs": [], "errors": []}
    if resume_id:
        initial["resume_id"] = resume_id
    return _run(run_id, initial)


def resume(run_id: str, value: dict) -> dict:
    if status(run_id)["status"] != "waiting":
        raise ValueError("This run is not waiting for a decision.")
    if not value:  # LangGraph would treat an empty reply as no reply at all
        raise ValueError("The decision is empty.")
    return _run(run_id, Command(resume=value))


def retry(run_id: str) -> dict:
    if status(run_id)["status"] != "error":
        raise ValueError("This run has no failed step to retry.")
    return _run(run_id, None)


def mermaid() -> str:
    return get_graph().get_graph().draw_mermaid()
