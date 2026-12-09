FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
# Exact third-party versions, the same ones CI tests (scripts/lock-python.sh).
COPY requirements/requirements.txt /build/python.lock
COPY microservices/volatility-surface-builder /build/volatility-surface-builder
RUN pip install --no-cache-dir -c /build/python.lock '/build/volatility-surface-builder[live]' && useradd --system --uid 10001 app
USER app
EXPOSE 8002
CMD ["uvicorn", "vol_surface_builder.api:app", "--host", "0.0.0.0", "--port", "8002"]
