"""Launch the standalone MCP server from any working directory."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))

from app.mcp.server import main  # noqa: E402

if __name__ == "__main__":
    main()
