"""Human-review decision request."""
from typing import Any
from pydantic import BaseModel, Field
class ReviewDecision(BaseModel):
    decision_id: str = Field(min_length=1,max_length=160)
    decision: str
    reviewer: str = Field(default="operator",min_length=1,max_length=100)
    note: str | None = Field(default=None,max_length=2000)

class CloudReviewSubmission(BaseModel):
    """The browser editor's approved cloud geometry payload."""
    clouds: list[dict[str, Any]] = Field(default_factory=list)
    deleted_ids: list[str | int] = Field(default_factory=list)
    edit_summary: dict[str, int] = Field(default_factory=dict)
