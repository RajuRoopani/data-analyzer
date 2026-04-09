# backend/tests/test_readonly_check.py
import pytest
import asyncpg
from unittest.mock import MagicMock, AsyncMock
from schema_service import verify_readonly

@pytest.mark.asyncio
async def test_verify_readonly_passes_when_user_cannot_write():
    mock_conn = MagicMock()
    mock_conn.transaction.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
    mock_conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    mock_conn.execute = AsyncMock(
        side_effect=asyncpg.InsufficientPrivilegeError("permission denied")
    )

    mock_pool = MagicMock()
    mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
    mock_pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

    await verify_readonly(mock_pool)  # Should not raise

@pytest.mark.asyncio
async def test_verify_readonly_raises_when_user_can_write():
    mock_conn = MagicMock()
    mock_conn.transaction.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
    mock_conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    mock_conn.execute = AsyncMock(return_value=None)  # No exception = can write

    mock_pool = MagicMock()
    mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
    mock_pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

    with pytest.raises(RuntimeError, match="read-only"):
        await verify_readonly(mock_pool)
