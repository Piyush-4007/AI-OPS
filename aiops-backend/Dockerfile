FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --no-create-home app
COPY *.py replay.json anomaly_model.pkl ./
USER 10001
EXPOSE 5000
# One worker: the incident watcher must run only once.
CMD ["gunicorn", "--bind=0.0.0.0:5000", "--workers=1", "--threads=16", "--timeout=90", "--worker-tmp-dir=/dev/shm", "--no-control-socket", "app:app"]
