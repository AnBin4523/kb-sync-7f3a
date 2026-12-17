FROM python:3.12-slim

WORKDIR /app
# Print logs immediately so the cloud log viewer sees them as they happen
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY scraper.py uploader.py main.py ./

# Runs one sync and exits; the scheduler starts a fresh container each day
CMD ["python", "main.py"]
