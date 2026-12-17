"""Skill vocabulary and extraction.

A hand-written vocabulary with aliases is used instead of asking an LLM, because
it is predictable, free, offline and testable. Add a line below to teach
JobPilot a new skill.
"""
from __future__ import annotations

import re

# "Canonical name|alias|alias". Matching is case-insensitive and on word boundaries.
_VOCABULARY = """
Python|python3
Java
JavaScript|js
TypeScript
C++
C#
Golang|go language
Rust
R programming|rstudio|r language
SQL|structured query language
MySQL
PostgreSQL|postgres
MongoDB
SQLite
Redis
HTML|html5
CSS|css3
React|react.js|reactjs
Node.js|nodejs
Django
Flask
FastAPI|fast api
REST APIs|rest api|restful|restful apis
GraphQL
Git
GitHub
Linux
Docker|containerization
Kubernetes|k8s
AWS|amazon web services
Azure|microsoft azure
GCP|google cloud|google cloud platform
CI/CD|ci cd|continuous integration
Terraform
Machine Learning|ml
Deep Learning
Natural Language Processing|nlp
Computer Vision
Generative AI|gen ai|genai
Large Language Models|llm|llms|large language model
Retrieval-Augmented Generation|rag|retrieval augmented generation
Prompt Engineering
Agentic AI|ai agents|agentic
LangChain
LangGraph
LlamaIndex|llama index
Hugging Face|huggingface
Transformers
Fine-tuning|fine tuning|finetuning|lora|qlora
Vector Databases|vector database|vector db|vector store
ChromaDB|chroma
FAISS
Pinecone
Weaviate
OpenAI API|openai
Gemini API|gemini
Embeddings|sentence transformers
TensorFlow
PyTorch|torch
Keras
Scikit-learn|sklearn|scikit learn
XGBoost
Pandas
NumPy
SciPy
Matplotlib
Seaborn
Plotly
OpenCV
NLTK
spaCy
BERT
YOLO
Statistics
Data Analysis|data analytics
Data Science
Data Structures
Algorithms
Object-Oriented Programming|oop|object oriented programming
Streamlit
Gradio
Jupyter
Power BI|powerbi
Tableau
Excel|ms excel
Apache Spark|spark|pyspark
Hadoop
Airflow|apache airflow
Kafka
MLflow
MLOps|ml ops
Model Deployment
Production Monitoring|model monitoring|observability
Microservices
Selenium
Playwright
BeautifulSoup|beautiful soup
Web Scraping
pytest|unit testing
Agile|scrum
Communication
"""


def _build() -> list[tuple[str, re.Pattern]]:
    patterns = []
    for line in _VOCABULARY.strip().splitlines():
        names = line.split("|")
        options = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        # Boundaries that also work for names ending in + or #.
        patterns.append((names[0], re.compile(rf"(?<![A-Za-z0-9_])(?:{options})(?![A-Za-z0-9_+#])", re.I)))
    return patterns


_PATTERNS = _build()


def extract_skills(text: str) -> list[str]:
    """Return canonical skills mentioned in `text`, in order of first mention."""
    found = []
    for name, pattern in _PATTERNS:
        match = pattern.search(text or "")
        if match:
            found.append((match.start(), name))
    return [name for _, name in sorted(found)]


def canonical(skill: str) -> str:
    """Map an alias to its canonical name; unknown skills are returned unchanged."""
    cleaned = skill.strip()
    for name, pattern in _PATTERNS:
        if pattern.fullmatch(cleaned):
            return name
    return cleaned


def normalise(skills: list[str]) -> dict[str, str]:
    """lower-case canonical name -> display name, without duplicates."""
    result: dict[str, str] = {}
    for skill in skills:
        name = canonical(skill)
        if name:
            result.setdefault(name.lower(), name)
    return result


# Having the skill on the left is reasonable evidence for the ones on the right.
IMPLIES = {
    "mysql": ["sql"], "postgresql": ["sql"], "sqlite": ["sql"],
    "langchain": ["large language models", "generative ai"],
    "langgraph": ["agentic ai", "large language models"],
    "retrieval-augmented generation": ["large language models", "generative ai"],
    "chromadb": ["vector databases"], "faiss": ["vector databases"],
    "pinecone": ["vector databases"], "weaviate": ["vector databases"],
    "fastapi": ["rest apis", "python"], "flask": ["python"], "django": ["python"],
    "scikit-learn": ["machine learning"], "pytorch": ["deep learning"],
    "tensorflow": ["deep learning"], "keras": ["deep learning"],
    "github": ["git"],
}


def expand_with_implied(skills: list[str]) -> set[str]:
    have = set(normalise(skills))
    for skill in list(have):
        have.update(IMPLIES.get(skill, []))
    return have
