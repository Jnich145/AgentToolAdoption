"""Local session analytics and task-level agent evaluation."""

from .pairs import compare, record
from .sessions import scan

__all__ = ["compare", "record", "scan"]
