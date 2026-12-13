ARG PLAYWRIGHT_VERSION=1.65.3
FROM mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble

ARG PLAYWRIGHT_VERSION
WORKDIR /app
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache
RUN python -m pip install --no-cache-dir --break-system-packages "playwright==${PLAYWRIGHT_VERSION}" "tiktoken==0.14.0" \
    && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
COPY chapter1/runner.py chapter1/metrics.py chapter1/testbed.html chapter1/testbed.py chapter1/browser_events.py chapter1/capture.py ./chapter1/
COPY chapter2/indexer.py chapter2/check_indexer.py ./chapter2/
COPY chapter2/security_lab.py chapter2/security_fixture.html ./chapter2/
COPY chapter2/stress_lab.py chapter2/stress_fixture.html ./chapter2/
COPY chapter3/raw_loop.py ./chapter3/
COPY chapter3/evidence_lab.py chapter3/evidence_fixture.html ./chapter3/
COPY chapter3/mini_eval.py chapter3/aci.py ./chapter3/
COPY chapter4/stall.py chapter4/stall_lab.py ./chapter4/
COPY chapter4/vision.py chapter4/vision_lab.py chapter4/vision_fixture.html ./chapter4/
COPY chapter4/memory.py chapter4/memory_lab.py ./chapter4/
COPY chapter4/modal_lab.py chapter4/modal_fixture.html ./chapter4/

ENV PYTHONUNBUFFERED=1
USER pwuser
CMD ["python", "-m", "chapter1.runner"]
