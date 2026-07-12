import os
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("reddit-mcp", host=os.getenv("MCP_HOST", "127.0.0.1"), port=int(os.getenv("MCP_PORT", "8200")))


@mcp.tool()
async def pw_submit_comment(post_url: str, comment_text: str) -> str:
    """Post a top-level comment on a Reddit post using the saved browser session. post_url is the full URL."""
    import json
    import asyncio
    from .playwright_client import submit_comment as _submit
    return json.dumps(await asyncio.to_thread(_submit, post_url, comment_text))


@mcp.tool()
async def pw_check_session() -> str:
    """Check whether the saved Reddit browser session is still valid."""
    import json
    import asyncio
    from .playwright_client import check_session_valid
    return json.dumps({"valid": await asyncio.to_thread(check_session_valid)})


def main() -> None:
    mcp.run(transport=os.getenv("MCP_TRANSPORT", "stdio"))
