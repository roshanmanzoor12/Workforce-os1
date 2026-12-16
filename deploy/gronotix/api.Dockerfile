FROM python:3.12-slim-bookworm
WORKDIR /srv/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home worker
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic*.ini ./
COPY deploy/gronotix/start_api.py .
USER worker
CMD ["python","start_api.py"]
