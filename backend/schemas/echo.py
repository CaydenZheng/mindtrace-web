"""
schemas/echo.py — 回响 Pydantic schema
"""
from typing import Optional, List, Dict, Any
from pydantic import BaseModel


class EchoOut(BaseModel):
    id: str
    record_id: str
    user_id: str
    related_record_ids: List[str] = []
    echo_content: str = ""
    history_snippets: Optional[List[Dict[str, Any]]] = None
    thinker_quote: Optional[Dict[str, Any]] = None
    harness_score: float = 0.0
    created_at: str

    class Config:
        from_attributes = True
