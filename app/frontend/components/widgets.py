"""Reusable Streamlit pieces."""
from __future__ import annotations

import streamlit as st

from app.frontend.components.api_client import ApiClient, ApiError


def client() -> ApiClient:
    if "api_client" not in st.session_state:
        st.session_state["api_client"] = ApiClient()
    return st.session_state["api_client"]


def run(action, success: str = ""):
    """Call the API, showing a friendly error. Returns None if it failed."""
    try:
        result = action()
    except ApiError as error:
        st.error(str(error))
        return None
    if success:
        st.toast(success)
    return True if result is None else result


def flash(message: str) -> None:
    """Show a message after the next rerun."""
    st.session_state["flash"] = message


def show_flash() -> None:
    if message := st.session_state.pop("flash", ""):
        st.success(message)


def fetch(path: str, **params):
    """GET data, or stop the page if the API is unavailable."""
    try:
        return client().get(path, **params)
    except ApiError as error:
        st.error(str(error))
        st.stop()


def job_picker(key: str, label: str = "Job") -> dict | None:
    jobs = fetch("/jobs", limit=500)
    if not jobs:
        st.info("No jobs yet. Find or add some on the Job Search page.")
        return None
    by_id = {j["id"]: j for j in jobs}
    ids = list(by_id)
    wanted = st.session_state.get("job_id")
    index = ids.index(wanted) if wanted in ids else 0

    def describe(job_id: int) -> str:
        job = by_id[job_id]
        score = f" ({job['score']}%)" if job["score"] is not None else ""
        return f"{job['title']} - {job['company']}{score}"

    chosen = st.selectbox(label, ids, index=index, format_func=describe, key=key)
    st.session_state["job_id"] = chosen
    return by_id[chosen]


def need_resume() -> dict | None:
    resumes = fetch("/resumes")
    active = next((r for r in resumes if r["is_active"]), None)
    if active is None:
        st.warning("Upload a resume on the My Resume page first.")
    return active


def show_match(match: dict) -> None:
    left, right = st.columns([1, 3])
    left.metric("Match score", f"{match['score']}%")
    left.write(":green[Recommended]" if match["recommended"] else ":orange[Not recommended]")
    right.write(match["explanation"])
    for warning in match["warnings"]:
        right.warning(warning)
    matched, missing, nice = st.columns(3)
    matched.markdown("**Matched skills**\n" + _bullets(match["matched_skills"]))
    missing.markdown("**Missing required**\n" + _bullets(match["missing_required"]))
    nice.markdown("**Missing preferred**\n" + _bullets(match["missing_preferred"]))
    with st.expander("How this score was calculated"):
        st.dataframe(
            [{"Component": c["name"].replace("_", " "), "Score": round(c["score"] * 100),
              "Weight %": round(c["weight"] * 100), "Reason": c["reason"]} for c in match["components"]],
            hide_index=True,
        )
    if match["recommendations"]:
        st.markdown("**Recommendations**\n" + _bullets(match["recommendations"]))
    if match["llm_commentary"]:
        st.info("AI advice (does not affect the score): " + match["llm_commentary"])


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "\n_None_"
