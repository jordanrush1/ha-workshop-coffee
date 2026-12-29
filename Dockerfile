FROM python:3.12-slim

WORKDIR /app

COPY mcp_server/pyproject.toml ./mcp_server/pyproject.toml
COPY mcp_server/src ./mcp_server/src

RUN pip install --no-cache-dir ./mcp_server && \
    mkdir -p /data && \
    chmod 700 /data

ENV WORKSHOP_COFFEE_DATA_DIR=/data \
    WORKSHOP_COFFEE_MCP_HOST=0.0.0.0 \
    WORKSHOP_COFFEE_MCP_PORT=8105

EXPOSE 8105

CMD ["workshop-coffee-mcp"]
