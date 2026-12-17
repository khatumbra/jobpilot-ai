"""AI Job Match page."""
import streamlit as st

from app.frontend.components.widgets import client, fetch, job_picker, need_resume, run, show_match

st.title("AI Job Match")
resume = need_resume()
if not resume:
    st.stop()

if st.button("Score all saved jobs"):
    with st.spinner("Scoring..."):
        if result := run(lambda: client().post("/matches")):
            st.success(f"Scored {result['matched']} jobs.")

job = job_picker("match_job")
if not job:
    st.stop()

if st.button("Analyse this job", type="primary"):
    with st.spinner("Analysing..."):
        run(lambda: client().post(f"/matches/{job['id']}"))

detail = fetch(f"/jobs/{job['id']}")
if detail["match"]:
    show_match(detail["match"])
else:
    st.info("Not scored yet.")

left, right = st.columns(2)
with left:
    st.subheader("Your resume")
    profile = resume["profile"]
    st.write("**Skills:** " + ", ".join(profile["skills"]))
    for project in profile["projects"]:
        st.write(f"**{project['name']}** - {', '.join(project['technologies'])}")
        for bullet in project["bullets"]:
            st.write(f"- {bullet}")
with right:
    st.subheader("Job description")
    st.text(detail["description"])
