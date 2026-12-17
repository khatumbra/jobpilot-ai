"""My Resume page: upload, review, edit and manage versions."""
import pandas as pd
import streamlit as st

from app.frontend.components.api_client import ApiError
from app.frontend.components.widgets import client, fetch, flash, run, show_flash

st.title("My Resume")
show_flash()

with st.form("upload", clear_on_submit=True):
    upload = st.file_uploader("Upload a PDF or DOCX resume", type=["pdf", "docx"])
    if st.form_submit_button("Upload and parse") and upload:
        with st.spinner("Parsing..."):
            result = run(lambda: client().post("/resumes", files={"file": (upload.name, upload.getvalue())}))
        if result:
            flash("Resume parsed. Check every field below, then save.")
            st.rerun()

resumes = fetch("/resumes")
if not resumes:
    st.info("Your file stays on this computer.")
    st.stop()

by_id = {r["id"]: r for r in resumes}
active_id = next((r["id"] for r in resumes if r["is_active"]), resumes[0]["id"])
selected = st.selectbox(
    "Resume version", list(by_id), index=list(by_id).index(active_id),
    format_func=lambda i: f"v{i}: {by_id[i]['label']}" + (" (active)" if by_id[i]["is_active"] else ""),
)
resume = by_id[selected]
profile = resume["profile"]

columns = st.columns(3)
if columns[0].button("Use this version", disabled=resume["is_active"]):
    if run(lambda: client().post(f"/resumes/{selected}/activate")):
        st.rerun()
try:
    original = client().download(f"/resumes/{selected}/file")
except ApiError as error:
    original = None
    columns[1].warning(str(error))
if original is not None:
    columns[1].download_button("Download original", original, resume["label"])
with columns[2].popover("Delete this resume"):
    st.write("Deletes the file, the parsed data and documents generated from it.")
    if st.button("Delete permanently", type="primary"):
        if run(lambda: client().delete(f"/resumes/{selected}")):
            flash("Resume deleted.")
            st.rerun()

if not resume["confirmed"]:
    st.warning(f"Parsed with the {resume['parser']} parser. Please review and save before applying anywhere.")

st.subheader("Skills")
st.write(" ".join(f"`{s}`" for s in profile["skills"]) or "No skills found.")


def lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def table(title: str, rows: list[dict], columns_: list[str], key: str) -> list[dict]:
    """Editable table; list fields are shown as text separated by ' | '."""
    st.markdown(f"**{title}**")
    shown = [{c: " | ".join(r[c]) if isinstance(r[c], list) else r[c] for c in columns_} for r in rows]
    edited = st.data_editor(pd.DataFrame(shown, columns=columns_, dtype=str), num_rows="dynamic",
                            hide_index=True, key=key)
    result = []
    for row in edited.fillna("").to_dict("records"):
        if any(str(v).strip() for v in row.values()):
            result.append({
                k: [p.strip() for p in str(v).split("|") if p.strip()] if k in ("bullets", "technologies")
                else str(v).strip()
                for k, v in row.items()
            })
    return result


st.subheader("Edit profile")
with st.form(f"profile_{selected}"):
    left, right = st.columns(2)
    name = left.text_input("Name", profile["name"])
    email = right.text_input("Email", profile["email"])
    phone = left.text_input("Phone", profile["phone"])
    location = right.text_input("Location", profile["location"])
    years = left.number_input("Years of professional experience (not internships)", 0.0, 60.0,
                              float(profile["total_experience_years"]), 0.5)
    links = right.text_area("Links (one per line)", "\n".join(profile["links"]))
    summary = st.text_area("Career summary", profile["summary"])
    skills = st.text_area("Skills (comma separated)", ", ".join(profile["skills"]))
    st.caption("In the tables, separate bullet points and technologies with |")
    education = table("Education", profile["education"], ["degree", "institution", "year", "details"], f"edu{selected}")
    projects = table("Projects", profile["projects"], ["name", "technologies", "bullets", "link"], f"pro{selected}")
    experience = table("Experience", profile["experience"], ["title", "company", "duration", "bullets"], f"exp{selected}")
    certifications = st.text_area("Certifications (one per line)", "\n".join(profile["certifications"]))
    if st.form_submit_button("Save profile", type="primary"):
        data = dict(
            name=name, email=email, phone=phone, location=location, total_experience_years=years,
            links=lines(links), summary=summary,
            skills=[s.strip() for s in skills.replace("\n", ",").split(",") if s.strip()],
            education=education, projects=projects, experience=experience,
            certifications=lines(certifications),
        )
        if run(lambda: client().put(f"/resumes/{selected}/profile", data)):
            flash("Profile saved. Run matching again to refresh scores.")
            st.rerun()
