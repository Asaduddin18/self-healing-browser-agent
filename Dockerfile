ARG PLAYWRIGHT_VERSION=1.65.3
FROM mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble

ARG PLAYWRIGHT_VERSION
WORKDIR /app
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache
RUN python -m pip install --no-cache-dir --break-system-packages "playwright==${PLAYWRIGHT_VERSION}" "tiktoken==0.14.0" \
    && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
COPY runtime/runner.py runtime/metrics.py runtime/testbed.html runtime/testbed.py runtime/browser_events.py runtime/capture.py ./runtime/
COPY perception/indexer.py perception/check_indexer.py ./perception/
COPY perception/security_lab.py perception/security_fixture.html ./perception/
COPY perception/stress_lab.py perception/stress_fixture.html ./perception/
COPY agent_loop/raw_loop.py ./agent_loop/
COPY agent_loop/evidence_lab.py agent_loop/evidence_fixture.html ./agent_loop/
COPY agent_loop/mini_eval.py agent_loop/aci.py ./agent_loop/
COPY recovery/stall.py recovery/stall_lab.py ./recovery/
COPY recovery/vision.py recovery/vision_lab.py recovery/vision_fixture.html ./recovery/
COPY recovery/memory.py recovery/memory_lab.py ./recovery/
COPY recovery/modal_lab.py recovery/modal_fixture.html ./recovery/

ENV PYTHONUNBUFFERED=1
USER pwuser
CMD ["python", "-m", "runtime.runner"]
