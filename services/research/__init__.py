"""Bounded read-only research with captured, digest-verified evidence."""
from .engine import ResearchBudget, ResearchError, run_research
__all__ = ["ResearchBudget", "ResearchError", "run_research"]
