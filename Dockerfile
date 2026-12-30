# Run the digest anywhere (cron, a server, Kubernetes):
#   docker build -t news-digest .
#   docker run --rm -e GEMINI_API_KEY -e SLACK_WEBHOOK_URL -v "$PWD/history:/app/history" news-digest
FROM python:3.15-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY digest_agent.py ./
COPY news_digest/ news_digest/
COPY configs/ configs/

# Mount /app/history to keep the 7-day memory between runs
VOLUME ["/app/history"]
ENTRYPOINT ["python", "digest_agent.py"]
