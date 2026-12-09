FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
WORKDIR /build
COPY requirements-kb.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: --require-hashes     --prefix=/install -r requirements-kb.txt

# Explicit provisioning step: fetch the pinned model revision and verify every checksum.
# Build time is the only time this image touches the internet; the runtime is offline.
FROM build AS model
ENV PYTHONPATH=/install/lib/python3.12/site-packages
COPY services/__init__.py ./services/__init__.py
COPY services/kb/__init__.py services/kb/model.py services/kb/model_manifest.json ./services/kb/
COPY scripts/provision_model.py ./scripts/
RUN python -m scripts.provision_model --dest /models

FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
# Apply the Debian security fixes absent from this pinned base.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o APT::Update::Error-Mode=any update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --only-upgrade --no-install-recommends \
        bsdutils=1:2.38.1-5+deb12u4 \
        libblkid1=2.38.1-5+deb12u4 \
        libc-bin=2.36-9+deb12u15 \
        libc6=2.36-9+deb12u15 \
        libmount1=2.38.1-5+deb12u4 \
        libpam-modules-bin=1.5.2-6+deb12u3 \
        libpam-modules=1.5.2-6+deb12u3 \
        libpam-runtime=1.5.2-6+deb12u3 \
        libpam0g=1.5.2-6+deb12u3 \
        libsmartcols1=2.38.1-5+deb12u4 \
        libuuid1=2.38.1-5+deb12u4 \
        libzstd1=1.5.4+dfsg2-5+deb12u1 \
        mount=2.38.1-5+deb12u4 \
        util-linux-extra=2.38.1-5+deb12u4 \
        util-linux=2.38.1-5+deb12u4 \
        zlib1g=1:1.2.13.dfsg-1+deb12u1 \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 ideaxis && useradd --uid 10001 --gid 10001 --no-create-home ideaxis
WORKDIR /app
# HF_HUB_OFFLINE: the model is loaded from /models only; nothing is downloaded at runtime.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1     IDEAXIS_KB_MODELS_DIR=/models
COPY --from=build /install /usr/local
COPY --from=model /models /models
COPY shared/ ./shared/
COPY services/__init__.py ./services/__init__.py
COPY services/tools/__init__.py services/tools/sanitize.py ./services/tools/
COPY services/kb/ ./services/kb/
COPY migrations_kb/ ./migrations_kb/
COPY eval/retrieval/queries.human.yaml eval/retrieval/FREEZE.md ./eval/retrieval/
COPY alembic_kb.ini ./
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "services.kb.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
