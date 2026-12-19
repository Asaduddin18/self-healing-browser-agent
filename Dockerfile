ARG PLAYWRIGHT_VERSION=1.65.3
FROM mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble

ARG PLAYWRIGHT_VERSION
WORKDIR /app
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache
RUN python -m pip install --no-cache-dir --break-system-packages "playwright==${PLAYWRIGHT_VERSION}" "tiktoken==0.14.0" \
    && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"

COPY runtime/ ./runtime/
COPY perception/ ./perception/
COPY agent_loop/ ./agent_loop/
COPY recovery/ ./recovery/
COPY observability/ ./observability/
COPY evals/ ./evals/
COPY benchmarks/ ./benchmarks/

ENV PYTHONUNBUFFERED=1
USER pwuser
CMD ["python", "-m", "runtime.runner"]
