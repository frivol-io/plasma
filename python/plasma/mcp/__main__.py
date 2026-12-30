"""Run the MCP server with `python -m plasma.mcp`; needs the `mcp` extra."""

import sys

from plasma.mcp.server import main

if __name__ == "__main__":
    sys.exit(main())
