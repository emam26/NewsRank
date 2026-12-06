FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY requirements-serving.txt ./
RUN pip install --no-cache-dir -r requirements-serving.txt && \
    useradd --create-home --uid 10001 newsrank && \
    mkdir -p /app/data && chown newsrank:newsrank /app/data
COPY src ./src
USER newsrank
EXPOSE 8001
CMD ["uvicorn", "newsrank.api:app", "--host", "0.0.0.0", "--port", "8001", "--limit-concurrency", "32", "--no-access-log"]
