# syntax=docker/dockerfile:1
FROM node:20-alpine AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ ./backend/
COPY --from=frontend-build /app/backend/app/static ./backend/app/static
WORKDIR /app/backend
EXPOSE 8000
CMD ["sh", "-c", "flask --app wsgi db upgrade && flask --app wsgi seed && gunicorn --workers 1 --bind 0.0.0.0:${PORT:-8000} --timeout 120 --access-logfile - wsgi:app"]
