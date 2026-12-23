FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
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
