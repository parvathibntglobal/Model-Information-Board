"""
Shared HTTP clients for AI PIS modules.
Reuse these instead of creating per-call httpx.Client() instances.
"""
import httpx

# Sync client — for all synchronous LLM / API calls
sync_client = httpx.Client(
    timeout=httpx.Timeout(120.0, connect=10.0),
    limits=httpx.Limits(max_keepalive_connections=25, max_connections=50),
)

# Async client — for async LLM / API calls
async_client = httpx.AsyncClient(
    timeout=httpx.Timeout(120.0, connect=10.0),
    limits=httpx.Limits(max_keepalive_connections=25, max_connections=50),
)
