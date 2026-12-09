FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
# Exact third-party versions, the same ones CI tests (scripts/lock-python.sh).
COPY requirements/requirements.txt /app/python.lock
COPY microservices/scraper-analysis/pyproject.toml /app/scraper-analysis/pyproject.toml
COPY microservices/scraper-analysis/src /app/scraper-analysis/src
COPY microservices/agentic-search /app/agentic-search
COPY microservices/jev-tool /app/jev-tool
RUN pip install --no-cache-dir -c /app/python.lock /app/agentic-search /app/jev-tool /app/scraper-analysis \
    && useradd --system --uid 10001 app
USER app
EXPOSE 8001
CMD ["uvicorn", "scraper_analysis.api:app", "--host", "0.0.0.0", "--port", "8001"]
