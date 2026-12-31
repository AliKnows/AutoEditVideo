FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PUBLISHER_DATABASE=/data/publisher.sqlite3
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && addgroup --system --gid 10001 publisher \
    && adduser --system --uid 10001 --ingroup publisher publisher \
    && mkdir -p /srv/publisher /data \
    && chown -R publisher:publisher /srv/publisher /data
WORKDIR /srv
COPY requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt
COPY __init__.py app.py store.py content_posting.py buffer_client.py buffer_service.py buffer_models.py /srv/publisher/
RUN chown -R publisher:publisher /srv/publisher
USER 10001:10001
EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=3)"]
CMD ["uvicorn", "publisher.app:app", "--host", "0.0.0.0", "--port", "8100", "--no-access-log"]
