FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
WORKDIR /app
# Exact third-party versions, the same ones CI tests (scripts/lock-python.sh).
COPY requirements/requirements.txt /build/python.lock
COPY microservices/volatility-surface-builder /build/volatility-surface-builder
RUN pip install --no-cache-dir -c /build/python.lock '/build/volatility-surface-builder[live]' && useradd --system --uid 10001 app
USER app
EXPOSE 8002
CMD ["uvicorn", "vol_surface_builder.api:app", "--host", "0.0.0.0", "--port", "8002"]
