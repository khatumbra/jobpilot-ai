"""Settings page."""
import streamlit as st

from app.frontend.components.widgets import client, fetch, flash, run, show_flash

st.title("Settings")
show_flash()
settings = fetch("/settings")
prefs, llm = settings["preferences"], settings["llm"]


def items(text: str) -> list[str]:
    return [v.strip() for v in text.replace("\n", ",").split(",") if v.strip()]


with st.form("preferences"):
    st.subheader("Job preferences")
    roles = st.text_area("Target roles (comma separated)", ", ".join(prefs["target_roles"]))
    left, right = st.columns(2)
    location = left.text_input("Preferred location", prefs["location"])
    levels = ["fresher", "junior", "mid", "senior"]
    level = right.selectbox("Experience level", levels, levels.index(prefs["experience_level"]))
    interns = left.checkbox("Include internships", prefs["include_internships"])
    remote = right.checkbox("Include remote jobs", prefs["include_remote"])
    relocate = left.checkbox("Willing to relocate", prefs["willing_to_relocate"])
    threshold = st.slider("Recommend jobs scoring at least", 0, 100, prefs["match_threshold"])
    limit = st.number_input("Daily limit of new jobs", 1, 1000, prefs["daily_job_limit"])

    st.subheader("Company career boards")
    st.caption("Use the short name from the careers page address, e.g. boards.greenhouse.io/NAME, "
               "jobs.lever.co/NAME or jobs.ashbyhq.com/NAME.")
    greenhouse = st.text_input("Greenhouse", ", ".join(prefs["greenhouse_boards"]))
    lever = st.text_input("Lever", ", ".join(prefs["lever_companies"]))
    ashby = st.text_input("Ashby", ", ".join(prefs["ashby_boards"]))
    source_names = [s["name"] for s in fetch("/sources")]
    enabled = st.multiselect("Enabled sources", source_names, prefs["enabled_sources"],
                             help="'mock' is fake data for trying the app out.")

    st.subheader("Match score weights")
    columns = st.columns(4)
    weights = {
        name: columns[i % 4].number_input(name.replace("_", " "), 0.0, max(1.0, float(value)), float(value), 0.05)
        for i, (name, value) in enumerate(prefs["weights"].items())
    }

    st.subheader("Privacy and automation")
    retention = st.number_input("Delete untouched jobs after (days)", 1, 3650, prefs["retention_days"])
    auto = st.checkbox("Allow the browser assistant to press Submit (after your approval)", prefs["allow_auto_submit"])
    domains = st.text_input("Websites where that is allowed (domains)", ", ".join(prefs["auto_submit_domains"]),
                            help="Only add sites whose terms permit automated submission.")
    if st.form_submit_button("Save preferences", type="primary"):
        data = {**prefs, "target_roles": items(roles), "location": location, "experience_level": level,
                "include_internships": interns, "include_remote": remote, "willing_to_relocate": relocate,
                "match_threshold": threshold, "daily_job_limit": limit, "greenhouse_boards": items(greenhouse),
                "lever_companies": items(lever), "ashby_boards": items(ashby), "enabled_sources": enabled,
                "weights": weights, "retention_days": retention, "allow_auto_submit": auto,
                "auto_submit_domains": items(domains)}
        if run(lambda: client().put("/settings/preferences", data)):
            flash("Preferences saved. Score jobs again to apply new weights.")
            st.rerun()

st.subheader("API keys")
state = "configured" if llm["configured"] else "not configured - the app uses offline rules and templates"
st.write(f"LLM: **{llm['provider']}** ({state}). Keys are stored in `.env` and never displayed.")
if llm.get("last_error"):
    st.warning("Last AI problem: " + llm["last_error"])
with st.form("secrets", clear_on_submit=True):
    providers = ["gemini", "openai_compatible", "none"]
    provider = st.selectbox("Provider", providers,
                            providers.index(llm["provider"]) if llm["provider"] in providers else 0)
    gemini_key = st.text_input("Gemini API key" + (" (set)" if llm["gemini_key_set"] else ""), type="password")
    gemini_model = st.text_input("Gemini model", llm["gemini_model"])
    base_url = st.text_input("OpenAI-compatible base URL (Groq, OpenRouter, Ollama)", llm["openai_base_url"])
    openai_model = st.text_input("OpenAI-compatible model", llm["openai_model"])
    openai_key = st.text_input("OpenAI-compatible key" + (" (set)" if llm["openai_key_set"] else ""), type="password")
    adzuna_id = st.text_input("Adzuna app ID" + (" (set)" if settings["adzuna"]["configured"] else ""), type="password")
    adzuna_key = st.text_input("Adzuna app key", type="password")
    st.caption("With an LLM enabled, resume text (without e-mail and phone) and job descriptions are sent to "
               "that provider. Free tiers may use your data to improve their models: check the terms.")
    if st.form_submit_button("Save keys"):
        values = {"llm_provider": provider, "openai_base_url": base_url, "openai_model": openai_model}
        if gemini_model.strip():  # an empty model name would break every AI call
            values["gemini_model"] = gemini_model.strip()
        # Blank key fields keep the existing value.
        values.update({k: v for k, v in {"gemini_api_key": gemini_key, "openai_api_key": openai_key,
                                          "adzuna_app_id": adzuna_id, "adzuna_app_key": adzuna_key}.items() if v})
        if run(lambda: client().put("/settings/secrets", {"values": values})):
            flash("Saved.")
            st.rerun()

st.subheader("Data cleanup")
if st.button("Delete old data now"):
    if result := run(lambda: client().post("/reports/purge")):
        st.success(f"Removed {result['jobs_removed']} jobs and {result['export_folders_removed']} export folders.")
