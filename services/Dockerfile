FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
ENV PYTHONUNBUFFERED=1
USER nobody
CMD ["sh", "-c", "exec uvicorn ${SERVICE_NAME}:app --host 0.0.0.0 --port 8000 --no-access-log --log-level warning"]
