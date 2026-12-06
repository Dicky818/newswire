FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ENVIRONMENT=production SCHEDULER_ENABLED=false LOCAL_AUTO_PROCESS=true FETCH_INTERVAL_MINUTES=60 PUBLIC_FULL_TEXT=false
ENV TRANSLATION_ENABLED=true TRANSLATION_MODELS_DIR=/app/translation_models TRANSLATION_LIMIT=40 TRANSLATION_BUDGET_SECONDS=35 OMP_NUM_THREADS=1
WORKDIR /app
COPY pyproject.toml requirements.lock ./
COPY app ./app
COPY feeds.json ./feeds.json
COPY scripts ./scripts
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-cache-dir --no-deps . && python scripts/prepare_translation_models.py --output-dir /app/translation_models && mkdir -p /app/data && chown -R 10001:10001 /app
ENV HOME=/app/data
USER 10001:10001
# Set PUBLIC_SITE_URL at runtime to the actual canonical HTTPS origin when deploying.
ENV PUBLIC_SITE_URL=""
EXPOSE 3000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-3000} --workers 1 --proxy-headers"]
