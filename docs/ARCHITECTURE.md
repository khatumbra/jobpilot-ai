# Architecture

```mermaid
flowchart TB
    UI[Streamlit dashboard] -->|HTTP /api| API[FastAPI]
    CLI[run.py daily] --> AG
    API --> AG[Agents: use cases]
    API --> WF[LangGraph workflow]
    WF --> AG
    AG --> SV[Services: parser, matching, documents, sources, browser]
    AG --> DB[(SQLite / PostgreSQL)]
    WF --> CP[(Checkpoint DB)]
    SV --> LLM[Gemini or OpenAI-compatible, optional]
    SV --> EMB[Sentence Transformers or TF-IDF]
    SV --> SRC[Public job APIs]
    SV --> PW[Playwright subprocess]
    AG --> FS[Local files: resumes, exports]
```

## Layers

| Folder | Responsibility | May use |
|---|---|---|
| `app/frontend` | Pages and widgets. Holds no business logic. | the API only |
| `app/backend` | Routes, request validation, error mapping, security checks | agents, workflows |
| `app/workflows` | Step order, routing, human checkpoints | agents |
| `app/agents` | One use case each, combining services and the database | services, database |
| `app/services` | Pure logic: parsing, scoring, documents, job sources, browser | utils, schemas |
| `app/database` | ORM models, sessions, queries | utils |

An "agent" here is a focused component with one job. Most are deterministic on purpose:
predictable, testable and free. An LLM is used only where language generation or
understanding helps.

## Important decisions

**The LLM is optional.** `services/llm.py` returns `None` on any failure and every caller
has a rule-based fallback.

**The LLM cannot invent facts.** Parsed resume values must appear in the resume text.
Generated summaries, letters and answers pass `check_claims`, which rejects skills,
figures and degrees that the profile does not support. Job analysis may only add skills
that the description names. This check is a safety net, not a proof: it cannot catch every
vague exaggeration, so you still review everything.

**Scores are explainable.** Seven weighted components, each with a reason:

| Component | Default weight |
|---|---|
| Required skill coverage | 0.30 |
| Semantic similarity | 0.20 |
| Experience | 0.15 |
| All listed skills | 0.10 |
| Location | 0.10 |
| Title relevance | 0.10 |
| Education | 0.05 |

Eligibility is separate from the score: an experience gap over one year, a senior role, a
required higher degree or an incompatible location blocks the recommendation.

**Approval is bound to content.** Approval stores a SHA-256 of the apply URL, applicant
details, answers and both documents. Any change makes the hash differ and the approval
void.

**Checkpoints hold no personal data.** The workflow state carries IDs and scores, so
deleting a resume deletes the data.

**No vector database.** Matching compares one resume with one job at a time, so ChromaDB
would add a dependency without a benefit.

**The browser runs in a separate process**, so its window can stay open for you after the
API request ends.

## Data model

```mermaid
erDiagram
    RESUMES ||--o{ MATCHES : scored
    JOBS ||--o{ MATCHES : scored
    JOBS ||--o{ MATERIALS : tailored_for
    RESUMES ||--o{ MATERIALS : built_from
    JOBS ||--o| APPLICATIONS : has_at_most_one
    APPLICATIONS ||--o{ EVENTS : history
```

`APPLICATIONS.job_id` is unique, so the database itself prevents a duplicate application.
Company and title are copied onto the application so history survives job deletion.

Tables are created automatically at start-up. There are no migrations yet: if you change a
model after storing real data, add Alembic.
