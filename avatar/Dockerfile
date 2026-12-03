# Local avatar generator (SDXL base 1.0 with diffusers, YuNet face detector) and the voice converter (OpenVoice V2).
FROM python:3.12.11-slim-bookworm@sha256:519591d6871b7bc437060736b9f7456b8731f1499a57e22e6c285135ae657bf7
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
    DIFFUSERS_NO_ADVISORY_WARNINGS=1 TRANSFORMERS_OFFLINE=1 PIP_NO_CACHE_DIR=1 HOME=/tmp
WORKDIR /app
COPY avatar/requirements.lock /tmp/avatar-requirements.txt
RUN pip install -r /tmp/avatar-requirements.txt && pip check
RUN useradd --system --uid 10001 --no-create-home aiuto
COPY backend/__init__.py backend/db.py backend/avatar_service.py backend/voice_service.py backend/
COPY backend/openvoice/ backend/openvoice/
USER 10001
CMD ["python", "-m", "backend.avatar_service"]
