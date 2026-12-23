FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
WORKDIR /app
# Exact third-party versions, the same ones CI tests (scripts/lock-python.sh).
COPY requirements/requirements.txt /app/python.lock
COPY microservices/research-api/pyproject.toml /app/research-api/pyproject.toml
COPY microservices/research-api/src /app/research-api/src
COPY microservices/decision-maker/pyproject.toml /app/decision-maker/pyproject.toml
COPY microservices/decision-maker/src /app/decision-maker/src
COPY microservices/jev-tool /app/jev-tool
RUN pip install --no-cache-dir -c /app/python.lock "/app/research-api" "/app/decision-maker[pg,agent]" /app/jev-tool \
    && useradd --system --uid 10001 app
USER app
EXPOSE 8000
CMD ["uvicorn", "research_api.app:app", "--host", "0.0.0.0", "--port", "8000"]
