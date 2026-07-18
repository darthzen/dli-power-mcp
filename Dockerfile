FROM registry.suse.com/bci/python:3.11

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir .

RUN useradd --create-home --uid 1000 mcp
USER mcp

# Default to HTTP transport for containerized/k8s use. The admin password must be
# injected at runtime (env/secret) -- it is never baked into the image.
ENV MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8765 \
    DLI_HOST=192.168.7.146

EXPOSE 8765

ENTRYPOINT ["dli-power-mcp"]
