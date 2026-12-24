"""Coalition Subgoal Discovery (CSD) package for NOGA_03_CSD.

Pure Python standard library implementation with paid local 2-pin motif
superoptimization, case-coalition archive, and synchronous branch fusion.
"""

from __future__ import annotations

from inventor.csd.adapter import CsdBoardAdapter, CsdOperatorRegistry, CsdOperatorStats
from inventor.csd.coalition import CaseCoalitionArchive, EliteEntry, TaskBaseline
from inventor.csd.engine import CsdMethodConfig, CsdWorkshop, solve_task_with_csd_workshop

__all__ = [
    "CaseCoalitionArchive",
    "CsdBoardAdapter",
    "CsdMethodConfig",
    "CsdOperatorRegistry",
    "CsdOperatorStats",
    "CsdWorkshop",
    "EliteEntry",
    "TaskBaseline",
    "solve_task_with_csd_workshop",
]
