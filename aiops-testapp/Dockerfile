FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --no-create-home app
COPY app.py traffic.py ./
USER 10001
EXPOSE 5001
# One worker: the stress state and statistics live in this process.
CMD ["gunicorn", "--bind=0.0.0.0:5001", "--workers=1", "--threads=16", "--worker-tmp-dir=/dev/shm", "--no-control-socket", "app:app"]
