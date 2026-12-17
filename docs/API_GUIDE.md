# API guide

Base URL `http://127.0.0.1:8000`. Interactive documentation with every schema: `/docs`.

If `JOBPILOT_API_TOKEN` is set, send it in the `X-API-Token` header.

Errors look like `{"detail": "..."}`: 400 bad input, 401 token, 403 cross-site request,
404 not found, 409 approval missing or duplicate application, 422 validation.

## Resumes
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/resumes` | List versions |
| POST | `/api/resumes` | Upload (`multipart`, field `file`) |
| PUT | `/api/resumes/{id}/profile` | Save the reviewed profile |
| POST | `/api/resumes/{id}/activate` | Use this version |
| GET | `/api/resumes/{id}/file` | Download the original |
| DELETE | `/api/resumes/{id}` | Delete it and derived data |

## Jobs and matching
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/jobs` | Filters: `q, location, work_mode, status, source, max_experience, min_score, include_mock` |
| GET / DELETE | `/api/jobs/{id}` | Details with analysis and match / delete |
| POST | `/api/jobs` | Add a job manually |
| POST | `/api/jobs/import-url` | `{"url": "..."}` |
| POST | `/api/jobs/search` | `{"roles": [], "location": "", "sources": []}`, all optional |
| POST | `/api/jobs/{id}/status` | `new, saved, shortlisted, dismissed` |
| GET | `/api/sources`, `/api/search-links?role=` | Source status, manual search links |
| POST | `/api/matches`, `/api/matches/{id}` | Score all / analyse one |

## Documents and applications
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/materials/{job_id}/{resume|cover_letter}` | Generate |
| GET | `/api/materials?job_id=` | Versions |
| PUT | `/api/materials/{id}` | Save an edit as a new version |
| GET | `/api/materials/{id}/export/{pdf|docx}` | Download |
| POST | `/api/applications/prepare` | `{"job_id": 1}` |
| PUT | `/api/applications/{id}/answers` | `[{"question": "", "answer": ""}]` |
| POST | `/api/applications/{id}/approve` | Four confirmations, all `true` |
| POST | `/api/applications/{id}/assist` | `{"mode": "manual"|"browser", "submit": false}` |
| POST | `/api/applications/{id}/confirm-submitted` | Record as Applied |
| GET | `/api/applications` | `status, search, sort` |
| GET / PATCH / DELETE | `/api/applications/{id}` | Detail and history / update / delete |
| GET | `/api/statuses` | Allowed statuses |

## Workflow, reports, settings
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/workflow/start` | `{"run_search": true}` |
| GET | `/api/workflow/{run_id}` | Status and pending decision |
| POST | `/api/workflow/{run_id}/resume` | See [WORKFLOW.md](WORKFLOW.md) |
| POST | `/api/workflow/{run_id}/retry` | Retry a failed step |
| GET | `/api/reports/dashboard`, `/api/reports/daily` | Statistics and summary |
| POST | `/api/reports/purge` | Apply data retention |
| GET | `/api/settings` | Preferences; keys only as set / not set |
| PUT | `/api/settings/preferences`, `/api/settings/secrets` | Update |

## Example (PowerShell)
```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/jobs/search -Method Post -ContentType application/json -Body '{"sources":["remotive"]}'
```
