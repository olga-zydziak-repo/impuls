"""Abstract GoalContract protocol, deterministic primitive_batch_ops counter, and BitGrid batch states."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence, runtime_checkable

MAX_GRID_DIM = 30
NUM_COLORS = 10


class BudgetExceeded(Exception):
    """Raised when a search or execution exhausts its primitive_batch_ops budget."""


class BudgetCounter:
    """Deterministic counter of primitive_batch_ops with hard budget enforcement."""

    __slots__ = ("limit", "ops")

    def __init__(self, limit: int) -> None:
        if limit < 0:
            raise ValueError("Budget limit must be non-negative.")
        self.limit = int(limit)
        self.ops = 0

    def charge(self, amount: int = 1) -> None:
        nxt = self.ops + amount
        if nxt > self.limit:
            raise BudgetExceeded(f"Budget exceeded: {nxt} > {self.limit}")
        self.ops = nxt

    def tick(self, amount: int = 1) -> None:
        self.charge(amount)

    @property
    def remaining(self) -> int:
        return self.limit - self.ops

    @property
    def utilization_pct(self) -> float:
        if self.limit <= 0:
            return 0.0
        return 100.0 * (self.ops / self.limit)


class BitGrid:
    """Immutable 2D grid encoded as 10 integer bitplanes (one per symbol 0..9).

    Cell (r, c) maps to bit position `r * width + c`.
    """

    __slots__ = ("height", "width", "planes", "active_colors", "full_mask", "_sig")

    def __init__(
        self,
        height: int,
        width: int,
        planes: tuple[int, ...],
        *,
        active_colors: int | None = None,
        full_mask: int | None = None,
    ) -> None:
        self.height = height
        self.width = width
        self.planes = planes
        self.full_mask = ((1 << (height * width)) - 1) if full_mask is None else full_mask
        if active_colors is None:
            active = 0
            if planes[0]:
                active |= 1
            if planes[1]:
                active |= 2
            if planes[2]:
                active |= 4
            if planes[3]:
                active |= 8
            if planes[4]:
                active |= 16
            if planes[5]:
                active |= 32
            if planes[6]:
                active |= 64
            if planes[7]:
                active |= 128
            if planes[8]:
                active |= 256
            if planes[9]:
                active |= 512
            self.active_colors = active
        else:
            self.active_colors = active_colors
        self._sig = (height, width, planes)

    @classmethod
    def from_rows(cls, rows: Sequence[Sequence[int]]) -> "BitGrid":
        height = len(rows)
        if not (1 <= height <= MAX_GRID_DIM):
            raise ValueError(f"Invalid grid height: {height}")
        width = len(rows[0])
        if not (1 <= width <= MAX_GRID_DIM):
            raise ValueError(f"Invalid grid width: {width}")
        planes = [0] * NUM_COLORS
        bit = 1
        for row in rows:
            if len(row) != width:
                raise ValueError("Ragged grid row.")
            for val in row:
                if not (0 <= val < NUM_COLORS):
                    raise ValueError(f"Invalid grid symbol: {val}")
                planes[val] |= bit
                bit <<= 1
        return cls(height, width, tuple(planes))

    def to_rows(self) -> list[list[int]]:
        h = self.height
        w = self.width
        planes = self.planes
        active_list = [c for c in range(NUM_COLORS) if (self.active_colors >> c) & 1]
        out: list[list[int]] = []
        bit = 1
        for _ in range(h):
            row = [0] * w
            for c_idx in range(w):
                for color in active_list:
                    if planes[color] & bit:
                        row[c_idx] = color
                        break
                bit <<= 1
            out.append(row)
        return out

    @property
    def nonzero_mask(self) -> int:
        return self.full_mask & ~self.planes[0]

    @property
    def cell_count(self) -> int:
        return self.height * self.width

    @property
    def signature(self) -> tuple[int, int, tuple[int, ...]]:
        return self._sig

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, BitGrid):
            return False
        return self._sig == other._sig

    def __hash__(self) -> int:
        return hash(self._sig)


class BatchState:
    """Vector of BitGrid states across all examples of a GoalContract."""

    __slots__ = ("grids", "signature", "_hash")

    def __init__(self, grids: tuple[BitGrid, ...]) -> None:
        self.grids = grids
        sig = tuple(g.signature for g in grids)
        self.signature = sig
        self._hash = hash(sig)

    def __len__(self) -> int:
        return len(self.grids)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, BatchState):
            return False
        return self.signature == other.signature

    def __hash__(self) -> int:
        return self._hash


@dataclass(frozen=True)
class GoalEvaluation:
    """Result of one paid GoalContract evaluation on a BatchState."""

    exact_all: bool
    per_example_match: tuple[bool, ...]
    shape_match_all: bool
    cell_accuracy: float
    changed_precision: float
    changed_tp: int
    delta_phi: tuple[int, ...]


@runtime_checkable
class GoalContract(Protocol):
    """Domain-agnostic contract protocol decoupling OIE-Core from benchmark internals."""

    def initial_batch(self) -> BatchState:
        """Return initial input BatchState across contract examples."""

    def example_count(self) -> int:
        """Return number of examples in the contract."""

    def palette_summary(self) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """Return (observed_input_symbols, observed_target_symbols)."""

    def shape_summary(self) -> tuple[tuple[tuple[int, int], tuple[int, int]], ...]:
        """Return observed ((in_h, in_w), (out_h, out_w)) dimension pairs."""

    def target_entropy_bits(self) -> float:
        """Return reference description length estimate of targets in bits."""

    def evaluate_goal(self, state: BatchState, budget: BudgetCounter) -> GoalEvaluation:
        """Charge +1 primitive_batch_ops and evaluate state against the goal contract."""


class SupervisedBatchContract:
    """Standard GoalContract implementation for supervised batch input->target pairs."""

    __slots__ = (
        "_initial",
        "_target",
        "_in_palette",
        "_out_palette",
        "_shapes",
        "_entropy_bits",
        "_target_diff_masks",
    )

    def __init__(
        self,
        input_grids: Sequence[BitGrid],
        target_grids: Sequence[BitGrid],
    ) -> None:
        if not input_grids or len(input_grids) != len(target_grids):
            raise ValueError("Mismatched or empty input/target grid sequences.")
        self._initial = BatchState(tuple(input_grids))
        self._target = BatchState(tuple(target_grids))
        in_colors = 0
        out_colors = 0
        shapes: list[tuple[tuple[int, int], tuple[int, int]]] = []
        total_cells = 0
        diff_masks: list[int] = []
        for g_in, g_out in zip(self._initial.grids, self._target.grids):
            in_colors |= g_in.active_colors
            out_colors |= g_out.active_colors
            shapes.append(((g_in.height, g_in.width), (g_out.height, g_out.width)))
            total_cells += g_out.cell_count
            if g_in.height == g_out.height and g_in.width == g_out.width:
                same_mask = 0
                for c in range(NUM_COLORS):
                    same_mask |= g_in.planes[c] & g_out.planes[c]
                diff_masks.append(g_out.full_mask & ~same_mask)
            else:
                diff_masks.append(g_out.full_mask)
        self._in_palette = tuple(c for c in range(NUM_COLORS) if (in_colors >> c) & 1)
        self._out_palette = tuple(c for c in range(NUM_COLORS) if (out_colors >> c) & 1)
        self._shapes = tuple(shapes)
        # Compact information bound: log2(max(2, active_out_colors)) per target cell
        n_sym = max(2, len(self._out_palette))
        bits_per_cell = 1.0 if n_sym <= 2 else (2.0 if n_sym <= 4 else 3.321928)
        self._entropy_bits = float(total_cells) * bits_per_cell
        self._target_diff_masks = tuple(diff_masks)

    def initial_batch(self) -> BatchState:
        return self._initial

    def example_count(self) -> int:
        return len(self._initial.grids)

    def palette_summary(self) -> tuple[tuple[int, ...], tuple[int, ...]]:
        return self._in_palette, self._out_palette

    def shape_summary(self) -> tuple[tuple[tuple[int, int], tuple[int, int]], ...]:
        return self._shapes

    def target_entropy_bits(self) -> float:
        return self._entropy_bits

    def evaluate_goal(self, state: BatchState, budget: BudgetCounter) -> GoalEvaluation:
        budget.charge(1)
        matches: list[bool] = []
        shape_ok_all = True
        acc_sum = 0.0
        tp_total = 0
        fp_total = 0
        delta_bits: list[int] = []

        for g_in, g_pred, g_tgt, tgt_diff in zip(
            self._initial.grids,
            state.grids,
            self._target.grids,
            self._target_diff_masks,
        ):
            same_shape = g_pred.height == g_tgt.height and g_pred.width == g_tgt.width
            if not same_shape:
                shape_ok_all = False
                matches.append(False)
                # Penalized shape distance
                denom = max(g_pred.cell_count, g_tgt.cell_count, 1)
                h_min = min(g_pred.height, g_tgt.height)
                w_min = min(g_pred.width, g_tgt.width)
                acc_sum += 0.25 * (h_min * w_min) / denom
                delta_bits.append(1 if g_pred.height != g_in.height else 0)
                delta_bits.append(1 if g_pred.width != g_in.width else 0)
                continue

            exact_ex = g_pred.planes == g_tgt.planes
            matches.append(exact_ex)
            if exact_ex:
                acc_sum += 1.0
                tp_total += tgt_diff.bit_count()
            else:
                same_mask = 0
                common = g_pred.active_colors & g_tgt.active_colors
                gp = g_pred.planes
                gt = g_tgt.planes
                while common:
                    lsb = common & -common
                    c = lsb.bit_length() - 1
                    same_mask |= gp[c] & gt[c]
                    common ^= lsb
                acc_sum += same_mask.bit_count() / g_tgt.cell_count
                if g_pred.height == g_in.height and g_pred.width == g_in.width:
                    unchanged_from_in = 0
                    common_in = g_pred.active_colors & g_in.active_colors
                    gi = g_in.planes
                    while common_in:
                        lsb = common_in & -common_in
                        c = lsb.bit_length() - 1
                        unchanged_from_in |= gp[c] & gi[c]
                        common_in ^= lsb
                    changed_pred = g_pred.full_mask & ~unchanged_from_in
                    tp_total += (changed_pred & same_mask & tgt_diff).bit_count()
                    fp_total += (changed_pred & ~same_mask).bit_count()
                else:
                    tp_total += same_mask.bit_count()

            # Behavioral delta signature bucket per example
            color_delta = g_pred.active_colors ^ g_in.active_colors
            nz_diff = g_pred.nonzero_mask.bit_count() - g_in.nonzero_mask.bit_count()
            nz_sign = 0 if nz_diff == 0 else (1 if nz_diff > 0 else 2)
            delta_bits.append(color_delta)
            delta_bits.append(nz_sign)

        n = len(matches)
        exact_all = all(matches)
        prec = (tp_total / (tp_total + fp_total)) if (tp_total + fp_total) > 0 else 0.0
        return GoalEvaluation(
            exact_all=exact_all,
            per_example_match=tuple(matches),
            shape_match_all=shape_ok_all,
            cell_accuracy=acc_sum / n,
            changed_precision=prec,
            changed_tp=tp_total,
            delta_phi=tuple(delta_bits),
        )
