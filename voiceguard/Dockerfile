FROM python:3.12.10-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src VOICEGUARD_DB=/app/out/voiceguard2.db
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ src/
COPY configs/ configs/
COPY data/ data/
COPY web/ web/
COPY benchmarks/ benchmarks/

RUN useradd --create-home --uid 10001 app && mkdir -p /app/out && chown app:app /app/out
USER app
EXPOSE 8000

# Container clients are never loopback, so the API requires VOICEGUARD_API_KEY (see README).
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["python", "-m", "voiceguard", "serve", "--host", "0.0.0.0"]
