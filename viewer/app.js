(() => {
  "use strict";

  const STEPS = 128;

  const ZONE_PALETTES = {
    cyan: {
      fill: "rgba(34, 211, 238, 0.08)",
      stroke: "rgba(34, 211, 238, 0.72)",
      pillBg: "rgba(8, 51, 68, 0.92)",
      pillText: "#a5f3fc",
    },
    violet: {
      fill: "rgba(168, 85, 247, 0.13)",
      stroke: "rgba(192, 132, 252, 0.85)",
      pillBg: "rgba(59, 7, 100, 0.94)",
      pillText: "#f3e8ff",
    },
    amber: {
      fill: "rgba(245, 158, 11, 0.11)",
      stroke: "rgba(251, 191, 36, 0.8)",
      pillBg: "rgba(69, 26, 3, 0.94)",
      pillText: "#fef3c7",
    },
    emerald: {
      fill: "rgba(16, 185, 129, 0.1)",
      stroke: "rgba(52, 211, 153, 0.8)",
      pillBg: "rgba(6, 78, 59, 0.94)",
      pillText: "#d1fae5",
    },
  };

  const state = {
    viewMode: "friendly", // "friendly" | "engineering"
    sourceKind: "tour", // "tour" | "preset" | "artifact"
    tours: [],
    presets: [],
    artifacts: [],
    activeTourId: null,
    activePresetId: null,
    activeScenarioIdx: 0,
    scenarios: [],
    baseCircuit: null,
    circuit: null,
    inputs: {},
    simulation: null,
    provenance: "PRZYKLAD_POGLADOWY_R0",
    provenanceNote: "",
    sourceTitle: "",
    sourceStory: "",
    controlCell: null,
    zones: [],
    discoveredBricks: [],
    readoutWindows: [],
    expectedOutputs: null,
    expectedRule: null,
    judgeDemo: null,
    cellNotes: {},
    attemptInfo: null,
    showZones: true,
    modified: false,
    tool: "inspect", // "inspect" | "disable" | "arrow"
    selectedCell: null,
    arrowStart: null,
    arrowHover: null,
    isDraggingArrow: false,
    hoverCell: null,
    step: 0,
    playing: false,
    fps: 6,
    rafId: null,
    lastFrameTime: 0,
    gridGeom: null,
    scopeGeom: null,
  };

  const els = {
    viewFriendly: document.getElementById("view-friendly"),
    viewEngineering: document.getElementById("view-engineering"),
    presetSelect: document.getElementById("preset-select"),
    artifactSelect: document.getElementById("artifact-select"),
    actsBar: document.getElementById("acts-bar"),
    storyCard: document.getElementById("story-card"),
    provenanceBadge: document.getElementById("provenance-badge"),
    modifiedBadge: document.getElementById("modified-badge"),
    provenanceNote: document.getElementById("provenance-note"),
    storyTitle: document.getElementById("story-title"),
    storyText: document.getElementById("story-text"),
    scenarioButtons: document.getElementById("scenario-buttons"),
    toolInspect: document.getElementById("tool-inspect"),
    toolDisable: document.getElementById("tool-disable"),
    toolArrow: document.getElementById("tool-arrow"),
    chkShowZones: document.getElementById("chk-show-zones"),
    btnToggleControl: document.getElementById("btn-toggle-control"),
    btnResetCircuit: document.getElementById("btn-reset-circuit"),
    gridCanvas: document.getElementById("grid-canvas"),
    liveCommentary: document.getElementById("live-commentary"),
    commentaryStep: document.getElementById("commentary-step"),
    commentaryText: document.getElementById("commentary-text"),
    hoverReadout: document.getElementById("hover-readout"),
    btnRandomWord: document.getElementById("btn-random-word"),
    btnSinglePulse: document.getElementById("btn-single-pulse"),
    judgeVerdictBox: document.getElementById("judge-verdict-box"),
    judgeVerdictPill: document.getElementById("judge-verdict-pill"),
    judgeVerdictSummary: document.getElementById("judge-verdict-summary"),
    judgeRequirementText: document.getElementById("judge-requirement-text"),
    patternsOutputPort: document.getElementById("patterns-output-port"),
    inputPortName: document.getElementById("input-port-name"),
    inputWordInfo: document.getElementById("input-word-info"),
    inputTiles: document.getElementById("input-tiles"),
    resetStripBlock: document.getElementById("reset-strip-block"),
    controlStripTitle: document.getElementById("control-strip-title"),
    resetInfo: document.getElementById("reset-info"),
    resetSummaryBar: document.getElementById("reset-summary-bar"),
    outputPortName: document.getElementById("output-port-name"),
    outputLaps: document.getElementById("output-laps"),
    stepCounter: document.getElementById("step-counter"),
    btnPlay: document.getElementById("btn-play"),
    btnPrev: document.getElementById("btn-prev"),
    btnNext: document.getElementById("btn-next"),
    btnResetTime: document.getElementById("btn-reset-time"),
    speedSlider: document.getElementById("speed-slider"),
    speedLabel: document.getElementById("speed-label"),
    inspectorCard: document.getElementById("inspector-card"),
    bricksList: document.getElementById("bricks-list"),
    statusBanner: document.getElementById("status-banner"),
    engineeringDetails: document.getElementById("engineering-details"),
    scopeSummary: document.getElementById("scope-summary"),
    statActiveNow: document.getElementById("stat-active-now"),
    statCollisionsNow: document.getElementById("stat-collisions-now"),
    statEdges: document.getElementById("stat-edges"),
    statDisabled: document.getElementById("stat-disabled"),
    collisionsList: document.getElementById("collisions-list"),
    engOutputPort: document.getElementById("eng-output-port"),
    outputPulses: document.getElementById("output-pulses"),
    scopeCanvas: document.getElementById("scope-canvas"),
  };

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function coordKey(x, y) {
    return `${x},${y}`;
  }

  function edgeKey(u, v) {
    return `${u[0]},${u[1]}->${v[0]},${v[1]}`;
  }

  function showStatus(msg) {
    if (!msg) {
      els.statusBanner.classList.add("hidden");
      els.statusBanner.textContent = "";
      return;
    }
    els.statusBanner.textContent = msg;
    els.statusBanner.classList.remove("hidden");
  }

  function formatProvenanceLabel(code, attemptInfo) {
    if (attemptInfo && attemptInfo.attempt != null && attemptInfo.total != null) {
      return `ARTEFAKT AGENTA — próba ${attemptInfo.attempt} z ${attemptInfo.total}`;
    }
    if (code === "PRZYKLAD_POGLADOWY_R0") return "PRZYKŁAD POGLĄDOWY R0";
    if (code === "PRESET_WZORCOWY") return "PRESET WZORCOWY";
    if (code === "PRESET_EKSPLORACYJNY") return "PRESET EKSPLORACYJNY";
    if (code === "ARTEFAKT_EKSPERYMENTU") return "ARTEFAKT EKSPERYMENTU";
    return String(code || "NIEZNANE").replace(/_/g, " ");
  }

  function defaultReadoutWindowsForPreset(presetId) {
    if (presetId === "rys1_zegar_pamiec" || presetId === "eksploracja_inhibit_clear") {
      return [
        { label: "Okrążenie 1", start: 28, end: 39 },
        { label: "Okrążenie 2", start: 40, end: 51 },
        { label: "Okrążenie 3", start: 52, end: 63 },
      ];
    }
    if (presetId === "str4_dwie_petle") {
      return [
        { label: "Okno 1 (start 34)", start: 34, end: 45 },
        { label: "Okno 2 (pierwsze impulsy)", start: 46, end: 57 },
        { label: "Okno 3", start: 58, end: 69 },
      ];
    }
    return [
      { label: "Okno 1", start: 0, end: 11 },
      { label: "Okno 2", start: 12, end: 23 },
      { label: "Okno 3", start: 24, end: 35 },
    ];
  }

  function defaultZonesForPreset(presetId) {
    if (presetId === "rys1_zegar_pamiec") {
      return [
        {
          id: "preset_rys1_loop",
          label: "Pętla 12-krokowa (Zegar / Pamięć 12-bit)",
          x1: 11,
          y1: 5,
          x2: 14,
          y2: 8,
          color: "cyan",
          explanation: "Pętla wzorcowa z Rys. 1 o okresie 12 kroków i opóźnieniu A→B równym 28 kroków.",
        },
      ];
    }
    if (presetId === "eksploracja_inhibit_clear") {
      return [
        {
          id: "preset_inh_loop",
          label: "Pamięć 12-bit",
          x1: 11,
          y1: 5,
          x2: 14,
          y2: 8,
          color: "cyan",
          explanation: "Pętla pamięci 12-bitowej z układu Rys. 1.",
        },
        {
          id: "preset_inh_reset",
          label: "Hamulec RESET (INHIBIT)",
          x1: 14,
          y1: 4,
          x2: 15,
          y2: 5,
          color: "violet",
          explanation: "Romb dwóch ścieżek z portu RESET=(15,4) zbiegający się w rogu (14,5).",
        },
      ];
    }
    if (presetId === "str4_dwie_petle") {
      return [
        {
          id: "preset_north",
          label: "Gałąź północna (okres 12)",
          x1: 8,
          y1: 1,
          x2: 11,
          y2: 4,
          color: "cyan",
          explanation: "Pętla północna o okresie 12 kroków i opóźnieniu czoła 34 kroki do B=(22,7).",
        },
        {
          id: "preset_south",
          label: "Gałąź południowa (okres 16)",
          x1: 7,
          y1: 10,
          x2: 12,
          y2: 13,
          color: "amber",
          explanation: "Pętla południowa o okresie 16 kroków i opóźnieniu czoła 34 kroki do B=(22,7).",
        },
      ];
    }
    return [];
  }

  function setViewMode(mode) {
    state.viewMode = mode;
    document.body.classList.toggle("mode-friendly", mode === "friendly");
    document.body.classList.toggle("mode-engineering", mode === "engineering");
    els.viewFriendly.classList.toggle("active", mode === "friendly");
    els.viewEngineering.classList.toggle("active", mode === "engineering");
    els.engineeringDetails.open = mode === "engineering";
    if (mode === "engineering") {
      requestAnimationFrame(() => drawScope());
    }
  }

  function isDisabled(x, y) {
    if (!state.circuit) return false;
    return state.circuit.disabled.some((c) => c[0] === x && c[1] === y);
  }

  function renderActsBar() {
    els.actsBar.innerHTML = "";
    state.tours.forEach((tour) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "act-card";
      if (state.sourceKind === "tour" && state.activeTourId === tour.id) {
        btn.classList.add("active");
      }
      const subMap = {
        akt1_zegar: "Punkt wyjścia: 1 impuls wybija stały rytm co 12 kroków",
        akt2_odkrycie_pamieci: "Ten sam obwód zapamiętuje dowolny wzór 12-bitowy",
        akt3_hamulec_i_egzamin: "Drugi klocek gasi pamięć, a Sędzia ocenia wynik",
      };
      btn.innerHTML = `
        <span class="act-step-tag">Akt ${tour.act_number} z ${state.tours.length}</span>
        <span class="act-card-title">${tour.short_label}</span>
        <span class="act-card-sub">${subMap[tour.id] || ""}</span>
      `;
      btn.addEventListener("click", () => selectTour(tour.id));
      els.actsBar.appendChild(btn);
    });
  }

  function renderScenarioButtons() {
    els.scenarioButtons.innerHTML = "";
    state.scenarios.forEach((sc, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "scenario-btn";
      if (sc.badge === "pass") btn.classList.add("badge-pass");
      if (sc.badge === "fail") btn.classList.add("badge-fail");
      if (idx === state.activeScenarioIdx) btn.classList.add("active");
      btn.textContent = sc.label;
      btn.title = sc.description || "";
      btn.addEventListener("click", () => {
        state.activeScenarioIdx = idx;
        state.inputs = deepClone(sc.inputs);
        state.step = 0;
        renderScenarioButtons();
        runSimulation();
      });
      els.scenarioButtons.appendChild(btn);
    });
  }

  function updateStoryAndProvenance() {
    els.provenanceBadge.textContent = formatProvenanceLabel(state.provenance, state.attemptInfo);
    els.storyCard.classList.remove("prov-pogladowy", "prov-wzorcowy", "prov-eksploracyjny", "prov-artefakt");
    if (state.provenance === "PRESET_WZORCOWY") {
      els.storyCard.classList.add("prov-wzorcowy");
    } else if (state.provenance === "PRESET_EKSPLORACYJNY") {
      els.storyCard.classList.add("prov-eksploracyjny");
    } else if (state.provenance === "ARTEFAKT_EKSPERYMENTU" || state.attemptInfo) {
      els.storyCard.classList.add("prov-artefakt");
    } else {
      els.storyCard.classList.add("prov-pogladowy");
    }

    els.modifiedBadge.classList.toggle("hidden", !state.modified);
    els.provenanceNote.textContent = state.provenanceNote || "";
    els.storyTitle.textContent = `O co tu chodzi? — ${state.sourceTitle}`;
    els.storyText.textContent = state.sourceStory;

    if (state.controlCell) {
      const [cx, cy] = state.controlCell;
      const off = isDisabled(cx, cy);
      els.btnToggleControl.disabled = false;
      els.btnToggleControl.textContent = off
        ? `Odblokuj pole kontrolne (${cx},${cy})`
        : `Zablokuj pole kontrolne (${cx},${cy})`;
    } else {
      els.btnToggleControl.disabled = true;
      els.btnToggleControl.textContent = "Brak pola kontrolnego";
    }
  }

  function renderBricksLibrary() {
    els.bricksList.innerHTML = "";
    if (!state.discoveredBricks || state.discoveredBricks.length === 0) {
      const empty = document.createElement("div");
      empty.className = "brick-empty";
      empty.textContent =
        state.sourceKind === "tour" && state.activeTourId === "akt1_zegar"
          ? "Na razie oglądamy punkt wyjścia (zegar). Kliknij „2. Odkrycie pamięci w zegarze”, aby zapisać pierwszy klocek do biblioteki."
          : "Brak przypisanych kart klocków dla tego widoku.";
      els.bricksList.appendChild(empty);
      return;
    }

    state.discoveredBricks.forEach((brick, idx) => {
      const card = document.createElement("div");
      card.className = idx % 2 === 1 ? "brick-card brick-violet" : "brick-card";
      card.innerHTML = `
        <div class="brick-title">${brick.title || brick.id}</div>
        <div class="brick-origin">${brick.origin || ""}</div>
        <div class="brick-rule">${brick.rule_human || ""}</div>
      `;
      els.bricksList.appendChild(card);
    });
  }

  function describeCellHuman(x, y) {
    if (!state.circuit) return "";
    const key = coordKey(x, y);
    const parts = [];

    if (isDisabled(x, y)) {
      parts.push("To pole jest obecnie ZABLOKOWANE (disabled) — sygnały nie mogą przez nie przechodzić.");
    }

    if (state.cellNotes && state.cellNotes[key]) {
      parts.push(state.cellNotes[key]);
    } else {
      const inPort = Object.entries(state.circuit.inputs || {}).find(
        ([, pos]) => pos[0] === x && pos[1] === y
      );
      const outPort = Object.entries(state.circuit.outputs || {}).find(
        ([, pos]) => pos[0] === x && pos[1] === y
      );
      const incomingEdges = state.circuit.edges.filter(([, v]) => v[0] === x && v[1] === y);
      const outgoingEdges = state.circuit.edges.filter(([u]) => u[0] === x && u[1] === y);

      if (inPort) {
        parts.push(`Port wejściowy ${inPort[0]} — tutaj wchodzą zewnętrzne impulsy do obwodu.`);
      }
      if (outPort) {
        parts.push(`Czujnik wyjściowy ${outPort[0]} — odczytuje, czy w danym kroku dotarł dokładnie jeden impuls.`);
      }
      if (incomingEdges.length >= 3) {
        parts.push(
          `Węzeł zderzeń (${incomingEdges.length} strzałki wejściowe): gdy naraz wpadną co najmniej 2 sygnały, kolizja gasi wyjście do zera.`
        );
      } else if (incomingEdges.length === 2) {
        parts.push(
          "Węzeł złączenia (2 strzałki wejściowe): przechodzi sygnał tylko wtedy, gdy dotrze dokładnie z jednej strony (dwa naraz wygaszają się jak XOR)."
        );
      } else if (outgoingEdges.length >= 2) {
        parts.push(
          `Rozwidlenie (${outgoingEdges.length} wyjścia): każdy impuls kopiowany jest jednocześnie na wszystkie gałęzie wychodzące.`
        );
      } else if (incomingEdges.length === 1 || outgoingEdges.length === 1) {
        parts.push("Odcinek przewodu — przekazuje impuls dokładnie o 1 pole dalej w kolejnym kroku czasu.");
      } else if (!inPort && !outPort) {
        parts.push("Puste pole planszy (nieużywane przez żaden przewód tego układu).");
      }
    }

    const matchingZones = (state.zones || []).filter(
      (z) => x >= z.x1 && x <= z.x2 && y >= z.y1 && y <= z.y2
    );
    matchingZones.forEach((z) => {
      if (z.explanation) {
        parts.push(`Strefa „${z.label}”: ${z.explanation}`);
      }
    });

    if (state.simulation) {
      const act = (state.simulation.active_frames[state.step] || []).some(
        ([ax, ay]) => ax === x && ay === y
      );
      const col = (state.simulation.collision_frames[state.step] || []).some(
        ([cx, cy]) => cx === x && cy === y
      );
      if (col) {
        parts.push(`W bieżącym kroku t=${state.step}: KOLIZJA (co najmniej 2 sygnały zgasiły się w tym polu!).`);
      } else if (act) {
        parts.push(`W bieżącym kroku t=${state.step}: pole ŚWIECI (stan = 1).`);
      }
    }

    return parts.join(" ");
  }

  function updateInspector() {
    if (!state.selectedCell) {
      els.inspectorCard.innerHTML =
        "Kliknij dowolne pole lub kolorowy klocek na planszy — pokażę po polsku, co robi ta część układu.";
      return;
    }
    const [x, y] = state.selectedCell;
    const text = describeCellHuman(x, y);
    els.inspectorCard.innerHTML = `
      <div class="inspector-coord">Pole (${x}, ${y})</div>
      <div>${text}</div>
    `;
  }

  function computeEffectiveExpectedOutput(primaryInputPort, primaryOutputPort) {
    if (!state.expectedOutputs && !state.expectedRule) return null;
    if (
      state.expectedRule === "copy1_then_clear" &&
      state.inputs &&
      Array.isArray(state.inputs[primaryInputPort])
    ) {
      const exp = new Array(STEPS).fill(0);
      const firstWindow = state.readoutWindows[0];
      const start = firstWindow ? firstWindow.start : 17;
      for (let i = 0; i < 12; i++) {
        if (start + i < STEPS) {
          exp[start + i] = state.inputs[primaryInputPort][i] ? 1 : 0;
        }
      }
      return exp;
    }
    if (state.expectedOutputs && Array.isArray(state.expectedOutputs[primaryOutputPort])) {
      return state.expectedOutputs[primaryOutputPort];
    }
    if (state.expectedOutputs && Array.isArray(state.expectedOutputs.B)) {
      return state.expectedOutputs.B;
    }
    return null;
  }

  function formatActiveStepsSummary(activeSteps) {
    if (activeSteps.length === 0) return "0 w całym przebiegu";
    const minT = activeSteps[0];
    const maxT = activeSteps[activeSteps.length - 1];
    const isContiguous = activeSteps.length >= 3 && maxT - minT + 1 === activeSteps.length;
    if (isContiguous) {
      return `1 w krokach ${minT}–${maxT}`;
    }
    if (activeSteps.length <= 8) {
      return `1 w krokach ${activeSteps.join(", ")}`;
    }
    return `1 w krokach ${minT}–${maxT} (${activeSteps.length} imp.)`;
  }

  function renderPatternPanels() {
    if (!state.circuit || !state.simulation) return;

    const portNames = Object.keys(state.circuit.inputs || {});
    const primaryPort = portNames.includes("A") ? "A" : (portNames[0] || "A");
    const primarySeq = (state.inputs && state.inputs[primaryPort]) || new Array(STEPS).fill(0);
    const wordBits = primarySeq.slice(0, 12);
    const wordOnes = wordBits.filter(Boolean).length;
    if (els.inputPortName) els.inputPortName.textContent = primaryPort;
    els.inputWordInfo.textContent = `Wzór: ${wordBits.join("")} (${wordOnes} z 12 zapalonych) — kliknij kafelek, by zmienić`;

    els.inputTiles.innerHTML = "";
    for (let i = 0; i < 12; i++) {
      const bit = primarySeq[i] ? 1 : 0;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `bit-tile input-tile ${bit ? "bit-on" : ""}`;
      if (state.step === i) btn.classList.add("is-current-step");
      btn.innerHTML = `<span class="tile-bit">${bit}</span><span class="tile-idx">t=${i}</span>`;
      btn.title = `Krok t=${i}: kliknij, aby zmienić bit wejścia ${primaryPort} na ${bit ? 0 : 1}`;
      btn.addEventListener("click", () => {
        if (!primaryPort || !Array.isArray(state.inputs[primaryPort])) return;
        state.inputs[primaryPort][i] = bit ? 0 : 1;
        state.activeScenarioIdx = -1;
        renderScenarioButtons();
        runSimulation();
      });
      els.inputTiles.appendChild(btn);
    }

    const hasReset = Boolean(state.inputs && Array.isArray(state.inputs.RESET));
    const secondaryPorts = portNames.filter(
      (name) => name !== primaryPort && name !== "RESET" && state.inputs && Array.isArray(state.inputs[name])
    );
    const secondaryInfo = secondaryPorts.map((name) => {
      const steps = [];
      (state.inputs[name] || []).forEach((v, idx) => {
        if (v) steps.push(idx);
      });
      return { name, steps };
    });
    const hasStatefulWindow = Boolean(
      state.readoutWindows && state.readoutWindows.some((w) => w.end - w.start + 1 === 8)
    );
    const showExtraControl =
      secondaryInfo.some((item) => item.steps.length > 0) ||
      (secondaryPorts.length > 0 && hasStatefulWindow);

    if (hasReset && secondaryPorts.length === 0) {
      els.resetStripBlock.classList.remove("hidden");
      if (els.controlStripTitle) {
        els.controlStripTitle.innerHTML = "Sygnał Hamulca <code>RESET</code>";
      }
      const activeResetSteps = [];
      state.inputs.RESET.forEach((v, idx) => {
        if (v) activeResetSteps.push(idx);
      });
      if (activeResetSteps.length > 0) {
        const minT = activeResetSteps[0];
        const maxT = activeResetSteps[activeResetSteps.length - 1];
        els.resetInfo.textContent = `Aktywny (${activeResetSteps.length} kroków)`;
        els.resetSummaryBar.textContent = `RESET = 1 w krokach ${minT}–${maxT} (wysyła parę impulsów hamujących do rogu pętli)`;
      } else {
        els.resetInfo.textContent = "Wyłączony (cisza)";
        els.resetSummaryBar.textContent = "RESET = 0 w całym przebiegu — Hamulec nie działa";
      }
    } else if (hasReset || showExtraControl) {
      els.resetStripBlock.classList.remove("hidden");
      const ctrlItems = [];
      if (hasReset) {
        const resetSteps = [];
        state.inputs.RESET.forEach((v, idx) => {
          if (v) resetSteps.push(idx);
        });
        ctrlItems.push({ name: "RESET", steps: resetSteps });
      }
      secondaryInfo.forEach((item) => ctrlItems.push(item));

      if (els.controlStripTitle) {
        els.controlStripTitle.textContent =
          ctrlItems.length > 1 ? "Sygnały sterujące " : "Sygnał sterujący ";
        ctrlItems.forEach((item, idx) => {
          if (idx > 0) els.controlStripTitle.appendChild(document.createTextNode(", "));
          const codeEl = document.createElement("code");
          codeEl.textContent = item.name;
          els.controlStripTitle.appendChild(codeEl);
        });
      }
      const totalActive = ctrlItems.reduce((acc, item) => acc + item.steps.length, 0);
      els.resetInfo.textContent =
        totalActive > 0 ? `Aktywny (${totalActive} imp.)` : "Wyłączony (cisza)";
      els.resetSummaryBar.textContent = ctrlItems
        .map((item) => `${item.name} = ${formatActiveStepsSummary(item.steps)}`)
        .join(" • ");
    } else {
      els.resetStripBlock.classList.add("hidden");
    }

    const outNames = Object.keys(
      (state.simulation && state.simulation.outputs) || (state.circuit && state.circuit.outputs) || {}
    );
    const primaryOutPort = outNames.includes("B") ? "B" : (outNames[0] || "B");
    const extraOutPorts = outNames.filter((name) => name !== primaryOutPort);
    const outLabelText = outNames.length > 1 ? outNames.join(" / ") : primaryOutPort;
    if (els.patternsOutputPort) els.patternsOutputPort.textContent = outLabelText;
    if (els.outputPortName) els.outputPortName.textContent = outLabelText;
    if (els.engOutputPort) els.engOutputPort.textContent = outLabelText;

    const outPrimary =
      (state.simulation.outputs && state.simulation.outputs[primaryOutPort]) ||
      new Array(STEPS).fill(0);
    const expectedPrimary = computeEffectiveExpectedOutput(primaryPort, primaryOutPort);
    const windows =
      state.readoutWindows && state.readoutWindows.length > 0
        ? state.readoutWindows
        : [{ label: "Okrążenie 1", start: 17, end: 28 }];

    els.outputLaps.innerHTML = "";
    const allMismatches = [];

    windows.forEach((win) => {
      const start = win.start;
      const end = win.end;
      const len = end - start + 1;
      const lapMismatches = [];

      const lapCard = document.createElement("div");
      lapCard.className = "lap-card";

      const header = document.createElement("div");
      header.className = "lap-header";

      const leftHead = document.createElement("div");
      const nameSpan = document.createElement("span");
      nameSpan.className = "lap-name";
      nameSpan.textContent = win.label;
      leftHead.appendChild(nameSpan);
      leftHead.appendChild(document.createTextNode(" "));
      const rangeSpan = document.createElement("span");
      rangeSpan.className = "lap-range";
      rangeSpan.textContent = `(kroki ${start}–${end})`;
      leftHead.appendChild(rangeSpan);
      if (extraOutPorts.length > 0) {
        leftHead.appendChild(document.createTextNode(" • czujnik "));
        const portCode = document.createElement("code");
        portCode.textContent = primaryOutPort;
        leftHead.appendChild(portCode);
      }
      header.appendChild(leftHead);

      const actualRow = document.createElement("div");
      actualRow.className = "tiles-row";
      if (len !== 12) {
        actualRow.style.gridTemplateColumns = `repeat(${len}, minmax(0, 1fr))`;
      }

      for (let offset = 0; offset < len; offset++) {
        const t = start + offset;
        const actualBit = t < outPrimary.length && outPrimary[t] ? 1 : 0;
        const expBit = expectedPrimary ? (t < expectedPrimary.length && expectedPrimary[t] ? 1 : 0) : null;
        const mismatch = expBit !== null && actualBit !== expBit;
        if (mismatch) {
          lapMismatches.push(offset + 1);
          allMismatches.push(`${win.label} kafelek nr ${offset + 1} (t=${t})`);
        }

        const tile = document.createElement("button");
        tile.type = "button";
        tile.className = `bit-tile ${actualBit ? "bit-on" : ""}`;
        if (state.step === t) tile.classList.add("is-current-step");
        if (mismatch) tile.classList.add("is-mismatch");
        tile.innerHTML = `<span class="tile-bit">${actualBit}</span><span class="tile-idx">#${offset + 1}</span>`;
        tile.title = `Krok t=${t}: czujnik ${primaryOutPort} = ${actualBit}${expBit !== null ? ` (oczekiwano ${expBit})` : ""}. Kliknij, by przejść do t=${t}.`;
        tile.addEventListener("click", () => {
          setPlaying(false);
          setStep(t);
        });
        actualRow.appendChild(tile);
      }

      if (expectedPrimary !== null) {
        const badge = document.createElement("span");
        if (lapMismatches.length === 0) {
          lapCard.classList.add("lap-pass");
          badge.className = "lap-badge ok";
          badge.textContent = "Zgodne z Sędzią ✓";
        } else {
          lapCard.classList.add("lap-fail");
          badge.className = "lap-badge fail";
          badge.textContent = `Różnica w kafelkach: ${lapMismatches.map((n) => `#${n}`).join(", ")}`;
        }
        header.appendChild(badge);
      } else {
        const onesInLap = outPrimary.slice(start, end + 1).filter(Boolean).length;
        const badge = document.createElement("span");
        badge.className = "lap-range";
        badge.textContent = onesInLap === 0 ? "cisza (same zera)" : `${onesInLap} impulsów`;
        header.appendChild(badge);
      }

      lapCard.appendChild(header);
      lapCard.appendChild(actualRow);

      extraOutPorts.forEach((extraPort) => {
        const extraSeq =
          (state.simulation.outputs && state.simulation.outputs[extraPort]) ||
          new Array(STEPS).fill(0);
        const extraOnes = extraSeq.slice(start, end + 1).filter(Boolean).length;

        const extraWrap = document.createElement("div");
        extraWrap.className = "expected-row-wrap";

        const extraLabel = document.createElement("span");
        extraLabel.className = "expected-row-label";
        extraLabel.appendChild(document.createTextNode("Czujnik "));
        const extraCode = document.createElement("code");
        extraCode.textContent = extraPort;
        extraLabel.appendChild(extraCode);
        extraLabel.appendChild(
          document.createTextNode(
            ` (${extraOnes === 0 ? "cisza — same zera" : `${extraOnes} impulsów`}):`
          )
        );
        extraWrap.appendChild(extraLabel);

        const extraRow = document.createElement("div");
        extraRow.className = "tiles-row";
        if (len !== 12) {
          extraRow.style.gridTemplateColumns = `repeat(${len}, minmax(0, 1fr))`;
        }
        for (let offset = 0; offset < len; offset++) {
          const t = start + offset;
          const extraBit = t < extraSeq.length && extraSeq[t] ? 1 : 0;
          const tile = document.createElement("button");
          tile.type = "button";
          tile.className = `bit-tile ${extraBit ? "bit-on" : ""}`;
          if (state.step === t) tile.classList.add("is-current-step");
          tile.innerHTML = `<span class="tile-bit">${extraBit}</span><span class="tile-idx">#${offset + 1}</span>`;
          tile.title = `Krok t=${t}: czujnik ${extraPort} = ${extraBit}. Kliknij, by przejść do t=${t}.`;
          tile.addEventListener("click", () => {
            setPlaying(false);
            setStep(t);
          });
          extraRow.appendChild(tile);
        }
        extraWrap.appendChild(extraRow);
        lapCard.appendChild(extraWrap);
      });

      if (expectedPrimary !== null) {
        const expWrap = document.createElement("div");
        expWrap.className = "expected-row-wrap";
        const expLabel = document.createElement("span");
        expLabel.className = "expected-row-label";
        const expSlice = expectedPrimary.slice(start, end + 1);
        const expAllZero = expSlice.every((v) => !v);
        expLabel.textContent = expAllZero
          ? "Wymaganie Sędziego: cisza (same zera)"
          : `Wymaganie Sędziego dla ${win.label}:`;
        expWrap.appendChild(expLabel);

        const expRow = document.createElement("div");
        expRow.className = "tiles-row";
        if (len !== 12) {
          expRow.style.gridTemplateColumns = `repeat(${len}, minmax(0, 1fr))`;
        }
        for (let offset = 0; offset < len; offset++) {
          const expBit = expSlice[offset] ? 1 : 0;
          const cell = document.createElement("div");
          cell.className = `bit-tile expected-mini ${expBit ? "bit-on" : ""}`;
          cell.innerHTML = `<span class="tile-bit">${expBit}</span>`;
          expRow.appendChild(cell);
        }
        expWrap.appendChild(expRow);
        lapCard.appendChild(expWrap);
      }

      els.outputLaps.appendChild(lapCard);
    });

    if (expectedPrimary !== null) {
      els.judgeVerdictBox.classList.remove("hidden", "verdict-is-pass", "verdict-is-fail");
      els.judgeVerdictPill.classList.remove("verdict-pass", "verdict-fail");
      if (allMismatches.length === 0) {
        els.judgeVerdictBox.classList.add("verdict-is-pass");
        els.judgeVerdictPill.classList.add("verdict-pass");
        els.judgeVerdictPill.textContent = "ZALICZONE ✓";
        els.judgeVerdictSummary.textContent =
          "Wszystkie sprawdzone okrążenia idealnie spełniają wymaganie Sędziego.";
      } else {
        els.judgeVerdictBox.classList.add("verdict-is-fail");
        els.judgeVerdictPill.classList.add("verdict-fail");
        els.judgeVerdictPill.textContent = "NIEZALICZONE ✗";
        const preview = allMismatches.slice(0, 3).join("; ");
        const extra = allMismatches.length > 3 ? ` (łącznie ${allMismatches.length} niezgodnych kafelków)` : "";
        els.judgeVerdictSummary.textContent = `Różnica w kafelku nr: ${preview}${extra}.`;
      }
      els.judgeRequirementText.textContent =
        (state.judgeDemo && state.judgeDemo.requirement) ||
        `Sędzia porównuje wynik czujnika ${primaryOutPort} z oczekiwanym wzorem w każdym okrążeniu.`;
    } else {
      els.judgeVerdictBox.classList.add("hidden");
    }
  }

  function updateLiveCommentary() {
    els.commentaryStep.textContent = `t = ${state.step}`;
    els.liveCommentary.classList.remove("has-collision", "has-output");

    if (!state.circuit || !state.simulation) {
      els.commentaryText.textContent = "Brak danych symulacji.";
      return;
    }

    const t = state.step;
    const activeNow = state.simulation.active_frames[t] || [];
    const collisionsNow = state.simulation.collision_frames[t] || [];
    const messages = [];

    const activeInputs = Object.entries(state.inputs || {})
      .filter(([, seq]) => seq && seq[t])
      .map(([name]) => name);
    if (activeInputs.length > 0) {
      const desc = activeInputs.map((name) =>
        name === "RESET" ? "Hamulec RESET podaje falę gaszącą (1)" : `Wejście ${name} wysłało impuls (bit 1)`
      );
      messages.push(desc.join(" • "));
    }

    if (collisionsNow.length > 0) {
      els.liveCommentary.classList.add("has-collision");
      const coords = collisionsNow.map(([x, y]) => `(${x},${y})`).join(", ");
      messages.push(
        `KOLIZJA w ${coords}: spotkały się co najmniej 2 sygnały i nawzajem się zgasiły (reguła 'dokładnie jeden')!`
      );
    }

    if (t > 0) {
      const prevActive = state.simulation.active_frames[t - 1] || [];
      const outDeg = new Map();
      state.circuit.edges.forEach(([u]) => {
        const k = coordKey(u[0], u[1]);
        outDeg.set(k, (outDeg.get(k) || 0) + 1);
      });
      const splits = prevActive.filter(([x, y]) => (outDeg.get(coordKey(x, y)) || 0) >= 2);
      if (splits.length > 0) {
        const coords = splits.map(([x, y]) => `(${x},${y})`).join(", ");
        messages.push(`Sygnał rozdzielił się na rozwidleniu ${coords} na 2 gałęzie.`);
      }
    }

    const activeOutputs = Object.entries(state.simulation.outputs || {})
      .filter(([, seq]) => seq && seq[t])
      .map(([name]) => name);
    if (activeOutputs.length > 0) {
      if (collisionsNow.length === 0) {
        els.liveCommentary.classList.add("has-output");
      }
      messages.push(`Czujnik ${activeOutputs.join(", ")} odebrał bit 1!`);
    }

    if (messages.length === 0) {
      if (activeNow.length > 0) {
        messages.push(
          `Impulsy (${activeNow.length} ${activeNow.length === 1 ? "aktywne pole" : "aktywne pola"}) spokojnie wędrują wzdłuż przewodów.`
        );
      } else {
        messages.push("Cisza na całej planszy — brak aktywnych impulsów w tym kroku.");
      }
    }

    els.commentaryText.textContent = messages.join(" ");
  }

  function updateTelemetry() {
    const total = state.simulation ? state.simulation.steps : STEPS;
    els.stepCounter.textContent = `t = ${state.step} / ${total - 1}`;

    if (state.circuit) {
      els.statEdges.textContent = String(state.circuit.edges.length);
      els.statDisabled.textContent = String(state.circuit.disabled.length);
    }

    updateLiveCommentary();
    updateInspector();
    renderPatternPanels();

    if (!state.simulation) {
      els.statActiveNow.textContent = "0";
      els.statCollisionsNow.textContent = "0";
      els.collisionsList.textContent = "Brak";
      els.outputPulses.textContent = "—";
      els.scopeSummary.textContent = "";
      return;
    }

    const activeNow = state.simulation.active_frames[state.step] || [];
    const collisionsNow = state.simulation.collision_frames[state.step] || [];
    els.statActiveNow.textContent = String(activeNow.length);
    els.statCollisionsNow.textContent = String(collisionsNow.length);

    els.collisionsList.textContent =
      collisionsNow.length > 0
        ? collisionsNow.map(([x, y]) => `(${x},${y})`).join(", ")
        : "Brak kolizji w tym kroku";

    const pulseMap = state.simulation.stats.output_pulse_steps || {};
    const outNames = Object.keys(pulseMap);
    els.outputPulses.textContent = outNames.length
      ? outNames
          .map((n) => `${n} [${pulseMap[n].length}]: ${pulseMap[n].length ? pulseMap[n].join(", ") : "brak"}`)
          .join("\n")
      : "Brak czujników";

    const stats = state.simulation.stats;
    const firstCol =
      stats.first_collision_step !== null ? `pierwsza kolizja t=${stats.first_collision_step}` : "brak kolizji";
    els.scopeSummary.textContent = `aktywacje=${stats.total_active_events} • kolizje=${stats.total_collision_events} (${firstCol})`;
  }

  async function runSimulation() {
    if (!state.circuit) return;
    showStatus("");
    try {
      const resp = await fetch("/api/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          circuit: state.circuit,
          inputs: state.inputs,
          steps: STEPS,
          engine: "bitboard",
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        showStatus(`Błąd symulacji: ${data.error || resp.statusText}`);
        return;
      }
      state.simulation = data;
      state.inputs = data.inputs;
      if (state.step >= data.steps) state.step = 0;
      updateStoryAndProvenance();
      updateTelemetry();
      drawGrid();
      if (els.engineeringDetails.open) {
        drawScope();
      }
    } catch (err) {
      showStatus(`Błąd komunikacji z serwerem: ${err.message}`);
    }
  }

  function setTool(tool) {
    state.tool = tool;
    state.arrowStart = null;
    state.arrowHover = null;
    state.isDraggingArrow = false;
    els.toolInspect.classList.toggle("active", tool === "inspect");
    els.toolDisable.classList.toggle("active", tool === "disable");
    els.toolArrow.classList.toggle("active", tool === "arrow");
    els.gridCanvas.style.cursor = tool === "inspect" ? "pointer" : "crosshair";
    drawGrid();
  }

  function setStep(nextStep) {
    const maxStep = state.simulation ? state.simulation.steps - 1 : STEPS - 1;
    state.step = Math.max(0, Math.min(maxStep, nextStep));
    updateTelemetry();
    drawGrid();
    if (els.engineeringDetails.open) {
      drawScope();
    }
  }

  function setPlaying(shouldPlay) {
    state.playing = shouldPlay;
    els.btnPlay.textContent = shouldPlay ? "Pause" : "Play";
    if (shouldPlay) {
      state.lastFrameTime = performance.now();
      const loop = (now) => {
        if (!state.playing) return;
        const intervalMs = 1000 / state.fps;
        if (now - state.lastFrameTime >= intervalMs) {
          state.lastFrameTime = now;
          const total = state.simulation ? state.simulation.steps : STEPS;
          setStep((state.step + 1) % total);
        }
        state.rafId = requestAnimationFrame(loop);
      };
      state.rafId = requestAnimationFrame(loop);
    } else if (state.rafId !== null) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
  }

  function toggleDisabledAndSimulate(x, y) {
    if (!state.circuit) return;
    const idx = state.circuit.disabled.findIndex((c) => c[0] === x && c[1] === y);
    if (idx >= 0) {
      state.circuit.disabled.splice(idx, 1);
    } else {
      state.circuit.disabled.push([x, y]);
    }
    state.modified = true;
    runSimulation();
  }

  function toggleEdgeAndSimulate(u, v) {
    if (!state.circuit) return false;
    const dx = Math.abs(v[0] - u[0]);
    const dy = Math.abs(v[1] - u[1]);
    if (dx + dy !== 1) return false;

    const idx = state.circuit.edges.findIndex(
      (e) => e[0][0] === u[0] && e[0][1] === u[1] && e[1][0] === v[0] && e[1][1] === v[1]
    );
    if (idx >= 0) {
      state.circuit.edges.splice(idx, 1);
    } else {
      state.circuit.edges.push([
        [u[0], u[1]],
        [v[0], v[1]],
      ]);
    }
    state.modified = true;
    runSimulation();
    return true;
  }

  async function selectTour(tourId) {
    const tour = state.tours.find((t) => t.id === tourId);
    if (!tour) return;
    setPlaying(false);
    state.sourceKind = "tour";
    state.activeTourId = tour.id;
    state.activePresetId = null;
    state.baseCircuit = deepClone(tour.circuit);
    state.circuit = deepClone(tour.circuit);
    state.provenance = tour.provenance;
    state.provenanceNote = tour.provenance_note || "";
    state.sourceTitle = tour.title;
    state.sourceStory = tour.story;
    state.controlCell = tour.control_cell ? [...tour.control_cell] : null;
    state.zones = deepClone(tour.zones || []);
    state.discoveredBricks = deepClone(tour.discovered_bricks || []);
    state.readoutWindows = deepClone(tour.readout_windows || []);
    state.expectedOutputs = tour.expected_outputs ? deepClone(tour.expected_outputs) : null;
    state.expectedRule = tour.expected_rule || null;
    state.judgeDemo = tour.judge_demo ? deepClone(tour.judge_demo) : null;
    state.cellNotes = deepClone(tour.cell_notes || {});
    state.attemptInfo = null;
    state.scenarios = deepClone(tour.scenarios || []);
    state.activeScenarioIdx = 0;
    state.inputs = state.scenarios[0] ? deepClone(state.scenarios[0].inputs) : {};
    state.modified = false;
    state.selectedCell = null;
    state.step = 0;

    els.presetSelect.value = "";
    els.artifactSelect.value = "";
    renderActsBar();
    renderScenarioButtons();
    renderBricksLibrary();
    updateStoryAndProvenance();
    await runSimulation();
  }

  async function selectPreset(presetId) {
    const preset = state.presets.find((p) => p.id === presetId);
    if (!preset) return;
    setPlaying(false);
    state.sourceKind = "preset";
    state.activeTourId = null;
    state.activePresetId = preset.id;
    state.baseCircuit = deepClone(preset.circuit);
    state.circuit = deepClone(preset.circuit);
    state.provenance = preset.provenance;
    state.provenanceNote = "Klasyczny układ wzorcowy na pełnej planszy 25×15.";
    state.sourceTitle = preset.name;
    state.sourceStory = preset.description;
    state.controlCell = preset.control_cell ? [...preset.control_cell] : null;
    state.zones = defaultZonesForPreset(preset.id);
    state.discoveredBricks = [];
    state.readoutWindows = defaultReadoutWindowsForPreset(preset.id);
    state.expectedOutputs = null;
    state.expectedRule = null;
    state.judgeDemo = null;
    state.cellNotes = {};
    state.attemptInfo = null;
    state.scenarios = Object.entries(preset.scenarios || {}).map(([label, inputs]) => ({
      id: label,
      label,
      description: "",
      inputs,
      badge: "normal",
    }));
    state.activeScenarioIdx = 0;
    state.inputs = state.scenarios[0] ? deepClone(state.scenarios[0].inputs) : {};
    state.modified = false;
    state.selectedCell = null;
    state.step = 0;

    els.artifactSelect.value = "";
    renderActsBar();
    renderScenarioButtons();
    renderBricksLibrary();
    updateStoryAndProvenance();
    await runSimulation();
  }

  async function selectArtifact(filename) {
    if (!filename) return;
    setPlaying(false);
    showStatus("");
    try {
      const resp = await fetch(`/api/artifacts/${encodeURIComponent(filename)}`);
      const payload = await resp.json();
      if (!resp.ok) {
        showStatus(`Nie udało się wczytać artefaktu: ${payload.error || resp.statusText}`);
        return;
      }
      const data = payload.data || {};
      const meta = payload.meta || {};
      if (!data.circuit) {
        showStatus(
          `Plik "${filename}" to raport metryk/benchmarku (nie zawiera schematu obwodu). Wybierz jeden z 3 Aktów lub preset.`
        );
        els.artifactSelect.value = "";
        return;
      }

      state.sourceKind = "artifact";
      state.activeTourId = null;
      state.activePresetId = null;
      state.baseCircuit = deepClone(data.circuit);
      state.circuit = deepClone(data.circuit);
      state.inputs = deepClone(data.inputs || {});
      state.provenance = payload.provenance || "ARTEFAKT_EKSPERYMENTU";
      state.provenanceNote = meta.provenance_note || `Zapisany artefakt z artifacts/${filename}`;
      state.sourceTitle = data.name || filename;
      state.sourceStory = meta.story || data.description || `Zapisany przebieg eksperymentalny (${filename}).`;
      state.controlCell = data.control_cell || null;
      state.zones = deepClone(meta.zones || []);
      state.discoveredBricks = deepClone(meta.discovered_bricks || []);
      state.readoutWindows = deepClone(meta.readout_windows || defaultReadoutWindowsForPreset(""));
      state.expectedOutputs = meta.expected_outputs ? deepClone(meta.expected_outputs) : null;
      state.expectedRule = meta.expected_rule || null;
      state.judgeDemo = meta.judge_demo ? deepClone(meta.judge_demo) : null;
      state.cellNotes = deepClone(meta.cell_notes || {});
      state.attemptInfo = meta.attempt_info || null;
      state.scenarios = [];
      state.activeScenarioIdx = -1;
      state.modified = false;
      state.selectedCell = null;
      state.step = 0;

      els.presetSelect.value = "";
      renderActsBar();
      renderScenarioButtons();
      renderBricksLibrary();
      updateStoryAndProvenance();
      await runSimulation();
    } catch (err) {
      showStatus(`Błąd odczytu artefaktu: ${err.message}`);
    }
  }

  function applyRandomWord12() {
    if (!state.circuit) return;
    const portNames = Object.keys(state.circuit.inputs || {});
    if (portNames.length === 0) return;
    const primary = portNames.includes("A") ? "A" : portNames[0];
    const word = 1 + Math.floor(Math.random() * 4095);
    const seq = new Array(STEPS).fill(0);
    for (let i = 0; i < 12; i++) {
      seq[i] = (word >> i) & 1;
    }
    state.inputs[primary] = seq;
    state.activeScenarioIdx = -1;
    renderScenarioButtons();
    state.step = 0;
    runSimulation();
  }

  function applySinglePulse() {
    if (!state.circuit) return;
    const portNames = Object.keys(state.circuit.inputs || {});
    if (portNames.length === 0) return;
    const primary = portNames.includes("A") ? "A" : portNames[0];
    const seq = new Array(STEPS).fill(0);
    seq[0] = 1;
    state.inputs[primary] = seq;
    state.activeScenarioIdx = -1;
    renderScenarioButtons();
    state.step = 0;
    runSimulation();
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    const radius = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.arcTo(x + w, y, x + w, y + h, radius);
    ctx.arcTo(x + w, y + h, x, y + h, radius);
    ctx.arcTo(x, y + h, x, y, radius);
    ctx.arcTo(x, y, x + w, y, radius);
    ctx.closePath();
  }

  function drawPipeArrow(ctx, x1, y1, x2, y2, isHot, pipeWidth, headSize) {
    const angle = Math.atan2(y2 - y1, x2 - x1);
    ctx.save();
    ctx.lineCap = "round";

    if (isHot) {
      ctx.strokeStyle = "rgba(34, 211, 238, 0.34)";
      ctx.lineWidth = pipeWidth + 6;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    }

    ctx.strokeStyle = isHot ? "#22d3ee" : "#334b6b";
    ctx.lineWidth = pipeWidth;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();

    ctx.strokeStyle = isHot ? "#ecfeff" : "#56749c";
    ctx.lineWidth = Math.max(1.5, pipeWidth * 0.36);
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();

    const mx = (x1 + x2) * 0.54 + Math.cos(angle) * 2;
    const my = (y1 + y2) * 0.54 + Math.sin(angle) * 2;
    ctx.fillStyle = isHot ? "#ecfeff" : "#94b4d8";
    ctx.beginPath();
    ctx.moveTo(mx + Math.cos(angle) * (headSize * 0.55), my + Math.sin(angle) * (headSize * 0.55));
    ctx.lineTo(
      mx - Math.cos(angle - Math.PI / 5) * headSize,
      my - Math.sin(angle - Math.PI / 5) * headSize
    );
    ctx.lineTo(
      mx - Math.cos(angle + Math.PI / 5) * headSize,
      my - Math.sin(angle + Math.PI / 5) * headSize
    );
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  function drawGrid() {
    const canvas = els.gridCanvas;
    if (!state.circuit) return;

    const w = state.circuit.width;
    const h = state.circuit.height;
    const parentWidth = Math.max(320, canvas.parentElement.clientWidth - 2);
    const padLeft = 28;
    const padTop = 34;
    const padRight = 16;
    const padBottom = 28;
    const maxCell = w <= 16 ? 58 : 40;
    const cell = Math.max(20, Math.min(maxCell, Math.floor((parentWidth - padLeft - padRight) / w)));
    const cssWidth = padLeft + padRight + w * cell;
    const cssHeight = padTop + padBottom + h * cell;
    const dpr = window.devicePixelRatio || 1;

    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;
    canvas.width = Math.round(cssWidth * dpr);
    canvas.height = Math.round(cssHeight * dpr);

    state.gridGeom = { padLeft, padTop, cell, w, h };

    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#070c14";
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    const activeSet = new Set();
    const collisionSet = new Set();
    if (state.simulation) {
      (state.simulation.active_frames[state.step] || []).forEach(([x, y]) =>
        activeSet.add(coordKey(x, y))
      );
      (state.simulation.collision_frames[state.step] || []).forEach(([x, y]) =>
        collisionSet.add(coordKey(x, y))
      );
    }
    const disabledSet = new Set(state.circuit.disabled.map(([x, y]) => coordKey(x, y)));

    const usedCells = new Set();
    state.circuit.edges.forEach(([u, v]) => {
      usedCells.add(coordKey(u[0], u[1]));
      usedCells.add(coordKey(v[0], v[1]));
    });
    Object.values(state.circuit.inputs || {}).forEach(([x, y]) => usedCells.add(coordKey(x, y)));
    Object.values(state.circuit.outputs || {}).forEach(([x, y]) => usedCells.add(coordKey(x, y)));

    const monoFont = getComputedStyle(document.body).getPropertyValue("--mono");
    const sansFont = getComputedStyle(document.body).getPropertyValue("--sans");

    ctx.fillStyle = "#475a74";
    ctx.font = `10px ${monoFont}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (let x = 0; x < w; x++) {
      ctx.fillText(String(x), padLeft + x * cell + cell / 2, padTop - 12);
    }
    ctx.textAlign = "right";
    for (let y = 0; y < h; y++) {
      ctx.fillText(String(y), padLeft - 7, padTop + y * cell + cell / 2);
    }

    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const px = padLeft + x * cell;
        const py = padTop + y * cell;
        const key = coordKey(x, y);
        const isUsed = usedCells.has(key);

        ctx.fillStyle = isUsed ? "#101c2e" : "#090f19";
        ctx.fillRect(px + 1, py + 1, cell - 2, cell - 2);

        ctx.strokeStyle = isUsed ? "rgba(71, 102, 145, 0.35)" : "rgba(30, 44, 66, 0.35)";
        ctx.lineWidth = 1;
        ctx.strokeRect(px + 0.5, py + 0.5, cell, cell);
      }
    }

    if (state.showZones && state.zones && state.zones.length > 0) {
      state.zones.forEach((zone) => {
        const pal = ZONE_PALETTES[zone.color] || ZONE_PALETTES.cyan;
        const zx = padLeft + zone.x1 * cell - 4;
        const zy = padTop + zone.y1 * cell - 4;
        const zw = (zone.x2 - zone.x1 + 1) * cell + 8;
        const zh = (zone.y2 - zone.y1 + 1) * cell + 8;

        ctx.save();
        drawRoundedRect(ctx, zx, zy, zw, zh, 12);
        ctx.fillStyle = pal.fill;
        ctx.fill();
        ctx.strokeStyle = pal.stroke;
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.restore();
      });
    }

    const edgeSet = new Set(state.circuit.edges.map(([u, v]) => edgeKey(u, v)));
    const pipeWidth = Math.max(4, Math.min(8, cell * 0.16));
    const headSize = Math.max(6, Math.min(10, cell * 0.2));

    for (const [u, v] of state.circuit.edges) {
      const hasReverse = edgeSet.has(edgeKey(v, u));
      const ux = padLeft + u[0] * cell + cell / 2;
      const uy = padTop + u[1] * cell + cell / 2;
      const vx = padLeft + v[0] * cell + cell / 2;
      const vy = padTop + v[1] * cell + cell / 2;
      const dx = vx - ux;
      const dy = vy - uy;
      const len = Math.hypot(dx, dy) || 1;
      const nx = -dy / len;
      const ny = dx / len;
      const lateral = hasReverse ? cell * 0.16 : 0;

      const uActive = activeSet.has(coordKey(u[0], u[1]));
      drawPipeArrow(
        ctx,
        ux + nx * lateral,
        uy + ny * lateral,
        vx + nx * lateral,
        vy + ny * lateral,
        uActive,
        pipeWidth,
        headSize
      );
    }

    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const key = coordKey(x, y);
        const px = padLeft + x * cell;
        const py = padTop + y * cell;
        const cx = px + cell / 2;
        const cy = py + cell / 2;

        if (usedCells.has(key)) {
          ctx.fillStyle = "#1a2b44";
          ctx.beginPath();
          ctx.arc(cx, cy, Math.max(4.5, cell * 0.16), 0, Math.PI * 2);
          ctx.fill();
        }

        if (activeSet.has(key)) {
          const grad = ctx.createRadialGradient(cx, cy, 2, cx, cy, cell * 0.48);
          grad.addColorStop(0, "#ffffff");
          grad.addColorStop(0.4, "#22d3ee");
          grad.addColorStop(1, "rgba(34, 211, 238, 0.02)");
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(cx, cy, cell * 0.45, 0, Math.PI * 2);
          ctx.fill();
        }

        if (collisionSet.has(key)) {
          ctx.fillStyle = "rgba(244, 63, 94, 0.34)";
          ctx.beginPath();
          ctx.arc(cx, cy, cell * 0.46, 0, Math.PI * 2);
          ctx.fill();

          ctx.strokeStyle = "#f43f5e";
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.arc(cx, cy, cell * 0.38, 0, Math.PI * 2);
          ctx.stroke();

          ctx.strokeStyle = "#ffe4e6";
          ctx.lineWidth = 2;
          const r = cell * 0.21;
          ctx.beginPath();
          ctx.moveTo(cx - r, cy - r);
          ctx.lineTo(cx + r, cy + r);
          ctx.moveTo(cx + r, cy - r);
          ctx.lineTo(cx - r, cy + r);
          ctx.stroke();
        }

        if (state.controlCell && state.controlCell[0] === x && state.controlCell[1] === y) {
          ctx.save();
          ctx.setLineDash([3, 3]);
          ctx.strokeStyle = "rgba(245, 158, 11, 0.72)";
          ctx.lineWidth = 1.6;
          drawRoundedRect(ctx, px + 3, py + 3, cell - 6, cell - 6, 6);
          ctx.stroke();
          ctx.restore();
        }

        if (disabledSet.has(key)) {
          ctx.strokeStyle = "#f59e0b";
          ctx.lineWidth = 3.2;
          ctx.beginPath();
          ctx.arc(cx, cy, cell * 0.37, 0, Math.PI * 2);
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(cx - cell * 0.23, cy + cell * 0.23);
          ctx.lineTo(cx + cell * 0.23, cy - cell * 0.23);
          ctx.stroke();
        }
      }
    }

    const drawPortBadge = (pos, label, fill, border) => {
      const px = padLeft + pos[0] * cell;
      const py = padTop + pos[1] * cell;
      ctx.save();
      drawRoundedRect(ctx, px + 2, py + 2, cell - 4, cell - 4, 7);
      ctx.strokeStyle = border;
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.font = `700 10px ${monoFont}`;
      const textW = ctx.measureText(label).width;
      const bw = Math.min(cell - 4, Math.max(18, textW + 8));
      drawRoundedRect(ctx, px + 3, py + 3, bw, 14, 4);
      ctx.fillStyle = fill;
      ctx.fill();

      ctx.fillStyle = "#04111d";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(label, px + 6, py + 10);
      ctx.restore();
    };

    Object.entries(state.circuit.inputs || {}).forEach(([name, pos]) => {
      const isReset = name === "RESET";
      drawPortBadge(pos, name, isReset ? "#fbbf24" : "#34d399", isReset ? "#f59e0b" : "#10b981");
    });
    Object.entries(state.circuit.outputs || {}).forEach(([name, pos]) => {
      drawPortBadge(pos, name, "#60a5fa", "#3b82f6");
    });

    if (state.showZones && state.zones && state.zones.length > 0) {
      state.zones.forEach((zone) => {
        const pal = ZONE_PALETTES[zone.color] || ZONE_PALETTES.cyan;
        const zx = padLeft + zone.x1 * cell - 4;
        const zy = padTop + zone.y1 * cell - 4;
        const zh = (zone.y2 - zone.y1 + 1) * cell + 8;

        ctx.save();
        ctx.font = `700 11px ${sansFont}`;
        const labelText = zone.label || "";
        const tw = ctx.measureText(labelText).width;
        const pillW = tw + 14;
        const pillH = 20;
        const preferBelow = zone.y1 > 0 && zone.color === "cyan";
        const pillY = preferBelow
          ? Math.min(cssHeight - pillH - 2, zy + zh + 4)
          : Math.max(2, zy - pillH - 3);
        const pillX = Math.max(padLeft, Math.min(cssWidth - pillW - 6, zx));

        drawRoundedRect(ctx, pillX, pillY, pillW, pillH, 6);
        ctx.fillStyle = pal.pillBg;
        ctx.fill();
        ctx.strokeStyle = pal.stroke;
        ctx.lineWidth = 1.2;
        ctx.stroke();

        ctx.fillStyle = pal.pillText;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(labelText, pillX + 7, pillY + pillH / 2 + 0.5);
        ctx.restore();
      });
    }

    if (state.selectedCell) {
      const [sx, sy] = state.selectedCell;
      ctx.save();
      drawRoundedRect(ctx, padLeft + sx * cell + 1, padTop + sy * cell + 1, cell - 2, cell - 2, 6);
      ctx.strokeStyle = "#facc15";
      ctx.lineWidth = 2.4;
      ctx.stroke();
      ctx.restore();
    }

    if (state.tool === "arrow" && state.arrowStart) {
      const [sx, sy] = state.arrowStart;
      ctx.strokeStyle = "#fde047";
      ctx.lineWidth = 2.5;
      ctx.strokeRect(padLeft + sx * cell + 2, padTop + sy * cell + 2, cell - 4, cell - 4);
      if (state.arrowHover) {
        const [hx, hy] = state.arrowHover;
        if (Math.abs(hx - sx) + Math.abs(hy - sy) === 1) {
          drawPipeArrow(
            ctx,
            padLeft + sx * cell + cell / 2,
            padTop + sy * cell + cell / 2,
            padLeft + hx * cell + cell / 2,
            padTop + hy * cell + cell / 2,
            true,
            pipeWidth,
            headSize
          );
        }
      }
    }

    if (state.hoverCell) {
      const [hx, hy] = state.hoverCell;
      ctx.strokeStyle = "rgba(255, 255, 255, 0.38)";
      ctx.lineWidth = 1.4;
      ctx.strokeRect(padLeft + hx * cell + 1, padTop + hy * cell + 1, cell - 2, cell - 2);
    }
  }

  function cellFromMouseEvent(evt) {
    if (!state.gridGeom) return null;
    const rect = els.gridCanvas.getBoundingClientRect();
    const mx = evt.clientX - rect.left;
    const my = evt.clientY - rect.top;
    const { padLeft, padTop, cell, w, h } = state.gridGeom;
    const x = Math.floor((mx - padLeft) / cell);
    const y = Math.floor((my - padTop) / cell);
    if (x < 0 || x >= w || y < 0 || y >= h) return null;
    return [x, y];
  }

  function drawScope() {
    const canvas = els.scopeCanvas;
    if (!state.simulation || !els.engineeringDetails.open) return;

    const inputNames = Object.keys(state.inputs || {});
    const outputNames = Object.keys(state.simulation.outputs || {});
    const channels = [
      ...inputNames.map((name) => ({
        kind: "input",
        name,
        data: state.inputs[name] || [],
        color: name === "RESET" ? "#f59e0b" : "#34d399",
      })),
      ...outputNames.map((name) => ({
        kind: "output",
        name,
        data: state.simulation.outputs[name] || [],
        color: "#22d3ee",
      })),
    ];

    const steps = state.simulation.steps;
    const cssWidth = Math.max(480, canvas.parentElement.clientWidth - 2);
    const headerH = 24;
    const rowH = 38;
    const padRight = 14;
    const labelW = 92;
    const cssHeight = headerH + channels.length * rowH + 10;
    const dpr = window.devicePixelRatio || 1;

    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;
    canvas.width = Math.round(cssWidth * dpr);
    canvas.height = Math.round(cssHeight * dpr);

    const plotW = cssWidth - labelW - padRight;
    const stepW = plotW / steps;
    state.scopeGeom = { headerH, rowH, labelW, plotW, stepW, steps, channels };

    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#070c14";
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    const monoFont = getComputedStyle(document.body).getPropertyValue("--mono");

    for (let t = 0; t < steps; t++) {
      const x = labelW + t * stepW;
      if (Math.floor(t / 12) % 2 === 1) {
        ctx.fillStyle = "rgba(30, 41, 59, 0.28)";
        ctx.fillRect(x, headerH, stepW, channels.length * rowH);
      }
      if (t % 8 === 0 || t === steps - 1) {
        ctx.strokeStyle = "rgba(71, 85, 105, 0.4)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x + 0.5, headerH);
        ctx.lineTo(x + 0.5, headerH + channels.length * rowH);
        ctx.stroke();

        ctx.fillStyle = "#94a3b8";
        ctx.font = `10px ${monoFont}`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(String(t), x + stepW / 2, headerH / 2);
      }
    }

    channels.forEach((ch, rowIdx) => {
      const yTop = headerH + rowIdx * rowH;
      const yBase = yTop + rowH - 7;
      const spikeH = rowH - 14;

      ctx.strokeStyle = "#1e293b";
      ctx.beginPath();
      ctx.moveTo(0, yTop + 0.5);
      ctx.lineTo(cssWidth, yTop + 0.5);
      ctx.stroke();

      ctx.fillStyle = ch.kind === "input" ? "#d1fae5" : "#cffafe";
      ctx.font = `700 11px ${monoFont}`;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(ch.kind === "input" ? `IN  ${ch.name}` : `OUT ${ch.name}`, 10, yTop + rowH / 2);

      ctx.strokeStyle = "#26364e";
      ctx.beginPath();
      ctx.moveTo(labelW, yBase + 0.5);
      ctx.lineTo(labelW + plotW, yBase + 0.5);
      ctx.stroke();

      ctx.fillStyle = ch.color;
      for (let t = 0; t < steps; t++) {
        if (ch.data[t]) {
          const x = labelW + t * stepW;
          const barW = Math.max(2, stepW * 0.72);
          ctx.fillRect(x + (stepW - barW) / 2, yBase - spikeH, barW, spikeH);
        }
      }
    });

    ctx.fillStyle = "#f43f5e";
    for (let t = 0; t < steps; t++) {
      if ((state.simulation.collision_frames[t] || []).length > 0) {
        const x = labelW + t * stepW + stepW / 2;
        ctx.beginPath();
        ctx.arc(x, headerH - 3, 2.5, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    const cursorX = labelW + state.step * stepW + stepW / 2;
    ctx.strokeStyle = "#facc15";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(cursorX, 2);
    ctx.lineTo(cursorX, headerH + channels.length * rowH);
    ctx.stroke();
  }

  function handleScopeClick(evt) {
    if (!state.scopeGeom) return;
    const rect = els.scopeCanvas.getBoundingClientRect();
    const mx = evt.clientX - rect.left;
    const my = evt.clientY - rect.top;
    const { headerH, rowH, labelW, plotW, stepW, steps, channels } = state.scopeGeom;
    if (mx < labelW || mx > labelW + plotW) return;

    const clickedStep = Math.max(0, Math.min(steps - 1, Math.floor((mx - labelW) / stepW)));
    state.step = clickedStep;

    if (my >= headerH) {
      const rowIdx = Math.floor((my - headerH) / rowH);
      const ch = channels[rowIdx];
      if (ch && ch.kind === "input") {
        const seq = state.inputs[ch.name];
        if (seq && clickedStep < seq.length) {
          seq[clickedStep] = seq[clickedStep] ? 0 : 1;
          state.activeScenarioIdx = -1;
          renderScenarioButtons();
          runSimulation();
          return;
        }
      }
    }

    updateTelemetry();
    drawGrid();
    drawScope();
  }

  function bindEvents() {
    els.viewFriendly.addEventListener("click", () => setViewMode("friendly"));
    els.viewEngineering.addEventListener("click", () => setViewMode("engineering"));

    els.presetSelect.addEventListener("change", () => {
      if (els.presetSelect.value) selectPreset(els.presetSelect.value);
    });

    els.artifactSelect.addEventListener("change", () => {
      if (els.artifactSelect.value) selectArtifact(els.artifactSelect.value);
    });

    els.toolInspect.addEventListener("click", () => setTool("inspect"));
    els.toolDisable.addEventListener("click", () => setTool("disable"));
    els.toolArrow.addEventListener("click", () => setTool("arrow"));

    els.chkShowZones.addEventListener("change", () => {
      state.showZones = els.chkShowZones.checked;
      drawGrid();
    });

    els.btnToggleControl.addEventListener("click", () => {
      if (!state.controlCell) return;
      toggleDisabledAndSimulate(state.controlCell[0], state.controlCell[1]);
    });

    els.btnResetCircuit.addEventListener("click", () => {
      if (!state.baseCircuit) return;
      state.circuit = deepClone(state.baseCircuit);
      state.modified = false;
      state.arrowStart = null;
      runSimulation();
    });

    els.btnRandomWord.addEventListener("click", applyRandomWord12);
    els.btnSinglePulse.addEventListener("click", applySinglePulse);

    els.btnPlay.addEventListener("click", () => setPlaying(!state.playing));
    els.btnPrev.addEventListener("click", () => {
      setPlaying(false);
      setStep(state.step - 1);
    });
    els.btnNext.addEventListener("click", () => {
      setPlaying(false);
      setStep(state.step + 1);
    });
    els.btnResetTime.addEventListener("click", () => {
      setPlaying(false);
      setStep(0);
    });

    els.speedSlider.addEventListener("input", () => {
      state.fps = Number(els.speedSlider.value);
      els.speedLabel.textContent = `${state.fps} kroków/s`;
    });

    els.engineeringDetails.addEventListener("toggle", () => {
      if (els.engineeringDetails.open) {
        requestAnimationFrame(() => drawScope());
      }
    });

    els.gridCanvas.addEventListener("mousedown", (evt) => {
      const cell = cellFromMouseEvent(evt);
      if (!cell) return;
      if (state.tool === "inspect") {
        state.selectedCell = cell;
        updateInspector();
        drawGrid();
        return;
      }
      if (state.tool === "disable") {
        state.selectedCell = cell;
        toggleDisabledAndSimulate(cell[0], cell[1]);
        return;
      }
      if (state.tool === "arrow") {
        if (
          state.arrowStart &&
          Math.abs(cell[0] - state.arrowStart[0]) + Math.abs(cell[1] - state.arrowStart[1]) === 1
        ) {
          toggleEdgeAndSimulate(state.arrowStart, cell);
          state.arrowStart = null;
          state.arrowHover = null;
          state.isDraggingArrow = false;
        } else {
          state.arrowStart = cell;
          state.arrowHover = cell;
          state.isDraggingArrow = true;
          drawGrid();
        }
      }
    });

    els.gridCanvas.addEventListener("mousemove", (evt) => {
      const cell = cellFromMouseEvent(evt);
      state.hoverCell = cell;
      if (cell) {
        const [x, y] = cell;
        const off = isDisabled(x, y) ? " [zablokowane]" : "";
        els.hoverReadout.textContent = `Pole (${x}, ${y})${off}`;
      } else {
        els.hoverReadout.textContent = "Kliknij pole na planszy, aby zobaczyć jego rolę.";
      }
      if (state.isDraggingArrow && state.tool === "arrow") {
        state.arrowHover = cell;
      }
      drawGrid();
    });

    els.gridCanvas.addEventListener("mouseup", (evt) => {
      if (!state.isDraggingArrow || state.tool !== "arrow") return;
      const cell = cellFromMouseEvent(evt);
      state.isDraggingArrow = false;
      if (cell && state.arrowStart) {
        const dist = Math.abs(cell[0] - state.arrowStart[0]) + Math.abs(cell[1] - state.arrowStart[1]);
        if (dist === 1) {
          toggleEdgeAndSimulate(state.arrowStart, cell);
          state.arrowStart = null;
          state.arrowHover = null;
        }
      }
      drawGrid();
    });

    els.gridCanvas.addEventListener("mouseleave", () => {
      state.hoverCell = null;
      state.isDraggingArrow = false;
      drawGrid();
    });

    els.scopeCanvas.addEventListener("click", handleScopeClick);

    window.addEventListener("resize", () => {
      drawGrid();
      if (els.engineeringDetails.open) drawScope();
    });

    window.addEventListener("keydown", (evt) => {
      if (evt.target && ["INPUT", "SELECT", "TEXTAREA"].includes(evt.target.tagName)) return;
      if (evt.code === "Space") {
        evt.preventDefault();
        setPlaying(!state.playing);
      } else if (evt.code === "ArrowRight") {
        evt.preventDefault();
        setPlaying(false);
        setStep(state.step + 1);
      } else if (evt.code === "ArrowLeft") {
        evt.preventDefault();
        setPlaying(false);
        setStep(state.step - 1);
      }
    });
  }

  async function init() {
    bindEvents();
    setTool("inspect");
    setViewMode("friendly");
    try {
      const [toursResp, presetsResp, artifactsResp] = await Promise.all([
        fetch("/api/tours"),
        fetch("/api/presets"),
        fetch("/api/artifacts"),
      ]);
      const toursData = await toursResp.json();
      const presetsData = await presetsResp.json();
      const artifactsData = await artifactsResp.json();

      state.tours = toursData.tours || [];
      state.presets = presetsData.presets || [];
      state.artifacts = artifactsData.artifacts || [];

      els.presetSelect.innerHTML = "";
      const presetPlaceholder = document.createElement("option");
      presetPlaceholder.value = "";
      presetPlaceholder.textContent = "— wybierz preset 25×15 —";
      els.presetSelect.appendChild(presetPlaceholder);
      state.presets.forEach((p) => {
        const opt = document.createElement("option");
        opt.value = p.id;
        opt.textContent = `${p.name} [${formatProvenanceLabel(p.provenance)}]`;
        els.presetSelect.appendChild(opt);
      });

      els.artifactSelect.innerHTML = "";
      const artPlaceholder = document.createElement("option");
      artPlaceholder.value = "";
      artPlaceholder.textContent = state.artifacts.length
        ? "— wybierz artefakt —"
        : "— brak artefaktów —";
      els.artifactSelect.appendChild(artPlaceholder);
      state.artifacts.forEach((art) => {
        const opt = document.createElement("option");
        opt.value = art.filename;
        opt.textContent = `${art.filename} [${art.loadable ? "ślad" : art.kind}]`;
        els.artifactSelect.appendChild(opt);
      });

      if (state.tours.length > 0) {
        await selectTour(state.tours[0].id);
      } else if (state.presets.length > 0) {
        await selectPreset(state.presets[0].id);
      }
    } catch (err) {
      showStatus(`Błąd inicjalizacji Stołu Odkryć: ${err.message}`);
    }
  }

  init();
})();
