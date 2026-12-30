"""The `plasma` command: `plasma sql` runs a .sql file, `plasma mcp` runs the MCP server."""

import sys

USAGE = """usage: plasma <command> [arguments]

commands:
  sql    run a .sql file statement by statement: plasma sql script.sql [--dir .plasma]
         [--table name=path ...] [--memory-limit BYTES]; prints the last statement's outcome
  mcp    run the MCP server: over stdio, or over Streamable HTTP with --http
         (needs the mcp extra: pip install 'blood-plasma[mcp]')
"""


def _sql_command(args) -> int:
    """Run `plasma sql script.sql`: the file's statements on one session, printing the last outcome."""
    if args and args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0
    if not args:
        print(USAGE, end="", file=sys.stderr)
        return 2
    script = None
    dir_ = ".plasma"
    files = []
    memory_limit = 0
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--dir" and i + 1 < len(args):
            dir_ = args[i + 1]
            i += 2
        elif arg == "--table" and i + 1 < len(args):
            name, sep, path = args[i + 1].partition("=")
            if not sep or not name or not path:
                print("plasma sql: --table takes name=path", file=sys.stderr)
                return 2
            files.append({"name": name, "path": path})
            i += 2
        elif arg == "--memory-limit" and i + 1 < len(args):
            memory_limit = int(args[i + 1])
            i += 2
        elif script is None and not arg.startswith("-"):
            script = arg
            i += 1
        else:
            print(f"plasma sql: unknown argument `{arg}`\n\n{USAGE}", file=sys.stderr, end="")
            return 2
    if script is None:
        print(f"plasma sql: name a .sql file\n\n{USAGE}", file=sys.stderr, end="")
        return 2
    from plasma._sql import run_script
    from plasma._sql import SqlError

    try:
        table = run_script(script, dir=dir_, files=files, memory_limit=memory_limit)
    except SqlError as e:
        print(f"plasma sql: {e}", file=sys.stderr)
        return 1
    print(table)
    return 0


def main(argv=None) -> int:
    """Run one `plasma` command: `sql` runs a .sql file, `mcp` runs the MCP server.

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
    if command == "sql":
        return _sql_command(rest)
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
