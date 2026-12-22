FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.14.0
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"

# Dependencies first, so that changing the code does not reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
COPY data ./data
RUN uv sync --locked --no-dev --no-editable

RUN useradd --create-home app && mkdir /state && chown app /state
USER app
ENV MODEL_CACHE=/state/models QDRANT_PATH=/state/qdrant
VOLUME /state
EXPOSE 8000
# The first start downloads the models and builds the index, which takes a few minutes.
ENV UNSTRUCTURED_SPACY_AUTO_INSTALL=false
HEALTHCHECK --start-period=10m --interval=15s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"
CMD ["docsrag", "serve", "--host", "0.0.0.0"]
