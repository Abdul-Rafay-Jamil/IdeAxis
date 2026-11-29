FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
WORKDIR /build
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: --require-hashes \
    --prefix=/install -r requirements.txt

FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
RUN groupadd --gid 10001 ideaxis && useradd --uid 10001 --gid 10001 --no-create-home ideaxis
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=build /install /usr/local
COPY shared/ ./shared/
COPY services/__init__.py ./services/__init__.py
COPY services/gateway/ ./services/gateway/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "services.gateway.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
