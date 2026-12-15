(() => {
  "use strict";

  const STEPS = 128;

  const state = {
    presets: [],
    artifacts: [],
    activePreset: null,
    baseCircuit: null,
    circuit: null,
    inputs: {},
    simulation: null,
    provenance: "PRESET_WZORCOWY",
    sourceTitle: "",
    sourceDesc: "",
    controlCell: null,
    modified: false,
    pendingResim: false,
    tool: "disable", // "disable" | "arrow"
    arrowStart: null,
    arrowHover: null,
    isDraggingArrow: false,
    hoverCell: null,
    step: 0,
    playing: false,
    fps: 8,
    rafId: null,
    lastFrameTime: 0,
    gridGeom: null,
    scopeGeom: null,
  };

  const els = {
    presetSelect: document.getElementById("preset-select"),
    artifactSelect: document.getElementById("artifact-select"),
    scenarioSelect: document.getElementById("scenario-select"),
    btnRandomWord: document.getElementById("btn-random-word"),
    provenanceBanner: document.getElementById("provenance-banner"),
    provenanceBadge: document.getElementById("provenance-badge"),
    modifiedBadge: document.getElementById("modified-badge"),
    circuitTitle: document.getElementById("circuit-title"),
    circuitDesc: document.getElementById("circuit-desc"),
    toolDisable: document.getElementById("tool-disable"),
    toolArrow: document.getElementById("tool-arrow"),
    btnToggleControl: document.getElementById("btn-toggle-control"),
    btnResetCircuit: document.getElementById("btn-reset-circuit"),
    pendingBadge: document.getElementById("pending-badge"),
    btnResimulate: document.getElementById("btn-resimulate"),
    gridCanvas: document.getElementById("grid-canvas"),
    hoverReadout: document.getElementById("hover-readout"),
    stepCounter: document.getElementById("step-counter"),
    btnPlay: document.getElementById("btn-play"),
    btnPrev: document.getElementById("btn-prev"),
    btnNext: document.getElementById("btn-next"),
    btnResetTime: document.getElementById("btn-reset-time"),
    speedSlider: document.getElementById("speed-slider"),
    speedLabel: document.getElementById("speed-label"),
    statActiveNow: document.getElementById("stat-active-now"),
    statCollisionsNow: document.getElementById("stat-collisions-now"),
    statEdges: document.getElementById("stat-edges"),
    statDisabled: document.getElementById("stat-disabled"),
    collisionsList: document.getElementById("collisions-list"),
    outputPulses: document.getElementById("output-pulses"),
    statusBanner: document.getElementById("status-banner"),
    scopeCanvas: document.getElementById("scope-canvas"),
    scopeSummary: document.getElementById("scope-summary"),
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

  function formatProvenanceLabel(code) {
    if (code === "PRESET_WZORCOWY") return "PRESET WZORCOWY";
    if (code === "PRESET_EKSPLORACYJNY") return "PRESET EKSPLORACYJNY";
    if (code === "ARTEFAKT_EKSPERYMENTU") return "ARTEFAKT EKSPERYMENTU";
    return String(code || "NIEZNANE").replace(/_/g, " ");
  }

  function updateProvenanceUI() {
    els.provenanceBadge.textContent = formatProvenanceLabel(state.provenance);
    els.provenanceBanner.classList.remove("prov-wzorcowy", "prov-eksploracyjny", "prov-artefakt");
    if (state.provenance === "PRESET_EKSPLORACYJNY") {
      els.provenanceBanner.classList.add("prov-eksploracyjny");
    } else if (state.provenance === "ARTEFAKT_EKSPERYMENTU") {
      els.provenanceBanner.classList.add("prov-artefakt");
    } else {
      els.provenanceBanner.classList.add("prov-wzorcowy");
    }

    els.modifiedBadge.classList.toggle("hidden", !state.modified);
    els.pendingBadge.classList.toggle("hidden", !state.pendingResim);
    els.circuitTitle.textContent = state.sourceTitle;
    els.circuitDesc.textContent = state.sourceDesc;

    if (state.controlCell) {
      const [cx, cy] = state.controlCell;
      const isOff = isDisabled(cx, cy);
      els.btnToggleControl.disabled = false;
      els.btnToggleControl.textContent = isOff
        ? `Włącz pole kontrolne (${cx},${cy})`
        : `Wyłącz pole kontrolne (${cx},${cy})`;
    } else {
      els.btnToggleControl.disabled = true;
      els.btnToggleControl.textContent = "Brak pola kontrolnego";
    }
  }

  function isDisabled(x, y) {
    if (!state.circuit) return false;
    return state.circuit.disabled.some((c) => c[0] === x && c[1] === y);
  }

  function toggleDisabled(x, y) {
    if (!state.circuit) return;
    const idx = state.circuit.disabled.findIndex((c) => c[0] === x && c[1] === y);
    if (idx >= 0) {
      state.circuit.disabled.splice(idx, 1);
    } else {
      state.circuit.disabled.push([x, y]);
    }
    state.modified = true;
    state.pendingResim = true;
    updateProvenanceUI();
    updateTelemetry();
    drawGrid();
  }

  function toggleEdge(u, v) {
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
    state.pendingResim = true;
    updateProvenanceUI();
    updateTelemetry();
    drawGrid();
    return true;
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
      state.pendingResim = false;
      if (state.step >= data.steps) state.step = 0;
      updateProvenanceUI();
      updateTelemetry();
      drawGrid();
      drawScope();
    } catch (err) {
      showStatus(`Błąd komunikacji z serwerem: ${err.message}`);
    }
  }

  function setTool(tool) {
    state.tool = tool;
    state.arrowStart = null;
    state.arrowHover = null;
    state.isDraggingArrow = false;
    els.toolDisable.classList.toggle("active", tool === "disable");
    els.toolArrow.classList.toggle("active", tool === "arrow");
    drawGrid();
  }

  function setStep(nextStep) {
    const maxStep = state.simulation ? state.simulation.steps - 1 : STEPS - 1;
    state.step = Math.max(0, Math.min(maxStep, nextStep));
    updateTelemetry();
    drawGrid();
    drawScope();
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

  function updateTelemetry() {
    const total = state.simulation ? state.simulation.steps : STEPS;
    els.stepCounter.textContent = `t = ${state.step} / ${total - 1}`;

    if (state.circuit) {
      els.statEdges.textContent = String(state.circuit.edges.length);
      els.statDisabled.textContent = String(state.circuit.disabled.length);
    }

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
    if (outNames.length > 0) {
      const lines = outNames.map((name) => {
        const stepsList = pulseMap[name];
        return `${name} [${stepsList.length}]: ${stepsList.length ? stepsList.join(", ") : "brak impulsów"}`;
      });
      els.outputPulses.textContent = lines.join("\n");
    } else {
      els.outputPulses.textContent = "Brak zdefiniowanych czujników";
    }

    const stats = state.simulation.stats;
    const firstCol = stats.first_collision_step !== null ? `pierwsza kolizja t=${stats.first_collision_step}` : "brak kolizji";
    els.scopeSummary.textContent = `aktywacje=${stats.total_active_events} • kolizje=${stats.total_collision_events} (${firstCol})`;
  }

  function populateScenarios(preset) {
    els.scenarioSelect.innerHTML = "";
    const names = Object.keys(preset.scenarios || {});
    names.forEach((name) => {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      els.scenarioSelect.appendChild(opt);
    });
  }

  async function selectPreset(presetId) {
    const preset = state.presets.find((p) => p.id === presetId);
    if (!preset) return;
    setPlaying(false);
    state.activePreset = preset;
    state.baseCircuit = deepClone(preset.circuit);
    state.circuit = deepClone(preset.circuit);
    state.provenance = preset.provenance;
    state.sourceTitle = preset.name;
    state.sourceDesc = preset.description;
    state.controlCell = preset.control_cell ? [...preset.control_cell] : null;
    state.modified = false;
    state.pendingResim = false;
    state.step = 0;
    state.arrowStart = null;
    els.artifactSelect.value = "";

    populateScenarios(preset);
    const firstScenario = Object.keys(preset.scenarios)[0];
    if (firstScenario) {
      els.scenarioSelect.value = firstScenario;
      state.inputs = deepClone(preset.scenarios[firstScenario]);
    } else {
      state.inputs = {};
    }

    updateProvenanceUI();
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
      if (!data.circuit) {
        showStatus(
          `Artefakt "${filename}" nie zawiera zapisu układu (jest to plik metryk/benchmarku). Wybierz preset lub zapisany ślad.`
        );
        els.artifactSelect.value = "";
        return;
      }
      state.activePreset = null;
      state.baseCircuit = deepClone(data.circuit);
      state.circuit = deepClone(data.circuit);
      state.inputs = deepClone(data.inputs || {});
      state.provenance = "ARTEFAKT_EKSPERYMENTU";
      state.sourceTitle = data.name || filename;
      state.sourceDesc = data.description || `Zapisany ślad z artifacts/${filename}`;
      state.controlCell = data.control_cell || null;
      state.modified = false;
      state.pendingResim = false;
      state.step = 0;
      els.scenarioSelect.innerHTML = "<option value=''>Ślad z artefaktu</option>";
      updateProvenanceUI();
      await runSimulation();
    } catch (err) {
      showStatus(`Błąd odczytu artefaktu: ${err.message}`);
    }
  }

  function applyRandomWord12() {
    if (!state.circuit) return;
    const portNames = Object.keys(state.circuit.inputs);
    if (portNames.length === 0) return;
    const primary = portNames.includes("A") ? "A" : portNames[0];
    const word = 1 + Math.floor(Math.random() * 4095);
    const seq = new Array(STEPS).fill(0);
    for (let i = 0; i < 12; i++) {
      seq[i] = (word >> i) & 1;
    }
    const nextInputs = {};
    portNames.forEach((p) => {
      nextInputs[p] = p === primary ? seq : new Array(STEPS).fill(0);
    });
    state.inputs = nextInputs;
    state.step = 0;
    runSimulation();
  }

  function drawArrow(ctx, x1, y1, x2, y2, color, lineWidth, headSize) {
    const angle = Math.atan2(y2 - y1, x2 - x1);
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.lineCap = "round";

    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - headSize * Math.cos(angle - Math.PI / 6), y2 - headSize * Math.sin(angle - Math.PI / 6));
    ctx.lineTo(x2 - headSize * Math.cos(angle + Math.PI / 6), y2 - headSize * Math.sin(angle + Math.PI / 6));
    ctx.closePath();
    ctx.fill();
  }

  function drawGrid() {
    const canvas = els.gridCanvas;
    if (!state.circuit) return;

    const w = state.circuit.width;
    const h = state.circuit.height;
    const parentWidth = Math.max(320, canvas.parentElement.clientWidth - 2);
    const padLeft = 30;
    const padTop = 24;
    const padRight = 14;
    const padBottom = 14;
    const cell = Math.max(20, Math.min(44, Math.floor((parentWidth - padLeft - padRight) / w)));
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
    ctx.clearRect(0, 0, cssWidth, cssHeight);

    ctx.fillStyle = "#080d15";
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    const activeSet = new Set();
    const collisionSet = new Set();
    if (state.simulation) {
      (state.simulation.active_frames[state.step] || []).forEach(([x, y]) => activeSet.add(coordKey(x, y)));
      (state.simulation.collision_frames[state.step] || []).forEach(([x, y]) => collisionSet.add(coordKey(x, y)));
    }
    const disabledSet = new Set(state.circuit.disabled.map(([x, y]) => coordKey(x, y)));

    // Axis coordinates
    ctx.fillStyle = "#64748b";
    ctx.font = `11px ${getComputedStyle(document.body).getPropertyValue("--mono")}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (let x = 0; x < w; x++) {
      ctx.fillText(String(x), padLeft + x * cell + cell / 2, padTop / 2);
    }
    ctx.textAlign = "right";
    for (let y = 0; y < h; y++) {
      ctx.fillText(String(y), padLeft - 7, padTop + y * cell + cell / 2);
    }

    // Cells background + active/collision states
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const px = padLeft + x * cell;
        const py = padTop + y * cell;
        const key = coordKey(x, y);

        ctx.fillStyle = (x + y) % 2 === 0 ? "#0e1726" : "#101b2c";
        ctx.fillRect(px + 1, py + 1, cell - 2, cell - 2);

        if (activeSet.has(key)) {
          ctx.fillStyle = "rgba(34, 211, 238, 0.32)";
          ctx.fillRect(px + 2, py + 2, cell - 4, cell - 4);

          const cx = px + cell / 2;
          const cy = py + cell / 2;
          const grad = ctx.createRadialGradient(cx, cy, 2, cx, cy, cell * 0.48);
          grad.addColorStop(0, "#ecfeff");
          grad.addColorStop(0.45, "#22d3ee");
          grad.addColorStop(1, "rgba(34, 211, 238, 0.05)");
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(cx, cy, cell * 0.42, 0, Math.PI * 2);
          ctx.fill();
        }

        if (collisionSet.has(key)) {
          const cx = px + cell / 2;
          const cy = py + cell / 2;
          ctx.fillStyle = "rgba(244, 63, 94, 0.28)";
          ctx.fillRect(px + 2, py + 2, cell - 4, cell - 4);
          ctx.strokeStyle = "#f43f5e";
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          ctx.arc(cx, cy, cell * 0.39, 0, Math.PI * 2);
          ctx.stroke();

          ctx.strokeStyle = "#fda4af";
          ctx.lineWidth = 1.6;
          const r = cell * 0.24;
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
          ctx.strokeStyle = "rgba(245, 158, 11, 0.65)";
          ctx.lineWidth = 1.4;
          ctx.strokeRect(px + 3, py + 3, cell - 6, cell - 6);
          ctx.restore();
        }

        if (disabledSet.has(key)) {
          const cx = px + cell / 2;
          const cy = py + cell / 2;
          ctx.strokeStyle = "#f59e0b";
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.arc(cx, cy, cell * 0.37, 0, Math.PI * 2);
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(cx - cell * 0.24, cy + cell * 0.24);
          ctx.lineTo(cx + cell * 0.24, cy - cell * 0.24);
          ctx.stroke();
        }

        ctx.strokeStyle = "#1a2840";
        ctx.lineWidth = 1;
        ctx.strokeRect(px + 0.5, py + 0.5, cell, cell);
      }
    }

    // Directed edges (detect bidirectional pairs to offset cleanly)
    const edgeSet = new Set(state.circuit.edges.map(([u, v]) => edgeKey(u, v)));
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
      const lateral = hasReverse ? cell * 0.14 : 0;
      const marginStart = cell * 0.22;
      const marginEnd = cell * 0.25;

      const sx = ux + (dx / len) * marginStart + nx * lateral;
      const sy = uy + (dy / len) * marginStart + ny * lateral;
      const ex = vx - (dx / len) * marginEnd + nx * lateral;
      const ey = vy - (dy / len) * marginEnd + ny * lateral;

      const uActive = activeSet.has(coordKey(u[0], u[1]));
      const color = uActive ? "#67e8f9" : "#64748b";
      drawArrow(ctx, sx, sy, ex, ey, color, uActive ? 2.2 : 1.5, Math.max(5.5, cell * 0.2));
    }

    // Input & Output port badges
    const drawPortBadge = (pos, label, bg, border) => {
      const px = padLeft + pos[0] * cell;
      const py = padTop + pos[1] * cell;
      ctx.fillStyle = bg;
      ctx.strokeStyle = border;
      ctx.lineWidth = 1.6;
      ctx.strokeRect(px + 2, py + 2, cell - 4, cell - 4);

      const badgeW = Math.max(16, label.length * 6.5 + 6);
      ctx.fillRect(px + 2, py + 2, Math.min(cell - 4, badgeW), 12);
      ctx.fillStyle = "#06101b";
      ctx.font = `700 9px ${getComputedStyle(document.body).getPropertyValue("--mono")}`;
      ctx.textAlign = "left";
      ctx.textBaseline = "top";
      ctx.fillText(label, px + 4, py + 3);
    };

    Object.entries(state.circuit.inputs || {}).forEach(([name, pos]) => {
      drawPortBadge(pos, name, "#34d399", "#10b981");
    });
    Object.entries(state.circuit.outputs || {}).forEach(([name, pos]) => {
      drawPortBadge(pos, name, "#60a5fa", "#3b82f6");
    });

    // Arrow editing highlight
    if (state.tool === "arrow" && state.arrowStart) {
      const [sx, sy] = state.arrowStart;
      ctx.strokeStyle = "#fde047";
      ctx.lineWidth = 2.5;
      ctx.strokeRect(padLeft + sx * cell + 2, padTop + sy * cell + 2, cell - 4, cell - 4);

      if (state.arrowHover) {
        const [hx, hy] = state.arrowHover;
        if (Math.abs(hx - sx) + Math.abs(hy - sy) === 1) {
          drawArrow(
            ctx,
            padLeft + sx * cell + cell / 2,
            padTop + sy * cell + cell / 2,
            padLeft + hx * cell + cell / 2,
            padTop + hy * cell + cell / 2,
            "#fde047",
            2.4,
            8
          );
        }
      }
    }

    // Hover cursor
    if (state.hoverCell) {
      const [hx, hy] = state.hoverCell;
      ctx.strokeStyle = "rgba(255, 255, 255, 0.45)";
      ctx.lineWidth = 1.5;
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
    if (!state.simulation) return;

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
    ctx.fillStyle = "#080d15";
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    const monoFont = getComputedStyle(document.body).getPropertyValue("--mono");

    // Subtle 12-step vertical cadence bands + tick labels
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

    // Channel rows
    channels.forEach((ch, rowIdx) => {
      const yTop = headerH + rowIdx * rowH;
      const yBase = yTop + rowH - 7;
      const spikeH = rowH - 14;

      ctx.strokeStyle = "#1e293b";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, yTop + 0.5);
      ctx.lineTo(cssWidth, yTop + 0.5);
      ctx.stroke();

      ctx.fillStyle = ch.kind === "input" ? "#d1fae5" : "#cffafe";
      ctx.font = `700 11px ${monoFont}`;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      const tag = ch.kind === "input" ? `IN  ${ch.name}` : `OUT ${ch.name}`;
      ctx.fillText(tag, 10, yTop + rowH / 2);

      // Baseline
      ctx.strokeStyle = "#26364e";
      ctx.beginPath();
      ctx.moveTo(labelW, yBase + 0.5);
      ctx.lineTo(labelW + plotW, yBase + 0.5);
      ctx.stroke();

      // Spikes
      ctx.fillStyle = ch.color;
      for (let t = 0; t < steps; t++) {
        if (ch.data[t]) {
          const x = labelW + t * stepW;
          const barW = Math.max(2, stepW * 0.72);
          ctx.fillRect(x + (stepW - barW) / 2, yBase - spikeH, barW, spikeH);
        }
      }
    });

    // Collision markers along top timeline
    ctx.fillStyle = "#f43f5e";
    for (let t = 0; t < steps; t++) {
      if ((state.simulation.collision_frames[t] || []).length > 0) {
        const x = labelW + t * stepW + stepW / 2;
        ctx.beginPath();
        ctx.arc(x, headerH - 3, 2.5, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // Active playhead vertical cursor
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
    els.presetSelect.addEventListener("change", () => {
      selectPreset(els.presetSelect.value);
    });

    els.artifactSelect.addEventListener("change", () => {
      if (els.artifactSelect.value) {
        selectArtifact(els.artifactSelect.value);
      }
    });

    els.scenarioSelect.addEventListener("change", () => {
      if (!state.activePreset) return;
      const scenario = state.activePreset.scenarios[els.scenarioSelect.value];
      if (!scenario) return;
      state.inputs = deepClone(scenario);
      state.step = 0;
      runSimulation();
    });

    els.btnRandomWord.addEventListener("click", applyRandomWord12);
    els.toolDisable.addEventListener("click", () => setTool("disable"));
    els.toolArrow.addEventListener("click", () => setTool("arrow"));

    els.btnToggleControl.addEventListener("click", () => {
      if (!state.controlCell) return;
      toggleDisabled(state.controlCell[0], state.controlCell[1]);
      runSimulation();
    });

    els.btnResetCircuit.addEventListener("click", () => {
      if (!state.baseCircuit) return;
      state.circuit = deepClone(state.baseCircuit);
      state.modified = false;
      state.pendingResim = false;
      state.arrowStart = null;
      updateProvenanceUI();
      runSimulation();
    });

    els.btnResimulate.addEventListener("click", runSimulation);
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

    // Grid canvas mouse interaction
    els.gridCanvas.addEventListener("mousedown", (evt) => {
      const cell = cellFromMouseEvent(evt);
      if (!cell) return;
      if (state.tool === "disable") {
        toggleDisabled(cell[0], cell[1]);
        return;
      }
      if (state.tool === "arrow") {
        if (state.arrowStart && Math.abs(cell[0] - state.arrowStart[0]) + Math.abs(cell[1] - state.arrowStart[1]) === 1) {
          toggleEdge(state.arrowStart, cell);
          state.arrowStart = null;
          state.arrowHover = null;
          state.isDraggingArrow = false;
          drawGrid();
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
        const off = isDisabled(x, y) ? " [disabled]" : "";
        els.hoverReadout.textContent = `Pole (${x}, ${y})${off}`;
      } else {
        els.hoverReadout.textContent = "Najedź na pole lub użyj narzędzia edycji.";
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
          toggleEdge(state.arrowStart, cell);
          state.arrowStart = null;
          state.arrowHover = null;
        }
      }
      drawGrid();
    });

    els.gridCanvas.addEventListener("mouseleave", () => {
      state.hoverCell = null;
      if (state.isDraggingArrow) {
        state.isDraggingArrow = false;
      }
      drawGrid();
    });

    els.scopeCanvas.addEventListener("click", handleScopeClick);

    window.addEventListener("resize", () => {
      drawGrid();
      drawScope();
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
    try {
      const [presetsResp, artifactsResp] = await Promise.all([
        fetch("/api/presets"),
        fetch("/api/artifacts"),
      ]);
      const presetsData = await presetsResp.json();
      const artifactsData = await artifactsResp.json();

      state.presets = presetsData.presets || [];
      state.artifacts = artifactsData.artifacts || [];

      els.presetSelect.innerHTML = "";
      state.presets.forEach((preset) => {
        const opt = document.createElement("option");
        opt.value = preset.id;
        opt.textContent = `${preset.name} [${formatProvenanceLabel(preset.provenance)}]`;
        els.presetSelect.appendChild(opt);
      });

      els.artifactSelect.innerHTML = "";
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent = state.artifacts.length
        ? "— wybierz zapisany plik —"
        : "— brak plików w artifacts/ —";
      els.artifactSelect.appendChild(emptyOpt);

      state.artifacts.forEach((art) => {
        const opt = document.createElement("option");
        opt.value = art.filename;
        const suffix = art.loadable ? "[ślad]" : `[${art.kind}]`;
        opt.textContent = `${art.filename} ${suffix}`;
        els.artifactSelect.appendChild(opt);
      });

      if (state.presets.length > 0) {
        await selectPreset(state.presets[0].id);
      }
    } catch (err) {
      showStatus(`Błąd inicjalizacji wizualizatora: ${err.message}`);
    }
  }

  init();
})();
