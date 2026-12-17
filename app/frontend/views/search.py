"""Job Search page."""
import streamlit as st

from app.frontend.components.widgets import client, fetch, flash, run, show_flash

st.title("Job Search")
show_flash()
prefs = fetch("/settings")["preferences"]
sources = fetch("/sources")

find_tab, add_tab = st.tabs(["Search sources", "Add a job yourself"])
with find_tab:
    with st.form("search"):
        roles = st.text_input("Job titles (comma separated)", ", ".join(prefs["target_roles"]))
        left, right = st.columns(2)
        location = left.text_input("Location", prefs["location"])
        max_years = right.number_input("Maximum experience required (years)", 0.0, 30.0, {
            "fresher": 0.0, "junior": 1.0, "mid": 3.0, "senior": 6.0}[prefs["experience_level"]], 0.5)
        remote = left.checkbox("Include remote jobs", prefs["include_remote"])
        interns = right.checkbox("Include internships", prefs["include_internships"])
        chosen = st.multiselect(
            "Sources", [s["name"] for s in sources],
            default=[s["name"] for s in sources if s["enabled"] and s["configured"]],
            format_func=lambda n: next(
                s["label"] + ("" if s["configured"] else f" - needs {s['needs']}") for s in sources if s["name"] == n),
        )
        if st.form_submit_button("Search", type="primary"):
            if not chosen:
                st.warning("Pick at least one source.")
            else:
                query = dict(roles=[r.strip() for r in roles.split(",") if r.strip()], location=location,
                             include_remote=remote, include_internships=interns,
                             max_experience_years=max_years, sources=chosen)
                with st.spinner("Searching..."):
                    result = run(lambda: client().post("/jobs/search", query))
                if result:
                    st.success(f"{result['found']} relevant jobs: {result['new']} new, "
                               f"{result['duplicates']} already saved.")
                    if result["over_limit"]:
                        st.info(f"Daily limit reached; {result['over_limit']} jobs were not saved.")
                    for message in result["errors"]:
                        st.error(message)
                    for message in result["skipped"]:
                        st.info(f"Skipped {message}")
    if not any(s["configured"] and s["name"] in ("greenhouse", "lever", "ashby", "adzuna") for s in sources):
        st.info("For jobs in India, add company career boards or a free Adzuna key in Settings.")
    role = st.text_input("Also search these sites yourself for", prefs["target_roles"][0] if prefs["target_roles"] else "")
    if role:
        links = fetch("/search-links", role=role, location=prefs["location"])
        st.markdown(" | ".join(f"[{name}]({url})" for name, url in links.items()))

with add_tab:
    with st.form("url", clear_on_submit=True):
        url = st.text_input("Job page URL")
        if st.form_submit_button("Import from URL") and url:
            result = run(lambda: client().post("/jobs/import-url", {"url": url}))
            if result:
                st.success(f"{'Added' if result['created'] else 'Already saved'}: {result['title']}")
    with st.form("manual", clear_on_submit=True):
        st.write("Or paste a job description")
        title = st.text_input("Job title")
        company = st.text_input("Company")
        place = st.text_input("Location ")
        mode = st.selectbox("Work mode", ["unknown", "onsite", "hybrid", "remote"])
        link = st.text_input("Apply URL (optional)")
        description = st.text_area("Job description", height=220)
        if st.form_submit_button("Add job"):
            if not (title and description):
                st.warning("Title and description are required.")
            elif result := run(lambda: client().post("/jobs", dict(
                    title=title, company=company or "Unknown company", location=place, work_mode=mode,
                    apply_url=link, description=description))):
                st.success("Added." if result["created"] else "This job was already saved.")

st.divider()
st.subheader("Jobs")
columns = st.columns(4)
text = columns[0].text_input("Filter by title or company")
where = columns[1].text_input("Filter by location")
work_mode = columns[2].selectbox("Work mode ", ["", "remote", "hybrid", "onsite"], format_func=lambda v: v or "any")
status = columns[3].selectbox("Saved state", ["", "new", "saved", "shortlisted", "dismissed"],
                              format_func=lambda v: v or "all open")
columns = st.columns(2)
min_score = columns[0].slider("Minimum match score", 0, 100, 0)
years = columns[1].slider("Experience required at most (years)", 0, 10, 10)

jobs = fetch("/jobs", q=text, location=where, work_mode=work_mode, status=status, min_score=min_score,
             max_experience=years if years < 10 else None)
st.caption(f"{len(jobs)} jobs")
for job in jobs[:50]:
    score = "not scored" if job["score"] is None else f"{job['score']}%"
    mock = " :red[MOCK - not a real job]" if job["is_mock"] else ""
    with st.expander(f"{score} | {job['title']} - {job['company']} | {job['location'] or 'location not stated'}{mock}"):
        detail = fetch(f"/jobs/{job['id']}")
        needed = detail["min_experience_years"]
        st.caption(f"Source: {job['source']} | Mode: {job['work_mode']} | Posted: {job['posted_at'] or 'unknown'} | "
                   f"Experience: {'not stated' if needed is None else f'{needed:g}+ years'} | "
                   f"Salary: {job['salary'] or 'not stated'} | State: {job['status']}")
        st.markdown("**Required skills:** " + (", ".join(detail["required_skills"]) or "not identified"))
        st.markdown("**Preferred skills:** " + (", ".join(detail["preferred_skills"]) or "none listed"))
        if detail["match"]:
            st.write(detail["match"]["explanation"])
        st.text(detail["description"][:3000])
        if job["apply_url"]:
            st.link_button("Open original listing", job["apply_url"])
        buttons = st.columns(3)
        for column, (label, value) in zip(buttons, [("Save", "saved"), ("Shortlist", "shortlisted"),
                                                    ("Dismiss", "dismissed")]):
            if column.button(label, key=f"{value}{job['id']}"):
                if run(lambda: client().post(f"/jobs/{job['id']}/status", {"status": value})):
                    flash(f"{job['title']}: {value}")
                    st.rerun()
if len(jobs) > 50:
    st.caption("Showing the first 50. Use the filters to narrow the list.")
