"""Compact 3-act discovery tours on a 14x8 grid for the Impuls Friendly Viewer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sim.grid import DEFAULT_STEPS, Circuit, Coord, PhysicsConfig

TOUR_PROVENANCE = "PRZYKLAD_POGLADOWY_R0"
TOUR_PROVENANCE_NOTE = (
    "Scena poglądowa na prawdziwej fizyce symulatora "
    "(agent Inventor nie został jeszcze uruchomiony)"
)

DEFAULT_DEMO_PATTERN_12: tuple[int, ...] = (1, 1, 0, 1, 0, 0, 1, 0, 1, 0, 0, 0)


@dataclass(frozen=True, slots=True)
class TourSpec:
    """Educational discovery scene built strictly on the real sim/grid.py physics."""

    id: str
    act_number: int
    short_label: str
    title: str
    provenance: str
    provenance_note: str
    story: str
    circuit: Circuit
    control_cell: Coord | None
    zones: list[dict[str, Any]]
    discovered_bricks: list[dict[str, str]]
    readout_windows: list[dict[str, Any]]
    scenarios: list[dict[str, Any]]
    expected_outputs: dict[str, list[int]] | None = None
    expected_rule: str | None = None
    judge_demo: dict[str, Any] | None = None
    cell_notes: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "act_number": self.act_number,
            "short_label": self.short_label,
            "title": self.title,
            "provenance": self.provenance,
            "provenance_note": self.provenance_note,
            "story": self.story,
            "circuit": self.circuit.to_dict(),
            "control_cell": list(self.control_cell) if self.control_cell is not None else None,
            "zones": self.zones,
            "discovered_bricks": self.discovered_bricks,
            "readout_windows": self.readout_windows,
            "scenarios": self.scenarios,
            "expected_outputs": self.expected_outputs,
            "expected_rule": self.expected_rule,
            "judge_demo": self.judge_demo,
            "cell_notes": self.cell_notes,
        }


def _pulse(steps: int, indices: list[int]) -> list[int]:
    seq = [0] * steps
    for idx in indices:
        if 0 <= idx < steps:
            seq[idx] = 1
    return seq


def _pattern_seq(steps: int, pattern: tuple[int, ...], start: int = 0) -> list[int]:
    seq = [0] * steps
    for offset, bit in enumerate(pattern):
        t = start + offset
        if 0 <= t < steps:
            seq[t] = int(bit)
    return seq


def _build_base_14x8_loop() -> Circuit:
    """Shared 14x8 circuit used identically in Act 1 and Act 2 (delay A->B = 17, period = 12)."""
    circuit = Circuit(
        width=14,
        height=8,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs={"A": (1, 4)},
        outputs={"B": (12, 4)},
    )
    # Input path: (1,4) -> (2,4) -> (3,4) (2 steps E)
    circuit.add_path([(1, 4), (3, 4)])
    # 12-step loop: (3,4)->(3,1)->(6,1)->(6,4)->(3,4) (3 N, 3 E, 3 S, 3 W)
    circuit.add_path([(3, 4), (3, 1), (6, 1), (6, 4), (3, 4)])
    # Output path: (6,4) -> ... -> (12,4) (6 steps E; total A->B = 2 + 9 + 6 = 17)
    circuit.add_path([(6, 4), (12, 4)])
    return circuit


def _common_base_cell_notes() -> dict[str, str]:
    return {
        "1,4": "Port wejściowy A — tutaj podajemy pojedyncze impulsy lub 12-bitowe wzory.",
        "3,4": "Wejście do pętli (węzeł złączenia): tu nowy sygnał z A spotyka się z powracającym echem pętli.",
        "6,4": "Rozwidlenie wyjściowe: każdy impuls wysyła kopię prosto do czujnika B oraz drugą kopię z powrotem w pętlę.",
        "4,4": "Powrotna gałąź pętli (pole kontrolne): zablokowanie tego pola przerywa krążenie pamięci po 1. odczycie.",
        "12,4": "Czujnik wyjściowy B — rejestruje każdy impuls, który dotarł tu dokładnie po 17 krokach od wejścia A.",
    }


def _brick_mem12() -> dict[str, str]:
    return {
        "id": "brick_mem12",
        "title": "Pamięć pętlowa 12-bit",
        "origin": "Odkryta jako 2. funkcja zegara",
        "rule_human": (
            "Wpisz 12 bitów na wejście — pętla będzie je bez końca odtwarzać co 12 kroków."
        ),
    }


def _brick_reset_inhibit() -> dict[str, str]:
    return {
        "id": "brick_reset_inhibit",
        "title": "Hamulec RESET (bramka INHIBIT)",
        "origin": "Drugi klocek dołożony do pętli pamięci",
        "rule_human": (
            "Dwie ścieżki z portu RESET zbiegają się w rogu (6,1). Gdy RESET=1 przez 12 kroków, "
            "kolizja 2 lub 3 strzałek gasi dowolny krążący bit (reguła: dane AND NOT reset)."
        ),
    }


def build_akt1_zegar(steps: int = DEFAULT_STEPS) -> TourSpec:
    """Act 1: Simple 12-step clock on a 14x8 board."""
    circuit = _build_base_14x8_loop()
    zones = [
        {
            "id": "zone_clock_loop",
            "label": "Pętla 12 pól = ZEGAR (wybija rytm co 12 kroków)",
            "x1": 3,
            "y1": 1,
            "x2": 6,
            "y2": 4,
            "color": "cyan",
            "explanation": (
                "Sygnał robi pełne okrążenie tej pętli dokładnie w 12 kroków. Za każdym razem, "
                "gdy mija rozwidlenie (6,4), wysyła kopię do czujnika B, działając jak metronom."
            ),
        }
    ]
    readout_windows = [
        {"label": "Okrążenie 1", "start": 17, "end": 28},
        {"label": "Okrążenie 2", "start": 29, "end": 40},
        {"label": "Okrążenie 3", "start": 41, "end": 52},
    ]
    scenarios = [
        {
            "id": "single_pulse",
            "label": "Pojedynczy impuls (rytm co 12 kroków)",
            "description": "Jeden krótki impuls na wejściu A w kroku t=0 uruchamia zegar na stałe.",
            "inputs": {"A": _pulse(steps, [0])},
            "badge": "normal",
        },
        {
            "id": "double_pulse_0_3",
            "label": "Dwa impulsy (0 i 3) — podwójny rytm",
            "description": "Pętla mieści więcej niż jeden impuls naraz — oba krążą jeden za drugim.",
            "inputs": {"A": _pulse(steps, [0, 3])},
            "badge": "normal",
        },
    ]
    return TourSpec(
        id="akt1_zegar",
        act_number=1,
        short_label="1. Zwykły zegar",
        title="Akt 1: Zwykły zegar (punkt wyjścia)",
        provenance=TOUR_PROVENANCE,
        provenance_note=TOUR_PROVENANCE_NOTE,
        story=(
            "Jeden krótki impuls wysłany z portu A wpada do 12-polowej pętli i zaczyna krążyć w kółko. "
            "Na rozwidleniu (6,4) co 12 kroków wysyła kopię do czujnika B — pierwszy raz w kroku 17, potem 29, 41, 53… "
            "To wygląda jak zwykły zegar, ale to dopiero punkt wyjścia do niespodziewanego odkrycia."
        ),
        circuit=circuit,
        control_cell=(4, 4),
        zones=zones,
        discovered_bricks=[],
        readout_windows=readout_windows,
        scenarios=scenarios,
        cell_notes=_common_base_cell_notes(),
    )


def build_akt2_odkrycie_pamieci(steps: int = DEFAULT_STEPS) -> TourSpec:
    """Act 2: Exact same 14x8 circuit rediscovered as a 12-bit loop memory."""
    circuit = _build_base_14x8_loop()
    zones = [
        {
            "id": "zone_memory_loop",
            "label": "TEN SAM UKŁAD = PAMIĘĆ 12-bit (mieści 4096 wzorów!)",
            "x1": 3,
            "y1": 1,
            "x2": 6,
            "y2": 4,
            "color": "cyan",
            "explanation": (
                "Nie przestawiliśmy ani jednej strzałki! Ponieważ w pętli mieści się 12 niezależnych "
                "miejsc w czasie, zwykły zegar działa jednocześnie jak 12-bitowa pamięć (2^12 = 4096 wzorów)."
            ),
        }
    ]
    readout_windows = [
        {"label": "Okrążenie 1", "start": 17, "end": 28},
        {"label": "Okrążenie 2", "start": 29, "end": 40},
        {"label": "Okrążenie 3", "start": 41, "end": 52},
        {"label": "Okrążenie 4", "start": 53, "end": 64},
    ]
    scenarios = [
        {
            "id": "pattern_12bit",
            "label": "Wzór 12-bitowy (110100101000)",
            "description": "Wpisujemy 12 bitów na wejście A (kroki 0–11). Zobacz, jak identyczny wzór powtarza się w kolejnych okrążeniach.",
            "inputs": {"A": _pattern_seq(steps, DEFAULT_DEMO_PATTERN_12, start=0)},
            "badge": "normal",
        },
        {
            "id": "pattern_alt",
            "label": "Inny wzór 12-bitowy (101011001101)",
            "description": "Każdy z 4096 możliwych wzorów 12-bitowych krąży bez zniekształceń — kliknij kafelki poniżej, by ułożyć własny!",
            "inputs": {
                "A": _pattern_seq(steps, (1, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1), start=0)
            },
            "badge": "normal",
        },
    ]
    return TourSpec(
        id="akt2_odkrycie_pamieci",
        act_number=2,
        short_label="2. Odkrycie pamięci w zegarze",
        title="Akt 2: Odkrycie! W zegarze kryje się pamięć",
        provenance=TOUR_PROVENANCE,
        provenance_note=TOUR_PROVENANCE_NOTE,
        story=(
            "To jest DOKŁADNIE TEN SAM obwód co w Akcie 1 — nie zmieniliśmy ani jednej strzałki! "
            "Zamiast jednego impulsu podajemy na wejście A cały 12-bitowy wzór (kroki 0–11). "
            "Pętla zapamiętuje wszystkie 12 bitów i bez końca odtwarza identyczny rząd kafelków w kolejnych okrążeniach — tak odkrywamy 2. funkcję istniejącej części i zapisujemy ją jako klocek."
        ),
        circuit=circuit,
        control_cell=(4, 4),
        zones=zones,
        discovered_bricks=[_brick_mem12()],
        readout_windows=readout_windows,
        scenarios=scenarios,
        cell_notes=_common_base_cell_notes(),
    )


def build_akt3_hamulec_i_egzamin(steps: int = DEFAULT_STEPS) -> TourSpec:
    """Act 3: Memory brick + RESET brake diamond + Judge pass/fail exam on 14x8."""
    base = _build_base_14x8_loop()
    circuit = Circuit(
        width=base.width,
        height=base.height,
        physics=base.physics,
        edges=set(base.edges),
        inputs={"A": base.inputs["A"], "RESET": (7, 0)},
        outputs=dict(base.outputs),
        disabled=set(base.disabled),
    )
    # Two equal-length (2-step) paths from RESET=(7,0) into loop corner (6,1)
    circuit.add_path([(7, 0), (6, 0), (6, 1)])
    circuit.add_path([(7, 0), (7, 1), (6, 1)])

    zones = [
        {
            "id": "zone_brick_mem",
            "label": "Klocek 1: Pamięć 12-bit",
            "x1": 3,
            "y1": 1,
            "x2": 6,
            "y2": 4,
            "color": "cyan",
            "explanation": (
                "Odkryta wcześniej pamięć pętlowa 12-bit. Trzyma zapisany wzór i wysyła 1. kopię "
                "na czujnik B w krokach 17–28."
            ),
        },
        {
            "id": "zone_brick_reset",
            "label": "Klocek 2: Hamulec RESET (zderzenie strzałek gasi sygnał)",
            "x1": 6,
            "y1": 0,
            "x2": 7,
            "y2": 1,
            "color": "violet",
            "explanation": (
                "Romb dwóch równoległych ścieżek z portu RESET=(7,0) do rogu pętli (6,1). "
                "Gdy RESET=1, w (6,1) zderzają się 2 lub 3 impulsy — zgodnie z regułą 'dokładnie jeden' "
                "kolizja całkowicie gasi sygnał i czyści pamięć niezależnie od zapisanego wzoru."
            ),
        },
    ]

    readout_windows = [
        {"label": "Okrążenie 1", "start": 17, "end": 28},
        {"label": "Okrążenie 2", "start": 29, "end": 40},
        {"label": "Okrążenie 3", "start": 41, "end": 52},
    ]

    # Pattern enters A at 0..11 -> reaches (6,1) at 8..19 (pass 1) and 20..31 (pass 2).
    # RESET=(7,0) has delay 2 to (6,1), so RESET=1 on t=18..29 kills pass 2 completely
    # while leaving 1st readout on B (17..28) intact and silencing B on 29..127.
    pattern_a = _pattern_seq(steps, DEFAULT_DEMO_PATTERN_12, start=0)
    reset_active = _pulse(steps, list(range(18, 30)))
    reset_silent = [0] * steps

    expected_b = _pattern_seq(steps, DEFAULT_DEMO_PATTERN_12, start=17)

    scenarios = [
        {
            "id": "with_reset_pass",
            "label": "Z Hamulcem RESET (Egzamin ZALICZONY)",
            "description": (
                "Zapisujemy wzór w t=0–11, pozwalamy mu wyjść 1 raz (Okrążenie 1: 17–28), "
                "a w t=18–29 włączamy RESET=1. Czerwone kolizje w (6,1) czyszczą pętlę do zera."
            ),
            "inputs": {"A": list(pattern_a), "RESET": list(reset_active)},
            "badge": "pass",
        },
        {
            "id": "without_reset_fail",
            "label": "Co gdyby zabrakło Hamulca? (Egzamin NIEZALICZONY)",
            "description": (
                "Ten sam wzór i ten sam Sędzia, ale RESET milczy. Pamięć nie gaśnie — w Okrążeniach 2 i 3 "
                "pojawiają się nadmiarowe kopie wzoru i Sędzia natychmiast zaznacza porażkę na czerwono."
            ),
            "inputs": {"A": list(pattern_a), "RESET": list(reset_silent)},
            "badge": "fail",
        },
    ]

    cell_notes = _common_base_cell_notes()
    cell_notes.update(
        {
            "7,0": "Port wejściowy RESET — wysyła sygnał hamujący dwiema równoległymi gałęziami do rogu (6,1).",
            "6,0": "Górna gałąź Hamulca RESET — prowadzi 1. kopię sygnału hamującego do narożnika (6,1).",
            "7,1": "Boczna gałąź Hamulca RESET — prowadzi 2. kopię sygnału hamującego równo z górną gałęzią.",
            "6,1": (
                "Narożnik bramki INHIBIT (3 wejścia): tu spotyka się bit pamięci oraz 2 strzałki z RESET. "
                "Gdy RESET=1, wchodzi tu 2 lub 3 impulsy naraz — czerwona kolizja gasi dane do zera!"
            ),
        }
    )

    judge_demo = {
        "title": "Zadanie egzaminacyjne Sędziego",
        "requirement": (
            "Odtwórz wpisany wzór dokładnie 1 raz w Okrążeniu 1 (kroki 17–28), "
            "a następnie całkowicie wyczyść pamięć, aby w Okrążeniach 2 i 3 (kroki 29–52) na czujniku B była cisza."
        ),
        "checked_windows": [0, 1, 2],
    }

    return TourSpec(
        id="akt3_hamulec_i_egzamin",
        act_number=3,
        short_label="3. Hamulec RESET i Egzamin Sędziego",
        title="Akt 3: Drugi klocek (Hamulec RESET) + Egzamin Sędziego",
        provenance=TOUR_PROVENANCE,
        provenance_note=TOUR_PROVENANCE_NOTE,
        story=(
            "Łączymy dwa klocki: Pamięć 12-bit oraz Hamulec RESET, który wykorzystuje kolizję 2 lub 3 sygnałów w rogu (6,1), "
            "by bezpiecznie zgasić dowolne nieznane dane. Poniżej Sędzia sprawdza wynik kafelka po kafelku — przełącz wariant bez Hamulca, "
            "aby zobaczyć, jak automatycznie odróżnia sukces od porażki."
        ),
        circuit=circuit,
        control_cell=(4, 4),
        zones=zones,
        discovered_bricks=[_brick_mem12(), _brick_reset_inhibit()],
        readout_windows=readout_windows,
        scenarios=scenarios,
        expected_outputs={"B": expected_b},
        expected_rule="copy1_then_clear",
        judge_demo=judge_demo,
        cell_notes=cell_notes,
    )


def list_tours(steps: int = DEFAULT_STEPS) -> list[TourSpec]:
    return [
        build_akt1_zegar(steps=steps),
        build_akt2_odkrycie_pamieci(steps=steps),
        build_akt3_hamulec_i_egzamin(steps=steps),
    ]


def get_tour(tour_id: str, steps: int = DEFAULT_STEPS) -> TourSpec:
    builders = {
        "akt1_zegar": build_akt1_zegar,
        "akt2_odkrycie_pamieci": build_akt2_odkrycie_pamieci,
        "akt3_hamulec_i_egzamin": build_akt3_hamulec_i_egzamin,
    }
    builder = builders.get(tour_id)
    if builder is None:
        raise KeyError(f"Unknown tour_id={tour_id!r}; available: {sorted(builders)}.")
    return builder(steps=steps)
