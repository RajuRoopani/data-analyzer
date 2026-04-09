"""NL-to-SQL service: converts natural language queries to safe PostgreSQL."""

from __future__ import annotations

import json
import logging
import re

from anthropic import AsyncAnthropic

from config import get_settings
from sql_validator import validate_sql, ValidationError

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a read-only PostgreSQL query generator for a business analytics dashboard.

Rules (CRITICAL — never violate):
1. ONLY generate SELECT statements. Never INSERT, UPDATE, DELETE, DROP, TRUNCATE, CREATE, ALTER, COPY.
2. Never reference system tables like pg_*, information_schema (except schema inspection).
3. Always return valid PostgreSQL SQL.
4. Return ONLY the raw SQL — no markdown, no code fences, no explanation.
5. Use table and column names exactly as provided in the schema context.
6. Prefer simple queries. Use aggregation (COUNT, SUM, AVG) when appropriate.
7. For time series, ORDER BY the date/time column ascending.
8. If a request is ambiguous, make a reasonable assumption.

If you absolutely cannot generate a valid query, return exactly: CANNOT_GENERATE"""


def _extract_sql(text: str) -> str:
    """Strip markdown fences if LLM wrapped the SQL."""
    text = text.strip()
    # Remove ```sql ... ``` or ``` ... ```
    fenced = re.match(r"```(?:sql)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    return text


async def nl_to_sql(
    user_query: str,
    schema_context: str,
    conversation_history: list[dict] | None = None,
) -> str:
    """
    Convert a natural language query to a validated SQL SELECT statement.

    Args:
        user_query: The user's natural language question.
        schema_context: Schema description built by schema_service.build_prompt_context().
        conversation_history: Optional list of prior {role, content} messages for context.

    Returns:
        A validated SQL SELECT string.

    Raises:
        ValueError: If the LLM cannot generate a valid query after retries.
        ValidationError: If the generated SQL fails safety validation.
    """
    settings = get_settings()
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)

    # Build messages
    messages: list[dict] = []

    # Inject schema context as a system-level user message before conversation
    schema_message = {
        "role": "user",
        "content": f"[SCHEMA CONTEXT]\n{schema_context}\n[END SCHEMA CONTEXT]",
    }
    schema_reply = {
        "role": "assistant",
        "content": "Schema context received. I will use only these tables and columns.",
    }
    messages.extend([schema_message, schema_reply])

    # Add prior conversation turns if provided
    if conversation_history:
        messages.extend(conversation_history)

    # Add current user query
    messages.append({"role": "user", "content": user_query})

    max_retries = 2
    last_error: str | None = None

    for attempt in range(max_retries + 1):
        if attempt > 0 and last_error:
            # Inject error feedback for retry
            messages.append({
                "role": "assistant",
                "content": messages[-1].get("content", ""),  # previous SQL attempt
            })
            messages.append({
                "role": "user",
                "content": (
                    f"That SQL had an issue: {last_error}. "
                    "Please generate a corrected SELECT statement. "
                    "Return only the raw SQL, no markdown."
                ),
            })

        response = await client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            messages=messages,
        )

        raw = response.content[0].text if response.content else ""
        sql = _extract_sql(raw)

        if sql == "CANNOT_GENERATE":
            raise ValueError(
                "The system could not generate a query for your request. "
                "Please try rephrasing your question."
            )

        try:
            validated_sql = validate_sql(sql)
            logger.info("Generated SQL (attempt %d): %s", attempt + 1, validated_sql)
            return validated_sql
        except ValidationError as exc:
            last_error = str(exc)
            logger.warning("SQL validation failed (attempt %d): %s", attempt + 1, last_error)

            if attempt == max_retries:
                raise ValueError(
                    f"Generated SQL failed safety validation after {max_retries + 1} attempts: {last_error}"
                ) from exc

    # Should never reach here
    raise ValueError("SQL generation failed unexpectedly.")
