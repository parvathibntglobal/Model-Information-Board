"""
Agent I/O Logger: Utility to log input and output of agent calls to agent_io_logs table.
"""

import os
from typing import Any, Optional

try:
    import psycopg
except Exception:
    psycopg = None


def log_agent_io(
    section: str,
    input_data: Any,
    output_data: Any,
    collection_id: Optional[str] = None,
) -> bool:
    """
    Log input and output of an agent call to the agent_io_logs table.

    Args:
        section: One of ('video_selection', 'topic_selection', 'topic_discussion', 'combine', 'script_review', 'collection_selection')
        input_data: JSON-serializable input payload
        output_data: JSON-serializable output payload
        collection_id: UUID string for collection (NULL for video_selection)

    Returns:
        True if logged successfully, False otherwise.
    """
    if psycopg is None:
        print(f"DEBUG: psycopg not available for logging {section}")
        return False

    try:
        from src.db_pool import get_bg_connection
    except Exception:
        print(f"DEBUG: db_pool not available for logging {section}")
        return False

    try:
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                # Deduplicate script_review logs by collection_id
                if section == "script_review" and collection_id:
                    try:
                        cur.execute(
                            "SELECT 1 FROM agent_io_logs WHERE section = %s AND collection_id::text = %s LIMIT 1",
                            (section, str(collection_id)),
                        )
                        if cur.fetchone():
                            print(f"DEBUG: Skipping duplicate agent_io log for {section} collection_id={collection_id}")
                            return True
                    except Exception:
                        # Best-effort dedup; if check fails, proceed with insert
                        pass
                cur.execute(
                    """
                    INSERT INTO agent_io_logs (collection_id, section, input, output)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (collection_id, section, psycopg.types.json.Jsonb(input_data), psycopg.types.json.Jsonb(output_data)),
                )
            conn.commit()
        return True
    except Exception as e:
        # Silent failure to avoid disrupting agent flow
        print(f"DEBUG: Agent I/O log failed for {section}: {e}")
        # Try without collection_id if FK fails
        if collection_id and "foreign key constraint" in str(e).lower():
            try:
                with get_bg_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO agent_io_logs (section, input, output)
                            VALUES (%s, %s, %s)
                            """,
                            (section, psycopg.types.json.Jsonb(input_data), psycopg.types.json.Jsonb(output_data)),
                        )
                    conn.commit()
                return True
            except Exception as e2:
                print(f"DEBUG: Agent I/O log failed even without collection_id for {section}: {e2}")
        return False