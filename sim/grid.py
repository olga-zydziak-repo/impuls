"""Core grid physics and dual execution engines (reference + bitboard) for Impuls R0."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

Coord = tuple[int, int]
Edge = tuple[Coord, Coord]

DEFAULT_WIDTH = 25
DEFAULT_HEIGHT = 15
DEFAULT_STEPS = 128

ORTHOGONAL_DELTAS: frozenset[Coord] = frozenset({(0, -1), (1, 0), (0, 1), (-1, 0)})


@dataclass(frozen=True, slots=True)
class PhysicsConfig:
    """Frozen physics specification for the Impuls discrete cellular circuit."""

    activation_rule: str = "exactly_one"
    neighborhood: str = "orthogonal"

    def __post_init__(self) -> None:
        if self.activation_rule != "exactly_one":
            raise ValueError(
                f"Unsupported activation_rule={self.activation_rule!r}; expected 'exactly_one'."
            )
        if self.neighborhood != "orthogonal":
            raise ValueError(
                f"Unsupported neighborhood={self.neighborhood!r}; expected 'orthogonal'."
            )

    def to_dict(self) -> dict[str, str]:
        return {
            "activation_rule": self.activation_rule,
            "neighborhood": self.neighborhood,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PhysicsConfig:
        return cls(
            activation_rule=str(data.get("activation_rule", "exactly_one")),
            neighborhood=str(data.get("neighborhood", "orthogonal")),
        )


@dataclass(slots=True)
class SimulationResult:
    """Deterministic simulation trace containing sensor readouts and optional frames."""

    steps: int
    outputs: dict[str, list[int]]
    active_frames: list[tuple[Coord, ...]] | None = None
    collision_frames: list[tuple[Coord, ...]] | None = None
    active_bitboards: list[int] | None = None
    collision_bitboards: list[int] | None = None

    def to_json_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "steps": self.steps,
            "outputs": self.outputs,
        }
        if self.active_frames is not None:
            payload["active_frames"] = [
                [[x, y] for x, y in frame] for frame in self.active_frames
            ]
        if self.collision_frames is not None:
            payload["collision_frames"] = [
                [[x, y] for x, y in frame] for frame in self.collision_frames
            ]
        return payload


def _validate_coord(coord: Coord, width: int, height: int, label: str) -> Coord:
    if not (isinstance(coord, tuple) and len(coord) == 2):
        raise ValueError(f"{label} must be a (x, y) 2-tuple, got {coord!r}.")
    x, y = coord
    if not (isinstance(x, int) and not isinstance(x, bool) and isinstance(y, int) and not isinstance(y, bool)):
        raise ValueError(f"{label} coordinates must be ints, got {coord!r}.")
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(
            f"{label} coordinate {coord} is outside grid bounds {width}x{height}."
        )
    return (x, y)


def _as_coord(raw: Any, width: int, height: int, label: str) -> Coord:
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        return _validate_coord((raw[0], raw[1]), width, height, label)
    raise ValueError(f"{label} must be a 2-element sequence, got {raw!r}.")


def _bitboard_to_coords(mask: int, width: int) -> tuple[Coord, ...]:
    coords: list[Coord] = []
    m = mask
    while m:
        lsb = m & -m
        idx = lsb.bit_length() - 1
        y, x = divmod(idx, width)
        coords.append((x, y))
        m ^= lsb
    coords.sort()
    return tuple(coords)


def _coords_to_bitboard(coords: Iterable[Coord], width: int) -> int:
    mask = 0
    for x, y in coords:
        mask |= 1 << (y * width + x)
    return mask


@dataclass
class Circuit:
    """Directed cellular circuit on a 2D orthogonal grid."""

    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    physics: PhysicsConfig = field(default_factory=PhysicsConfig)
    edges: set[Edge] = field(default_factory=set)
    inputs: dict[str, Coord] = field(default_factory=dict)
    outputs: dict[str, Coord] = field(default_factory=dict)
    disabled: set[Coord] = field(default_factory=set)

    def __post_init__(self) -> None:
        if not (isinstance(self.width, int) and not isinstance(self.width, bool) and self.width > 0):
            raise ValueError(f"width must be a positive int, got {self.width!r}.")
        if not (isinstance(self.height, int) and not isinstance(self.height, bool) and self.height > 0):
            raise ValueError(f"height must be a positive int, got {self.height!r}.")
        if not isinstance(self.physics, PhysicsConfig):
            raise TypeError(f"physics must be a PhysicsConfig, got {type(self.physics).__name__}.")

        validated_edges: set[Edge] = set()
        for edge in self.edges:
            u, v = edge
            u_c = _validate_coord(u, self.width, self.height, "edge source")
            v_c = _validate_coord(v, self.width, self.height, "edge target")
            self._validate_edge_geometry(u_c, v_c)
            validated_edges.add((u_c, v_c))
        self.edges = validated_edges

        self.inputs = {
            str(name): _validate_coord(pos, self.width, self.height, f"input[{name!r}]")
            for name, pos in self.inputs.items()
        }
        self.outputs = {
            str(name): _validate_coord(pos, self.width, self.height, f"output[{name!r}]")
            for name, pos in self.outputs.items()
        }
        self.disabled = {
            _validate_coord(pos, self.width, self.height, "disabled cell")
            for pos in self.disabled
        }

    def _validate_edge_geometry(self, u: Coord, v: Coord) -> None:
        if u == v:
            raise ValueError(f"Self-loop is not allowed: {u} -> {v}.")
        dx = v[0] - u[0]
        dy = v[1] - u[1]
        if self.physics.neighborhood == "orthogonal" and (dx, dy) not in ORTHOGONAL_DELTAS:
            raise ValueError(
                f"Edge {u} -> {v} is not an orthogonal step (dx={dx}, dy={dy})."
            )

    def validate(self) -> None:
        """Re-validate all coordinates and edges (useful after in-place mutation)."""
        for u, v in self.edges:
            _validate_coord(u, self.width, self.height, "edge source")
            _validate_coord(v, self.width, self.height, "edge target")
            self._validate_edge_geometry(u, v)
        for name, pos in self.inputs.items():
            _validate_coord(pos, self.width, self.height, f"input[{name!r}]")
        for name, pos in self.outputs.items():
            _validate_coord(pos, self.width, self.height, f"output[{name!r}]")
        for pos in self.disabled:
            _validate_coord(pos, self.width, self.height, "disabled cell")

    def add_edge(self, u: Coord, v: Coord) -> None:
        u_c = _validate_coord(u, self.width, self.height, "edge source")
        v_c = _validate_coord(v, self.width, self.height, "edge target")
        self._validate_edge_geometry(u_c, v_c)
        self.edges.add((u_c, v_c))

    def remove_edge(self, u: Coord, v: Coord) -> None:
        self.edges.discard((u, v))

    def add_path(self, points: Sequence[Coord]) -> None:
        """Add unit-step orthogonal edges along a sequence of straight-segment waypoints."""
        if len(points) < 2:
            raise ValueError("add_path requires at least 2 waypoints.")
        for start, end in zip(points, points[1:]):
            sx, sy = _validate_coord(start, self.width, self.height, "path waypoint")
            ex, ey = _validate_coord(end, self.width, self.height, "path waypoint")
            if sx != ex and sy != ey:
                raise ValueError(f"Diagonal path segment not allowed: {start} -> {end}.")
            if sx == ex and sy == ey:
                raise ValueError(f"Zero-length path segment not allowed: {start} -> {end}.")
            dx = 0 if sx == ex else (1 if ex > sx else -1)
            dy = 0 if sy == ey else (1 if ey > sy else -1)
            cx, cy = sx, sy
            while (cx, cy) != (ex, ey):
                nx, ny = cx + dx, cy + dy
                self.add_edge((cx, cy), (nx, ny))
                cx, cy = nx, ny

    def with_disabled(self, disabled: Iterable[Coord]) -> Circuit:
        """Return a shallow copy of the circuit with a replaced set of disabled cells."""
        return Circuit(
            width=self.width,
            height=self.height,
            physics=self.physics,
            edges=set(self.edges),
            inputs=dict(self.inputs),
            outputs=dict(self.outputs),
            disabled=set(disabled),
        )

    def simulate(
        self,
        input_signals: Mapping[str, Sequence[int]] | None = None,
        steps: int = DEFAULT_STEPS,
        *,
        record_frames: bool = False,
        engine: str = "bitboard",
    ) -> SimulationResult:
        """Simulate the circuit using the selected engine (default: 'bitboard')."""
        if engine == "bitboard":
            return simulate_bitboard(
                self, input_signals=input_signals, steps=steps, record_frames=record_frames
            )
        if engine == "reference":
            return simulate_reference(
                self, input_signals=input_signals, steps=steps, record_frames=record_frames
            )
        raise ValueError(f"Unknown engine={engine!r}; expected 'bitboard' or 'reference'.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "physics": self.physics.to_dict(),
            "edges": [[[u[0], u[1]], [v[0], v[1]]] for u, v in sorted(self.edges)],
            "inputs": {name: [pos[0], pos[1]] for name, pos in sorted(self.inputs.items())},
            "outputs": {name: [pos[0], pos[1]] for name, pos in sorted(self.outputs.items())},
            "disabled": [[x, y] for x, y in sorted(self.disabled)],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Circuit:
        width = int(data.get("width", DEFAULT_WIDTH))
        height = int(data.get("height", DEFAULT_HEIGHT))
        physics_raw = data.get("physics", {})
        physics = (
            physics_raw
            if isinstance(physics_raw, PhysicsConfig)
            else PhysicsConfig.from_dict(physics_raw)
        )
        edges: set[Edge] = set()
        for raw_edge in data.get("edges", []):
            if not (isinstance(raw_edge, (list, tuple)) and len(raw_edge) == 2):
                raise ValueError(f"Invalid edge entry: {raw_edge!r}.")
            u = _as_coord(raw_edge[0], width, height, "edge source")
            v = _as_coord(raw_edge[1], width, height, "edge target")
            edges.add((u, v))
        inputs = {
            str(name): _as_coord(pos, width, height, f"input[{name!r}]")
            for name, pos in dict(data.get("inputs", {})).items()
        }
        outputs = {
            str(name): _as_coord(pos, width, height, f"output[{name!r}]")
            for name, pos in dict(data.get("outputs", {})).items()
        }
        disabled = {
            _as_coord(pos, width, height, "disabled cell")
            for pos in data.get("disabled", [])
        }
        return cls(
            width=width,
            height=height,
            physics=physics,
            edges=edges,
            inputs=inputs,
            outputs=outputs,
            disabled=disabled,
        )


def _normalize_inputs(
    circuit: Circuit,
    input_signals: Mapping[str, Sequence[int]] | None,
    steps: int,
) -> dict[str, list[int]]:
    if not (isinstance(steps, int) and not isinstance(steps, bool) and steps >= 0):
        raise ValueError(f"steps must be a non-negative int, got {steps!r}.")

    provided = input_signals or {}
    unknown = set(provided.keys()) - set(circuit.inputs.keys())
    if unknown:
        raise ValueError(f"Unknown input port(s): {sorted(unknown)}.")

    normalized: dict[str, list[int]] = {}
    for name in circuit.inputs:
        seq = provided.get(name)
        if seq is None:
            normalized[name] = [0] * steps
            continue
        if len(seq) < steps:
            padded = list(seq) + [0] * (steps - len(seq))
        else:
            padded = list(seq[:steps])
        clean: list[int] = []
        for idx, raw_val in enumerate(padded):
            val = int(raw_val)
            if val not in (0, 1):
                raise ValueError(
                    f"Input signal {name!r} at t={idx} must be 0 or 1, got {raw_val!r}."
                )
            clean.append(val)
        normalized[name] = clean
    return normalized


def simulate_reference(
    circuit: Circuit,
    input_signals: Mapping[str, Sequence[int]] | None = None,
    steps: int = DEFAULT_STEPS,
    *,
    record_frames: bool = False,
) -> SimulationResult:
    """Clear dictionary-based reference oracle implementing exact Impuls R0 physics."""
    circuit.validate()
    norm_inputs = _normalize_inputs(circuit, input_signals, steps)

    outgoing: dict[Coord, list[Coord]] = {}
    for u, v in circuit.edges:
        outgoing.setdefault(u, []).append(v)

    disabled = circuit.disabled
    input_ports = list(circuit.inputs.items())
    output_ports = list(circuit.outputs.items())
    outputs: dict[str, list[int]] = {name: [0] * steps for name in circuit.outputs}

    active_frames: list[tuple[Coord, ...]] | None = [] if record_frames else None
    collision_frames: list[tuple[Coord, ...]] | None = [] if record_frames else None
    active_bitboards: list[int] | None = [] if record_frames else None
    collision_bitboards: list[int] | None = [] if record_frames else None

    prev_active: set[Coord] = set()
    width = circuit.width

    for t in range(steps):
        incoming: dict[Coord, int] = {}

        for u in prev_active:
            if u in disabled:
                continue
            targets = outgoing.get(u)
            if targets:
                for v in targets:
                    incoming[v] = incoming.get(v, 0) + 1

        for name, pos in input_ports:
            if norm_inputs[name][t]:
                incoming[pos] = incoming.get(pos, 0) + 1

        curr_active: set[Coord] = set()
        curr_collisions: set[Coord] = set()
        for v, count in incoming.items():
            if v in disabled:
                continue
            if count == 1:
                curr_active.add(v)
            elif count >= 2:
                curr_collisions.add(v)

        for name, pos in output_ports:
            if pos in curr_active:
                outputs[name][t] = 1

        if record_frames:
            assert active_frames is not None
            assert collision_frames is not None
            assert active_bitboards is not None
            assert collision_bitboards is not None
            active_sorted = tuple(sorted(curr_active))
            collision_sorted = tuple(sorted(curr_collisions))
            active_frames.append(active_sorted)
            collision_frames.append(collision_sorted)
            active_bitboards.append(_coords_to_bitboard(active_sorted, width))
            collision_bitboards.append(_coords_to_bitboard(collision_sorted, width))

        prev_active = curr_active

    return SimulationResult(
        steps=steps,
        outputs=outputs,
        active_frames=active_frames,
        collision_frames=collision_frames,
        active_bitboards=active_bitboards,
        collision_bitboards=collision_bitboards,
    )


def simulate_bitboard(
    circuit: Circuit,
    input_signals: Mapping[str, Sequence[int]] | None = None,
    steps: int = DEFAULT_STEPS,
    *,
    record_frames: bool = False,
) -> SimulationResult:
    """Fast Python integer bitboard engine implementing exact Impuls R0 physics."""
    width = circuit.width
    height = circuit.height
    total_cells = width * height
    norm_inputs = _normalize_inputs(circuit, input_signals, steps)

    disabled_mask = 0
    for dx_c, dy_c in circuit.disabled:
        if not (0 <= dx_c < width and 0 <= dy_c < height):
            raise ValueError(f"disabled cell {(dx_c, dy_c)} out of bounds {width}x{height}.")
        disabled_mask |= 1 << (dy_c * width + dx_c)
    enabled_mask = ((1 << total_cells) - 1) ^ disabled_mask

    mask_e = 0
    mask_w = 0
    mask_s = 0
    mask_n = 0

    for (ux, uy), (vx, vy) in circuit.edges:
        if not (0 <= ux < width and 0 <= uy < height and 0 <= vx < width and 0 <= vy < height):
            raise ValueError(f"Edge {(ux, uy)} -> {(vx, vy)} out of bounds {width}x{height}.")
        dx = vx - ux
        dy = vy - uy
        bit = 1 << (uy * width + ux)
        if dx == 1 and dy == 0:
            mask_e |= bit
        elif dx == -1 and dy == 0:
            mask_w |= bit
        elif dx == 0 and dy == 1:
            mask_s |= bit
        elif dx == 0 and dy == -1:
            mask_n |= bit
        else:
            raise ValueError(
                f"Edge {(ux, uy)} -> {(vx, vy)} is not a valid orthogonal neighbor step."
            )

    mask_e &= enabled_mask
    mask_w &= enabled_mask
    mask_s &= enabled_mask
    mask_n &= enabled_mask

    input_streams: list[tuple[int, list[int]]] = []
    for name, (ix, iy) in circuit.inputs.items():
        if not (0 <= ix < width and 0 <= iy < height):
            raise ValueError(f"input[{name!r}] {(ix, iy)} out of bounds {width}x{height}.")
        input_streams.append((1 << (iy * width + ix), norm_inputs[name]))

    output_specs: list[tuple[list[int], int]] = []
    outputs: dict[str, list[int]] = {}
    for name, (ox, oy) in circuit.outputs.items():
        if not (0 <= ox < width and 0 <= oy < height):
            raise ValueError(f"output[{name!r}] {(ox, oy)} out of bounds {width}x{height}.")
        buf = [0] * steps
        outputs[name] = buf
        output_specs.append((buf, 1 << (oy * width + ox)))

    active_bitboards: list[int] | None = [] if record_frames else None
    collision_bitboards: list[int] | None = [] if record_frames else None

    state = 0
    n_inputs = len(input_streams)
    n_outputs = len(output_specs)

    if n_inputs == 1 and n_outputs == 1 and not record_frames:
        in_bit, in_seq = input_streams[0]
        out_buf, out_bit = output_specs[0]
        for t in range(steps):
            ones = (state & mask_e) << 1
            s = (state & mask_w) >> 1
            multi = ones & s
            ones |= s
            s = (state & mask_s) << width
            multi |= ones & s
            ones |= s
            s = (state & mask_n) >> width
            multi |= ones & s
            ones |= s
            if in_seq[t]:
                multi |= ones & in_bit
                ones |= in_bit
            state = (ones & ~multi) & enabled_mask
            if state & out_bit:
                out_buf[t] = 1
    else:
        for t in range(steps):
            ones = (state & mask_e) << 1
            s = (state & mask_w) >> 1
            multi = ones & s
            ones |= s
            s = (state & mask_s) << width
            multi |= ones & s
            ones |= s
            s = (state & mask_n) >> width
            multi |= ones & s
            ones |= s
            for in_bit, in_seq in input_streams:
                if in_seq[t]:
                    multi |= ones & in_bit
                    ones |= in_bit
            state = (ones & ~multi) & enabled_mask
            for out_buf, out_bit in output_specs:
                if state & out_bit:
                    out_buf[t] = 1
            if record_frames:
                assert active_bitboards is not None
                assert collision_bitboards is not None
                active_bitboards.append(state)
                collision_bitboards.append(multi & enabled_mask)

    active_frames: list[tuple[Coord, ...]] | None = None
    collision_frames: list[tuple[Coord, ...]] | None = None
    if record_frames:
        assert active_bitboards is not None
        assert collision_bitboards is not None
        active_frames = [_bitboard_to_coords(m, width) for m in active_bitboards]
        collision_frames = [_bitboard_to_coords(m, width) for m in collision_bitboards]

    return SimulationResult(
        steps=steps,
        outputs=outputs,
        active_frames=active_frames,
        collision_frames=collision_frames,
        active_bitboards=active_bitboards,
        collision_bitboards=collision_bitboards,
    )
