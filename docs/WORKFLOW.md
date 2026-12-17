# Agent workflow

Defined in `app/workflows/graph.py`. "⏸" marks a human checkpoint (`interrupt()`).

```mermaid
flowchart TD
    A([start]) --> B[parse_resume] --> C[collect_preferences] --> D[search_jobs, retries]
    D --> E[deduplicate_jobs] --> F[analyze_jobs] --> G[match_jobs] --> H[rank_jobs]
    H -->|nothing recommended| R[report]
    H --> I[⏸ select_job]
    I -->|none| R
    I --> J[generate_materials] --> K[⏸ human_review]
    K -->|rejected| T[track]
    K -->|approved| L[application_assistance] --> M[⏸ submission_approval]
    M -->|boxes missing| M
    M -->|declined| T
    M -->|approved| N[apply_to_job]
    N -->|not submitted| O[⏸ confirm_submission]
    N -->|submitted| T
    O --> T --> R --> Z([end])
```

## Checkpoints and what to send

`POST /api/workflow/{run_id}/resume` with `{"value": ...}`:

| Pending type | Value |
|---|---|
| `select_job` | `{"job_id": 12}` or `{"job_id": null}` |
| `review_materials` | `{"approve": true}` |
| `approve_application` | `{"approve": true, "mode": "manual", "confirmations": {"share_personal_info": true, "resume_selected": true, "cover_letter_selected": true, "answers_reviewed": true}}` |
| `confirm_submission` | `{"submitted": true}` |

Only the literal `true` counts as approval.

## State, persistence and recovery

* State type: `app/workflows/state.py`. `logs` and `errors` use reducers, so steps append.
* Every step is checkpointed to `data/checkpoints.db`. A paused run survives a restart:
  paste its run ID on the Agent Workflow page.
* `search_jobs` has a retry policy, and one failing source never stops the others.
* If any step raises, the run shows `error`; `POST /api/workflow/{run_id}/retry` continues
  from that step.
* A resumed node runs again from its first line, so interrupt nodes change nothing before
  calling `interrupt()`.

## What the workflow never does

It never submits a form. In browser mode it fills fields and leaves the Submit button to
you. Automatic submission exists only as a separate, opt-in action on the Apply Assistant
page.
