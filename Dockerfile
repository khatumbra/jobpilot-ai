FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# CPU-only PyTorch first, otherwise sentence-transformers pulls several GB of CUDA.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY run.py ./
COPY .streamlit ./.streamlit

RUN useradd --create-home jobpilot && mkdir -p data generated && chown -R jobpilot /app
USER jobpilot

EXPOSE 8000 8501
CMD ["uvicorn", "app.backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
