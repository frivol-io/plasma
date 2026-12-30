"""The `plasma` command: `plasma mcp` runs the MCP server over stdio or Streamable HTTP."""

import sys

USAGE = """usage: plasma <command> [arguments]

commands:
  mcp    run the MCP server: over stdio, or over Streamable HTTP with --http
         (needs the mcp extra: pip install 'blood-plasma[mcp]')
"""


def main(argv=None) -> int:
    """Run one `plasma` command; today the only command is `mcp`, the MCP server.

    Unknown or missing commands print the usage to stderr and exit with status 2:

    >>> main(["bogus"])
    2
    >>> main([])
    2
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0
    if not args:
        print(USAGE, end="", file=sys.stderr)
        return 2
    command, rest = args[0], args[1:]
    if command == "mcp":
        try:
            from plasma.mcp.server import main as mcp_main
        except ImportError as e:
            print(
                f"plasma mcp needs the MCP extra (`pip install 'blood-plasma[mcp]'`): {e}",
                file=sys.stderr,
            )
            return 2
        return mcp_main(rest)
    print(f"plasma: unknown command `{command}`\n\n{USAGE}", file=sys.stderr, end="")
    return 2
