"""MOCK source for demos and tests. These are NOT real jobs.

Every record is flagged `is_mock`, named "[MOCK]" and has no apply link, so it
cannot be mistaken for a real opening or applied to. It is disabled by default.
"""
from __future__ import annotations

from app.backend.schemas import JobPosting
from app.services.job_sources.base import JobSource

_SAMPLES = [
    ("Junior Gen AI Developer", "[MOCK] Sample Labs", "Ahmedabad, Gujarat, India", "hybrid",
     "Requirements:\n- Python, LangChain and RAG\n- FastAPI and REST APIs\n- 0-1 years of experience\n"
     "- Bachelor degree in computer science\nNice to have:\n- Kubernetes\n- Production monitoring"),
    ("Machine Learning Engineer Intern", "[MOCK] Example Analytics", "Remote - India", "remote",
     "Requirements:\n- Python, Pandas, NumPy, Scikit-learn\n- Basic statistics\n- Freshers welcome\n"
     "Preferred:\n- PyTorch\n- Docker"),
    ("Senior AI Engineer", "[MOCK] Placeholder Systems", "Bengaluru, India", "onsite",
     "Requirements:\n- 6+ years of experience in Python and Machine Learning\n- Kubernetes, AWS, MLOps"),
]


class MockSource(JobSource):
    name, label = "mock", "MOCK data (not real jobs)"

    def fetch(self, client, query):
        return [
            JobPosting(
                external_id=f"mock-{index}", title=title, company=company, location=location,
                work_mode=mode, description="MOCK POSTING - NOT A REAL JOB.\n" + description,
                source=self.name, apply_url="", is_mock=True,
            )
            for index, (title, company, location, mode, description) in enumerate(_SAMPLES, 1)
        ]
