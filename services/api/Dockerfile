FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

COPY openapi.json ./openapi.json

COPY tests ./tests

RUN pip install --no-cache-dir pytest && python3 -m pytest tests/unit

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]