from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Body, HTTPException, status
from pydantic import BaseModel, Field

from src.api.utils import API_PREFIX, require_auth
from src.auth_service import AuthenticatedUser

router = APIRouter(prefix=f"{API_PREFIX}/prompts", tags=["prompts"])

# Resolve project root relative to this file (same pattern as relevance_test.py)
ROOT_DIR = Path(__file__).resolve().parents[3]
PROMPTS_DIR = ROOT_DIR / "prompts"
TEST_PROMPT_FILE = PROMPTS_DIR / "home_selection_test.txt"
BACKUP_DIR = PROMPTS_DIR / "backups"


def _file_meta(p: Path) -> Dict[str, Any]:
    try:
        st = p.stat()
        return {
            "path": str(p),
            "size": int(st.st_size),
            "modifiedAt": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            "exists": p.exists(),
        }
    except FileNotFoundError:
        return {"path": str(p), "size": 0, "modifiedAt": None, "exists": False}


class PromptContent(BaseModel):
    content: str = Field(..., description="Full file content for the prompt")
    backup: bool = Field(True, description="Create a timestamped backup of the previous file content before saving")


@router.get("/home-selection-test")
def get_home_selection_test_prompt(auth: AuthenticatedUser = Depends(require_auth)) -> Dict[str, Any]:
    """
    Return the content of prompts/home_selection_test.txt for display in the Admin UI.
    """
    try:
        if not TEST_PROMPT_FILE.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Prompt file not found", "file": str(TEST_PROMPT_FILE)},
            )
        content = TEST_PROMPT_FILE.read_text(encoding="utf-8")
        return {
            "file": _file_meta(TEST_PROMPT_FILE),
            "content": content,
            "editable": auth.role == "super_admin",
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": f"Failed to read prompt file: {str(e)}"},
        )


@router.put("/home-selection-test")
def update_home_selection_test_prompt(
    payload: PromptContent = Body(...),
    auth: AuthenticatedUser = Depends(require_auth),
) -> Dict[str, Any]:
    """
    Update prompts/home_selection_test.txt with new content from the Admin UI.
    Write access restricted to super_admin.
    """
    if auth.role != "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Super admin privileges required"},
        )

    # Basic size guard (2 MB)
    if payload.content is None:
        raise HTTPException(status_code=400, detail={"error": "Content must not be null"})
    if len(payload.content.encode("utf-8")) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail={"error": "Content too large (max 2 MB)"})

    try:
        PROMPTS_DIR.mkdir(parents=True, exist_ok=True)

        # Backup existing content if requested and file exists
        if payload.backup and TEST_PROMPT_FILE.exists():
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_path = BACKUP_DIR / f"home_selection_test.{ts}.txt"
            try:
                prev = TEST_PROMPT_FILE.read_text(encoding="utf-8")
            except Exception:
                prev = ""
            backup_path.write_text(prev, encoding="utf-8")

        # Write new content atomically (best-effort)
        tmp_path = TEST_PROMPT_FILE.with_suffix(".txt.tmp")
        tmp_path.write_text(payload.content, encoding="utf-8")
        tmp_path.replace(TEST_PROMPT_FILE)

        return {
            "ok": True,
            "file": _file_meta(TEST_PROMPT_FILE),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": f"Failed to write prompt file: {str(e)}"},
        )