"""Semantic similarity between a resume and a job description.

Preferred backend: Sentence Transformers (understands meaning). The model is
about 90 MB and is downloaded on first use. Fallback: TF-IDF from scikit-learn
(word overlap only, but instant and offline). The backend used is reported with
every score so the user knows what they are looking at.

ChromaDB is deliberately not used: we compare one resume with one job at a time,
so there is nothing to index or retrieve.
"""
from __future__ import annotations

from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.utils.config import get_config
from app.utils.logging import get_logger

log = get_logger("embeddings")

# Raw cosine values are rescaled to 0..1; typical ranges differ per backend.
_RANGE = {"sentence-transformers": (0.10, 0.70), "tf-idf": (0.0, 0.40)}


@lru_cache(maxsize=1)
def _load_model(name: str):
    try:
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(name)
    except Exception as error:  # noqa: BLE001 - not installed, offline, etc.
        log.warning("Sentence Transformers unavailable (%s); using TF-IDF", type(error).__name__)
        return None


def chunk_text(text: str, words: int = 180, overlap: int = 30) -> list[str]:
    """MiniLM only reads about 256 tokens, so long documents are split."""
    tokens = text.split()
    step = words - overlap
    return [" ".join(tokens[i : i + words]) for i in range(0, max(len(tokens) - overlap, 1), step)]


def _scale(value: float, backend: str) -> float:
    low, high = _RANGE[backend]
    return float(min(1.0, max(0.0, (value - low) / (high - low))))


def similarity(resume_text: str, job_text: str) -> tuple[float, str]:
    """Return (score between 0 and 1, backend name)."""
    config = get_config()
    if not resume_text.strip() or not job_text.strip():
        return 0.0, "tf-idf"
    if config.embeddings_backend != "tfidf":
        model = _load_model(config.embeddings_model)
        if model is not None:
            resume_vectors = model.encode(chunk_text(resume_text), normalize_embeddings=True)
            job_vectors = model.encode(chunk_text(job_text), normalize_embeddings=True)
            # For each part of the job, how well does the best part of the resume cover it?
            best = (job_vectors @ resume_vectors.T).max(axis=1)
            return _scale(float(best.mean()), "sentence-transformers"), "sentence-transformers"
    try:
        matrix = TfidfVectorizer(stop_words="english", ngram_range=(1, 2)).fit_transform(
            [resume_text, job_text]
        )
    except ValueError:  # nothing but stop words
        return 0.0, "tf-idf"
    return _scale(float(cosine_similarity(matrix[0], matrix[1])[0, 0]), "tf-idf"), "tf-idf"
