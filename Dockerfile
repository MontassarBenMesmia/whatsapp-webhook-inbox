FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY inbox/ inbox/
COPY --from=web /web/out web/out
RUN useradd --system --uid 10001 inbox
USER inbox
EXPOSE 8000
CMD ["uvicorn", "inbox.app:from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]
