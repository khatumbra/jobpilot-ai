"""Application Materials page."""
import streamlit as st

from app.frontend.components.widgets import client, fetch, flash, job_picker, need_resume, run, show_flash

st.title("Application Materials")
show_flash()
resume = need_resume()
job = job_picker("materials_job") if resume else None
if not job:
    st.stop()

for kind, title in (("resume", "Tailored resume"), ("cover_letter", "Cover letter")):
    st.subheader(title)
    if st.button(f"Generate {title.lower()}", key=f"gen_{kind}"):
        with st.spinner("Writing..."):
            if run(lambda: client().post(f"/materials/{job['id']}/{kind}")):
                flash(f"{title} generated.")
                st.rerun()
    versions = [m for m in fetch("/materials", job_id=job["id"]) if m["kind"] == kind and m["resume_id"] == resume["id"]]
    if not versions:
        st.caption("None yet.")
        continue
    by_id = {m["id"]: m for m in versions}
    # The newest id is part of the key so a new version is selected automatically.
    chosen = st.selectbox(
        "Version", list(by_id), key=f"ver_{kind}_{versions[0]['id']}",
        format_func=lambda i: f"v{by_id[i]['version']} ({by_id[i]['generator']}, {by_id[i]['created_at']})",
    )
    material = by_id[chosen]
    for warning in material["warnings"]:
        st.warning(warning)
    edit_tab, preview_tab = st.tabs(["Edit", "Preview"])
    with edit_tab:
        content = st.text_area("Content", material["content"], height=380, key=f"text_{chosen}",
                               help="# name, ## section, ### item, - bullet")
        if st.button("Save as new version", key=f"save_{chosen}"):
            if run(lambda: client().put(f"/materials/{chosen}", {"content": content})):
                flash("Saved as a new version.")
                st.rerun()
    with preview_tab:
        st.markdown(material["content"].replace("\n", "  \n"))
    left, right = st.columns(2)
    for column, fmt in ((left, "pdf"), (right, "docx")):
        column.download_button(
            f"Download {fmt.upper()}", client().download(f"/materials/{chosen}/export/{fmt}"),
            f"{kind}_{job['id']}_v{material['version']}.{fmt}", key=f"dl_{fmt}_{chosen}",
        )
st.caption("Always read a document before sending it. You are responsible for what it says.")
