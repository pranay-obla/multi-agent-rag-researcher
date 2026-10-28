# Multi-stage build on python:3.13-slim, running as a non-root user on Cloud Run's $PORT.
# Dependencies go into a virtualenv, because `pip install --user` puts them in /root/.local, which the non-root
# user cannot read.

FROM python:3.13-slim AS build
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache
COPY requirements.txt requirements.lock ./
# requirements.lock pins the transitive dependencies too, so a rebuild installs the versions that were deployed.
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
# tiktoken downloads its tokenizer file on first use; fetch it now so a cold start doesn't wait on it.
RUN python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

FROM python:3.13-slim
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/tiktoken-cache /opt/tiktoken-cache
ENV PATH=/opt/venv/bin:$PATH \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache \
    PYTHONUNBUFFERED=1 \
    ANONYMIZED_TELEMETRY=False \
    AGENTSTATE_QUIET=1

# Only what the running app needs: code, page, metadata DB and the prebuilt read-only Chroma index.
# (PDFs, chunks, notes and tests stay out; see .dockerignore / .gcloudignore.)
COPY main.py ./
COPY src ./src
COPY static ./static
COPY data/papers.db ./data/papers.db
COPY chroma_index ./chroma_index

# Chroma keeps lock/WAL files next to its index, so the app user must own /app.
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080
CMD ["python", "main.py"]
