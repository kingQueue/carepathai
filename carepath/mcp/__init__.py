"""Stage 9 MCP server and reconnecting client boundary.

The package intentionally avoids eager imports so ``python -m carepath.mcp.server`` can configure
Django before loading ORM-backed tools.
"""
