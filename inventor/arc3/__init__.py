"""Pure symbolic Object Moore Machine with Within-Game RSI (NOGA_07_ARC3_OMM).

Conforms strictly to PRE_07_ARC3_OMM v1.0 AST guards (safe stdlib + numpy only;
zero I/O, zero introspection, zero game IDs, empty initial knowledge |M_0|=|Phi_0|=|H_0|=0).
"""

from __future__ import annotations

__all__ = [
    "perception",
    "baseline_b1",
    "mdl_gates",
    "world_model",
    "planner",
    "agent",
]
