# The hosted server. Build it from the folder above this one:
#
#   docker build -f deploy/Dockerfile --target light     -t maximus:light .         no GPU, asks a hosted model
#   docker build -f deploy/Dockerfile --target rehearsal -t maximus:rehearsal .     the same, and a made-up model
#   docker build -f deploy/Dockerfile --target signin    -t maximus:signin .        the sign-in service
#   docker build -f deploy/Dockerfile --platform linux/amd64 -t maximus:hosted .    with vLLM, for a GPU

# vLLM. Each file of models/ names the one that it needs, and release.py puts it here.
ARG ENGINE=vllm/vllm-openai:v0.32.0-cu129@sha256:bc0445dac61accbf1c3b17fbb524a71eee0b1b32f55ba45952095e3be8991c3f

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS python
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1

FROM scratch AS server
COPY src/maximus_server /opt/maximus/src/maximus_server
COPY deploy/src/maximus_hosting /opt/maximus/src/maximus_hosting
COPY deploy/models/*.json /opt/maximus/models/

# Without an engine: the model runs at a hosted service. Its key is not in here, and comes as a file at the start.
FROM python AS light
COPY deploy/requirements.lock /tmp/
RUN pip install --no-cache-dir --no-deps --only-binary :all: --require-hashes -r /tmp/requirements.lock
COPY --from=server / /
# Which commit this is, for whoever asks a running server. See src/maximus_server/revisions.py.
ARG MAXIMUS_REVISION=
ENV MAXIMUS_REVISION=${MAXIMUS_REVISION}
ENV PYTHONPATH=/opt/maximus/src HOME=/tmp PORT=8765
RUN python3 -c "import maximus_hosting.server, maximus_server.app"
WORKDIR /tmp
USER 65532:65532
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s --start-period=1m CMD ["python3", "-c", \
    "import os, urllib.request as r; r.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/health', timeout=2)"]
CMD ["python3", "-m", "maximus_hosting"]

# For rehearsals: the same beside a made-up engine.
FROM light AS rehearsal
COPY deploy/rehearsal/bin/vllm /usr/local/bin/vllm
COPY deploy/rehearsal/models/*.json /opt/maximus/models/

FROM python AS signin
COPY deploy/requirements-signin.lock /tmp/
RUN pip install --no-cache-dir --no-deps --only-binary :all: --require-hashes -r /tmp/requirements-signin.lock \
    && install -d -o 65532 -g 65532 -m 0700 /data
COPY deploy/src/maximus_signin /opt/maximus/src/maximus_signin
ENV PYTHONPATH=/opt/maximus/src PORT=8770
USER 65532:65532
VOLUME /data
EXPOSE 8770
HEALTHCHECK --interval=30s --timeout=3s CMD ["python3", "-c", \
    "import os, urllib.request as r; r.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/health', timeout=2)"]
CMD ["python3", "-m", "maximus_signin"]

# The last one is what a platform builds. The weights are not in it: they are mounted, read-only.
FROM ${ENGINE} AS hosted
COPY deploy/requirements.lock deploy/requirements-cuda12.lock /tmp/maximus/
# Our packages, for the engine's own Python, but in a folder of their own, so that neither changes the other.
# UV_OVERRIDE and UV_INDEX_STRATEGY are cleared, because the engine's image sets them for its own packages.
RUN UV_OVERRIDE= UV_INDEX_STRATEGY=first-index uv pip install --system --no-config --no-cache --no-deps \
        --only-binary :all: --require-hashes --target /opt/maximus/packages -r /tmp/maximus/requirements.lock
# The engine for CUDA 12.9 comes with a torchcodec for CUDA 13, and stops at its start because of that.
RUN case "$CUDA_VERSION" in 12.*) \
        UV_OVERRIDE= UV_INDEX_STRATEGY=first-index uv pip install --system --no-config --no-cache --no-deps \
            --require-hashes --reinstall --index-url https://download.pytorch.org/whl/cu129 \
            -r /tmp/maximus/requirements-cuda12.lock ;; esac \
    && rm -r /tmp/maximus
COPY --from=server / /
# Which commit this is, for whoever asks a running server. See src/maximus_server/revisions.py.
ARG MAXIMUS_REVISION=
ENV MAXIMUS_REVISION=${MAXIMUS_REVISION}
# Everything that the engine writes goes to /tmp, so that the rest can be read-only. It only writes compiled code.
ENV PYTHONPATH=/opt/maximus/packages:/opt/maximus/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8765 \
    HOME=/tmp XDG_CACHE_HOME=/tmp/cache HF_HOME=/tmp/huggingface VLLM_CACHE_ROOT=/tmp/vllm NUMBA_CACHE_DIR=/tmp/numba \
    VLLM_USE_RUST_FRONTEND=0 VLLM_ENGINE_READY_TIMEOUT_S=3600
# It has to import both, with the packages of both, before it is worth sending anywhere.
RUN python3 -c "import maximus_hosting.server, maximus_server.app" \
    && env -u PYTHONPATH python3 -c "import vllm.multimodal.media.audio, vllm.entrypoints.cli.main"
WORKDIR /tmp
USER 65532:65532
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s --start-period=30m CMD ["python3", "-c", \
    "import os, urllib.request as r; r.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/health', timeout=2)"]
ENTRYPOINT []
CMD ["python3", "-m", "maximus_hosting"]
