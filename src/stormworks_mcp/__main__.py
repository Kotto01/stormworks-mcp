"""Entry point: ``python -m stormworks_mcp`` / console script ``stormworks-mcp``."""

from __future__ import annotations

import logging
import os
import sys


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("SW_MCP_LOG_LEVEL", "WARNING"),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    from .server import build_server

    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()