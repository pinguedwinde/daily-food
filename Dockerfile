FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./
COPY templates ./templates
COPY static ./static
COPY data/seed ./data/seed

# Utilisateur sans privilèges ; /data (base SQLite) et static/uploads (photos) sont des volumes
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data /app/static/uploads \
    && chown -R app:app /data /app/static/uploads
USER app

ENV HOST=0.0.0.0 PORT=8421 DAILY_FOOD_DB=/data/daily_food.db
EXPOSE 8421
VOLUME ["/data", "/app/static/uploads"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/login' % os.environ['PORT'], timeout=4)"

CMD ["python", "app.py"]
