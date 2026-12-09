FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml .
COPY src ./src
RUN pip install --no-cache-dir ".[anthropic,openai]"

RUN useradd --create-home app
USER app
ENV USAGE_DB=/tmp/usage.sqlite PORT=8000
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"
# Hosts such as Render set $PORT; default to 8000 locally
CMD ["sh", "-c", "uvicorn ddcopilot.app:app --host 0.0.0.0 --port ${PORT}"]
