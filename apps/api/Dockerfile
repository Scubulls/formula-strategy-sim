FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock* ./
COPY packages ./packages
COPY apps/api ./apps/api

RUN uv sync --python 3.12 --frozen --package f1-api || uv sync --python 3.12 --package f1-api

EXPOSE 8000

CMD ["uv", "run", "--python", "3.12", "uvicorn", "f1_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
