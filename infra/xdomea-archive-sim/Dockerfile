# Test archive for the xdomea Aussonderung (P105-S15, ADR 0285 Decision 8).
# Test setup only - never part of a real installation.
FROM python:3.12-slim
WORKDIR /app
COPY libs/dms-xdomea /opt/dms-xdomea
RUN pip install --no-cache-dir /opt/dms-xdomea
COPY infra/xdomea-archive-sim/sim.py /app/sim.py
COPY infra/xdomea-archive-sim/rules.json /app/rules.json
CMD ["python", "-I", "/app/sim.py"]
