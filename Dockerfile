FROM node:22.16.0-bookworm-slim@sha256:048ed02c5fd52e86fda6fbd2f6a76cf0d4492fd6c6fee9e2c463ed5108da0e34 AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12.11-slim-bookworm@sha256:519591d6871b7bc437060736b9f7456b8731f1499a57e22e6c285135ae657bf7 AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
    PIP_NO_CACHE_DIR=1 HOME=/tmp \
    LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib:/usr/local/lib/python3.12/site-packages/nvidia/cuda_runtime/lib:/usr/local/lib/python3.12/site-packages/nvidia/cuda_nvrtc/lib:/usr/local/lib/python3.12/site-packages/nvidia/cufft/lib:/usr/local/lib/python3.12/site-packages/nvidia/curand/lib:/usr/local/nvidia/lib:/usr/local/nvidia/lib64
RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng=1.51+dfsg-10+deb12u2 libsndfile1=1.2.0-1+deb12u1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.lock /tmp/aiuto-requirements.txt
COPY backend/requirements-gpu.lock /tmp/aiuto-requirements-gpu.txt
RUN pip install -r /tmp/aiuto-requirements.txt \
    && pip install --no-deps -r /tmp/aiuto-requirements-gpu.txt && pip check
RUN useradd --system --uid 10001 --no-create-home aiuto
COPY backend/ backend/
COPY migrations/ migrations/
COPY prompts/ prompts/
COPY fixtures/ fixtures/
COPY tests/ tests/
COPY --from=ui /ui/dist/ site/
USER 10001
CMD ["uvicorn", "backend.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
