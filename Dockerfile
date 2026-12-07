FROM python:3.12-slim

WORKDIR /app

# Dependências primeiro: se só o código mudar, o Docker reaproveita esta camada.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/

EXPOSE 8000
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
