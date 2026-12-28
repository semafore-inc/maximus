# The live server. It needs no GPU: the model runs in its own server. See SELF_HOSTING.md.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

# It listens to the network, so it does not start without MAXIMUS_TOKEN. SELF_HOSTING.md explains it.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src \
    SEMAFORE_HOST=0.0.0.0 PORT=8765

WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --no-deps --require-hashes -r requirements.lock
COPY src ./src
# Which commit this is, for whoever asks a running server. See src/maximus_server/revisions.py.
ARG MAXIMUS_REVISION=
ENV MAXIMUS_REVISION=${MAXIMUS_REVISION}

# Nothing is written to disk, so the container also runs with a read-only file system.
USER 10001:10001
# Python ends cleanly on SIGINT. As the first process of a container, it would not hear SIGTERM at all.
STOPSIGNAL SIGINT
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s CMD ["python", "-c", \
    "import os, urllib.request as r; r.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/health', timeout=2)"]
ENTRYPOINT ["python", "-m", "maximus_server"]
