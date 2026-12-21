"""Two-level Recursive Self-Improvement (RSI) package for NOGA_02_RSI.

Strictly isolated from frozen judges/ and legacy NOGA_01_HRA scaffolds
(composer, router, hra_discovery). All physical simulations route through
inventor/rsi/adapter.py -> RsiBudgetedSimulator.
"""

from __future__ import annotations

from inventor.rsi.adapter import RsiBoardAdapter, RsiOperatorRegistry, RsiOperatorStats

__all__ = [
    "RsiBoardAdapter",
    "RsiOperatorRegistry",
    "RsiOperatorStats",
]
