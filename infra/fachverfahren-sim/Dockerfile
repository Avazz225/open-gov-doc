# Simulated Fachverfahren (P105-S38, ADR 0287 Decision 8): receives webhooks
# and hand-overs, carries the connector templates for sending FVDaten.
# Test setup only - never part of a real installation.
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "httpx>=0.27"
COPY connectors/templates /app/templates
COPY infra/fachverfahren-sim/sim.py /app/sim.py
EXPOSE 8080
CMD ["python", "/app/sim.py"]
