// Material Balance Solver: the page.
//
// One object, `state.process`, holds the whole flowchart in the same shape as
// the Python Process (species, units, streams, reactions, specs). Every edit
// changes that object and then redraws: the editor tables, the flowchart and
// (after Solve) the results are all drawn from it. Keeping a single source of
// truth is what stops the tables and the diagram from disagreeing.

import { makeBackend } from "./backend.js?v=2";

const UNIT_KINDS = ["mixer", "splitter", "separator", "reactor", "general"];
const SPEC_FIELDS = {          // which inputs each kind of specification needs
  total_flow: ["stream"],
  component_flow: ["stream", "species"],
  fraction: ["stream", "species"],
  ratio: ["stream", "species", "stream2", "species2"],
  split_fraction: ["stream"],
  conversion: ["reaction", "species"],
  extent: ["reaction"],
};
const SPEC_LABELS = {
  total_flow: "Total flow", component_flow: "Component flow", fraction: "Fraction",
  ratio: "Ratio (a = value × b)", split_fraction: "Split fraction", conversion: "Conversion", extent: "Extent",
};
const OUTSIDE = "";

const backend = makeBackend();
const $ = (id) => document.getElementById(id);
const state = {
  process: blankProcess(),
  result: null,
  layout: "auto",
  positions: {},   // unit name -> {x, y} for manual layout
};
let cy = null;

function blankProcess() {
  return { name: "New process", flow_unit: "mol/h", species: [], units: [], streams: [], reactions: [], specs: [] };
}

function setStatus(text, isError = false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", isError);
}

// ---------- small DOM helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "on") for (const [ev, fn] of Object.entries(v)) node.addEventListener(ev, fn);
    else if (k === "class") node.className = v;
    else if (v !== undefined && v !== null) node.setAttribute(k, v);
  }
  for (const c of children.flat()) node.append(c instanceof Node ? c : document.createTextNode(c ?? ""));
  return node;
}

function input(value, onChange, attrs = {}) {
  const node = el("input", { type: "text", ...attrs });
  node.value = value ?? "";
  node.addEventListener("change", () => onChange(node.value.trim()));
  return node;
}

function select(options, value, onChange, attrs = {}) {
  // options: array of [value, label]
  const node = el("select", attrs);
  for (const [v, label] of options) {
    const opt = el("option", { value: v }, label);
    if (v === (value ?? "")) opt.selected = true;
    node.append(opt);
  }
  node.addEventListener("change", () => onChange(node.value));
  return node;
}

function removeButton(onClick) {
  return el("button", { class: "remove", type: "button", title: "Remove", "aria-label": "Remove", on: { click: onClick } }, "✕");
}

// ---------- editing ----------

function changed({ structure = false } = {}) {
  state.result = null;          // results no longer match the inputs
  renderEditor();
  renderResults();
  if (structure) renderFlowchart(); else updateEdgeLabels();
}

function renderEditor() {
  const p = state.process;
  $("proc-name").value = p.name;
  $("proc-unit").value = p.flow_unit;
  $("species-input").value = p.species.join(", ");

  const unitOpts = [[OUTSIDE, "outside"], ...p.units.map((u) => [u.name, u.name])];
  const streamOpts = [["", "—"], ...p.streams.map((s) => [s.name, s.name])];
  const speciesOpts = (blankLabel) => [["", blankLabel], ...p.species.map((s) => [s, s])];
  const reactionOpts = [["", "—"], ...p.reactions.map((r) => [r.name, r.name])];

  // Units
  $("units-count").textContent = `(${p.units.length})`;
  $("units-table").replaceChildren(
    el("tr", {}, el("th", {}, "Name"), el("th", {}, "Kind"), el("th")),
    ...p.units.map((u, i) => el("tr", {},
      el("td", {}, input(u.name, (v) => renameUnit(u.name, v), { "aria-label": "Unit name" })),
      el("td", {}, select(UNIT_KINDS.map((k) => [k, k]), u.kind, (v) => { u.kind = v; changed({ structure: true }); })),
      el("td", { class: "narrow" }, removeButton(() => { p.units.splice(i, 1); changed({ structure: true }); })),
    )),
  );

  // Streams
  $("streams-count").textContent = `(${p.streams.length})`;
  $("streams-table").replaceChildren(
    el("tr", {}, el("th", {}, "Name"), el("th", {}, "From"), el("th", {}, "To"), el("th", {}, "Species"), el("th")),
    ...p.streams.map((s, i) => el("tr", {},
      el("td", {}, input(s.name, (v) => renameStream(s.name, v), { "aria-label": "Stream name" })),
      el("td", {}, select(unitOpts, s.source ?? "", (v) => { s.source = v || null; changed({ structure: true }); })),
      el("td", {}, select(unitOpts, s.dest ?? "", (v) => { s.dest = v || null; changed({ structure: true }); })),
      el("td", {}, input((s.species || []).join(", "), (v) => {
        s.species = v ? v.split(",").map((x) => x.trim()).filter(Boolean) : null; changed();
      }, { placeholder: "all" })),
      el("td", { class: "narrow" }, removeButton(() => { p.streams.splice(i, 1); changed({ structure: true }); })),
    )),
  );

  // Reactions
  $("reactions-count").textContent = `(${p.reactions.length})`;
  $("reactions-table").replaceChildren(
    el("tr", {}, el("th", {}, "Name"), el("th", {}, "Unit"), el("th", {}, "Stoichiometry"), el("th")),
    ...p.reactions.map((r, i) => el("tr", {},
      el("td", {}, input(r.name, (v) => { r.name = v; changed(); })),
      el("td", {}, select(p.units.map((u) => [u.name, u.name]), r.unit, (v) => { r.unit = v; changed(); })),
      el("td", {}, input(Object.entries(r.stoich).map(([k, v]) => `${k}:${v}`).join(", "), (v) => {
        r.stoich = parseStoich(v); changed();
      }, { placeholder: "A:-1, B:1" })),
      el("td", { class: "narrow" }, removeButton(() => { p.reactions.splice(i, 1); changed(); })),
    )),
  );

  // Specifications: show only the inputs that kind needs
  $("specs-count").textContent = `(${p.specs.length})`;
  $("specs-table").replaceChildren(...p.specs.map((s, i) => {
    const fields = SPEC_FIELDS[s.kind] || [];
    const cells = [select(Object.entries(SPEC_LABELS), s.kind, (v) => {
      s.kind = v;
      for (const f of ["stream", "species", "stream2", "species2", "reaction"]) {
        if (!SPEC_FIELDS[v].includes(f)) delete s[f];
      }
      changed();
    }, { "aria-label": "Specification kind" })];
    for (const f of fields) {
      const opts = f.startsWith("stream") ? streamOpts : f === "reaction" ? reactionOpts
        : speciesOpts(s.kind === "ratio" ? "total" : "—");
      cells.push(select(opts, s[f] ?? "", (v) => { if (v) s[f] = v; else delete s[f]; changed(); }, { "aria-label": f }));
    }
    cells.push(input(String(s.value ?? ""), (v) => { s.value = Number(v); changed(); },
      { "aria-label": "Value", size: 6, inputmode: "decimal" }));
    return el("tr", {}, el("td", { colspan: 5 }, el("div", { class: "row" }, ...cells)),
      el("td", { class: "narrow" }, removeButton(() => { p.specs.splice(i, 1); changed(); })));
  }));
}

function parseStoich(text) {
  const out = {};
  for (const part of text.split(",")) {
    const [k, v] = part.split(":").map((x) => x && x.trim());
    if (k && v && !Number.isNaN(Number(v))) out[k] = Number(v);
  }
  return out;
}

function renameUnit(oldName, newName) {
  if (!newName || newName === oldName) return renderEditor();
  const p = state.process;
  p.units.find((u) => u.name === oldName).name = newName;
  for (const s of p.streams) {
    if (s.source === oldName) s.source = newName;
    if (s.dest === oldName) s.dest = newName;
  }
  for (const r of p.reactions) if (r.unit === oldName) r.unit = newName;
  if (state.positions[oldName]) { state.positions[newName] = state.positions[oldName]; delete state.positions[oldName]; }
  changed({ structure: true });
}

function renameStream(oldName, newName) {
  if (!newName || newName === oldName) return renderEditor();
  const p = state.process;
  p.streams.find((s) => s.name === oldName).name = newName;
  for (const sp of p.specs) {
    if (sp.stream === oldName) sp.stream = newName;
    if (sp.stream2 === oldName) sp.stream2 = newName;
  }
  changed({ structure: true });
}

function uniqueName(prefix, existing) {
  let i = existing.length + 1;
  while (existing.includes(`${prefix}${i}`)) i += 1;
  return `${prefix}${i}`;
}

function addItem(kind) {
  const p = state.process;
  if (kind === "unit") p.units.push({ name: uniqueName("U", p.units.map((u) => u.name)), kind: "separator" });
  if (kind === "stream") p.streams.push({ name: uniqueName("S", p.streams.map((s) => s.name)), source: null, dest: p.units[0]?.name ?? null, species: null });
  if (kind === "reaction") p.reactions.push({ name: uniqueName("R", p.reactions.map((r) => r.name)), unit: p.units[0]?.name ?? "", stoich: {} });
  if (kind === "spec") p.specs.push({ kind: "total_flow", value: 0, stream: p.streams[0]?.name });
  changed({ structure: kind !== "spec" && kind !== "reaction" });
}

// ---------- flowchart ----------

const KIND_STYLE = {
  mixer: { shape: "ellipse", color: "#0e7490" },
  splitter: { shape: "diamond", color: "#7c3aed" },
  separator: { shape: "round-rectangle", color: "#2563eb" },
  reactor: { shape: "round-hexagon", color: "#c2410c" },
  general: { shape: "round-rectangle", color: "#475569" },
};

function graphElements() {
  // Units are nodes. A feed or product stream needs something at its open end,
  // so each one gets a small invisible "terminal" node.
  const p = state.process;
  const nodes = p.units.map((u) => ({
    data: { id: `u:${u.name}`, label: u.name, kind: u.kind, ...KIND_STYLE[u.kind] || KIND_STYLE.general },
    position: state.positions[u.name] ? { ...state.positions[u.name] } : undefined,
  }));
  const edges = [];
  const unitIds = new Set(p.units.map((u) => u.name));
  for (const s of p.streams) {
    let source = s.source && unitIds.has(s.source) ? `u:${s.source}` : null;
    let target = s.dest && unitIds.has(s.dest) ? `u:${s.dest}` : null;
    if (!source && !target) continue;
    if (!source) { source = `t:in:${s.name}`; nodes.push({ data: { id: source, terminal: true } }); }
    if (!target) { target = `t:out:${s.name}`; nodes.push({ data: { id: target, terminal: true } }); }
    edges.push({ data: { id: `s:${s.name}`, source, target, label: s.name } });
  }
  return [...nodes, ...edges];
}

function renderFlowchart() {
  const elements = graphElements();
  if (!cy) {
    cy = cytoscape({
      container: $("flowchart"),
      elements,
      wheelSensitivity: 0.2,
      style: [
        { selector: "node[label]", style: {
          label: "data(label)", "text-valign": "center", "text-halign": "center", color: "#fff",
          "font-size": 12, "font-weight": 600, shape: "data(shape)", "background-color": "data(color)",
          width: 92, height: 46, "text-wrap": "wrap", "text-max-width": 84 } },
        { selector: "node[?terminal]", style: { width: 6, height: 6, "background-opacity": 0, label: "" } },
        { selector: "edge", style: {
          width: 2, "line-color": "#94a3b8", "target-arrow-color": "#94a3b8", "target-arrow-shape": "triangle",
          "curve-style": "bezier", label: "data(label)", "font-size": 11, color: "#64748b",
          "text-background-color": "#ffffff", "text-background-opacity": 0.85, "text-background-padding": 2,
          "text-wrap": "wrap" } },
        { selector: "edge.solved", style: { "line-color": "#16a34a", "target-arrow-color": "#16a34a" } },
      ],
    });
    window.cy = cy;  // handy in the browser console, and used by the browser tests
    cy.on("dragfree", "node[label]", (ev) => {
      // Dragging a unit switches to manual mode and remembers where it was put.
      const name = ev.target.data("label");
      state.positions[name] = { ...ev.target.position() };
      if (state.layout !== "manual") setLayout("manual", false);
      savePositions();
    });
  } else {
    cy.elements().remove();
    cy.add(elements);
  }
  const allPlaced = state.process.units.every((u) => state.positions[u.name]);
  if (state.layout === "auto" || !allPlaced) {
    cy.layout({ name: "dagre", rankDir: "LR", nodeSep: 40, rankSep: 90, padding: 20, animate: false }).run();
    if (state.layout === "manual") rememberPositions();
  }
  cy.nodes().grabify();
  cy.fit(undefined, 20);
  updateEdgeLabels();
}

function rememberPositions() {
  cy.nodes("[label]").forEach((n) => { state.positions[n.data("label")] = { ...n.position() }; });
  savePositions();
}

function savePositions() {
  try { localStorage.setItem(`mbsolver:positions:${state.process.name}`, JSON.stringify(state.positions)); } catch { /* storage off */ }
}

function loadPositions() {
  try { return JSON.parse(localStorage.getItem(`mbsolver:positions:${state.process.name}`)) || {}; } catch { return {}; }
}

function setLayout(mode, redraw = true) {
  state.layout = mode;
  $("mode-auto").classList.toggle("on", mode === "auto");
  $("mode-manual").classList.toggle("on", mode === "manual");
  if (mode === "manual" && cy) rememberPositions();
  if (redraw) renderFlowchart();
}

function updateEdgeLabels() {
  if (!cy) return;
  const r = state.result;
  const unit = state.process.flow_unit;
  cy.edges().forEach((e) => {
    const name = e.id().slice(2);
    const sr = r?.ok ? r.streams.find((s) => s.name === name) : null;
    e.data("label", sr ? `${name}\n${fmt(sr.total)} ${unit}` : name);
    e.toggleClass("solved", Boolean(sr));
  });
}

// ---------- results ----------

function fmt(x, digits = 4) {
  // Round to `digits` significant figures, then let Number() drop trailing zeros:
  // 100 -> "100", 0.07500 -> "0.075", 34670.2 -> "34670" (toPrecision alone gives "3.467e+4").
  if (Math.abs(x) < 1e-10) return "0";
  return String(Number(Number(x).toPrecision(digits)));
}

function renderResults() {
  const r = state.result;
  const msg = $("result-message");
  if (!r) {
    msg.className = "message";
    msg.textContent = "Press Solve to run the degree-of-freedom analysis and the balances.";
    $("result-body").hidden = true;
    return;
  }
  const cls = r.status === "solved" ? (r.warnings?.length ? "warn" : "good")
    : r.status === "underspecified" ? "warn" : "bad";
  msg.className = `message ${cls}`;
  msg.textContent = [r.message, ...(r.warnings || [])].join("\n");
  if (r.status === "error") { $("result-body").hidden = true; return; }
  $("result-body").hidden = false;

  // Degree-of-freedom table
  $("dof-table").replaceChildren(
    el("tr", {}, ...["Subsystem", "Unknowns", "Balances", "Other equations", "Independent", "DOF"].map((h) => el("th", {}, h))),
    ...r.dof_table.map((d) => el("tr", {},
      el("td", {}, d.name), el("td", {}, d.unknowns), el("td", {}, d.balances),
      el("td", {}, d.other_equations), el("td", {}, d.independent),
      el("td", { class: d.dof === 0 ? "dof-zero" : d.dof > 0 ? "dof-pos" : "dof-neg" }, d.dof),
    )),
  );

  // Solving order
  $("order-list").replaceChildren(...r.order.map((step) => el("li", {},
    el("strong", {}, step.subsystem), " → ",
    el("span", { class: "vars" }, step.solves.length > 8 ? `${step.solves.slice(0, 8).join(", ")} … (+${step.solves.length - 8})` : step.solves.join(", ")))));

  // Stream table
  $("streams-result").hidden = !r.ok;
  if (r.ok) {
    const species = state.process.species;
    $("stream-table").replaceChildren(
      el("tr", {}, el("th", {}, "Stream"), el("th", {}, "From → To"), el("th", {}, `Total (${r.flow_unit})`),
        ...species.map((s) => el("th", {}, s))),
      ...r.streams.map((s) => el("tr", {},
        el("td", {}, s.name),
        el("td", {}, `${s.source || "outside"} → ${s.dest || "outside"}`),
        el("td", {}, fmt(s.total)),
        ...species.map((sp) => el("td", {}, sp in s.flows
          ? [fmt(s.flows[sp]), el("span", { class: "frac" }, ` (${fmt(100 * s.fractions[sp], 3)}%)`)] : "—")),
      )),
    );
    const extras = [];
    for (const [k, v] of Object.entries(r.extents)) extras.push(el("p", {}, `Extent of ${k}: `, el("strong", {}, `${fmt(v)} ${r.flow_unit}`)));
    for (const [k, v] of Object.entries(r.split_fractions)) extras.push(el("p", {}, `Split fraction to ${k}: `, el("strong", {}, fmt(v))));
    $("extras").replaceChildren(...extras);
  }
}

async function solveNow() {
  $("solve-btn").disabled = true;
  setStatus("Solving…");
  try {
    state.result = await backend.solve(state.process);
    setStatus(state.result.status === "solved" ? `Solved in ${state.result.iterations} Newton step(s).` : "Done.");
  } catch (e) {
    state.result = { status: "error", message: String(e) };
    setStatus("Something went wrong.", true);
  }
  renderResults();
  updateEdgeLabels();
  $("solve-btn").disabled = false;
}

// ---------- loading and saving ----------

function loadProcess(process) {
  state.process = process;
  state.positions = loadPositions();
  state.result = null;
  renderEditor();
  renderResults();
  renderFlowchart();
}

async function download(blob, filename) {
  const a = el("a", { href: URL.createObjectURL(blob), download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function safeFilename(name) {
  return (name || "process").replace(/[^A-Za-z0-9 ._-]/g, "").trim().replace(/\s+/g, "_") || "process";
}

function wireUp() {
  $("proc-name").addEventListener("change", (e) => { state.process.name = e.target.value.trim() || "Process"; changed(); });
  $("proc-unit").addEventListener("change", (e) => { state.process.flow_unit = e.target.value.trim() || "mol/h"; changed(); });
  $("species-input").addEventListener("change", (e) => {
    state.process.species = e.target.value.split(",").map((s) => s.trim()).filter(Boolean);
    changed();
  });
  document.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => addItem(b.dataset.add)));
  $("solve-btn").addEventListener("click", solveNow);
  $("mode-auto").addEventListener("click", () => setLayout("auto"));
  $("mode-manual").addEventListener("click", () => setLayout("manual"));

  $("example-select").addEventListener("change", async (e) => {
    if (!e.target.value) return;
    loadProcess(await backend.example(e.target.value));
    setStatus(`Loaded the "${state.process.name}" example.`);
    e.target.value = "";
  });

  $("excel-input").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setStatus(`Reading ${file.name}…`);
    const out = await backend.readExcel(await file.arrayBuffer());
    if (out.status === "ok") {
      loadProcess(out.process);
      setStatus(`Loaded ${file.name}.`);
    } else {
      state.result = { status: "error", message: `Couldn't load ${file.name}:\n${out.message}` };
      renderResults();
      setStatus("The workbook has problems (see Results).", true);
    }
    e.target.value = "";
  });

  $("template-btn").addEventListener("click", async () => download(await backend.template(null), "process_template.xlsx"));
  $("export-btn").addEventListener("click", async () =>
    download(await backend.template(state.process), `${safeFilename(state.process.name)}.xlsx`));
}

async function main() {
  wireUp();
  renderEditor();
  renderResults();
  renderFlowchart();
  try {
    await backend.init(setStatus);
    for (const ex of await backend.examples()) $("example-select").append(el("option", { value: ex.id }, ex.name));
    loadProcess(await backend.example("purge"));
    $("solve-btn").disabled = false;
    setStatus("Ready. Edit the process or load an example, then press Solve.");
  } catch (e) {
    setStatus(`Couldn't start the solver: ${e.message}`, true);
  }
}

main();
