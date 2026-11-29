FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright HF_HOME=/opt/hf
WORKDIR /app
# libatomic1: needed by Playwright's bundled Node.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt constraints.txt ./
# CPU-only torch: the default Linux build pulls in gigabytes of CUDA libraries.
RUN pip install --no-cache-dir torch -c constraints.txt \
    --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
RUN playwright install --with-deps --only-shell chromium && rm -rf /var/lib/apt/lists/*
RUN python -c "from sentence_transformers import SentenceTransformer as S; S('all-MiniLM-L6-v2')"
# The embedding model is in the image, so nothing is downloaded at run time.
ENV HF_HUB_OFFLINE=1
RUN useradd --create-home --uid 10001 app
COPY docker-entrypoint.sh /usr/local/bin/
COPY backend/ /app/
RUN chmod 755 /usr/local/bin/docker-entrypoint.sh && mkdir -p /app/logs /data \
    && chown app:app /app/logs /data
EXPOSE 8000
# No secrets here: GROQ_API_KEY comes from `fly secrets`.
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
