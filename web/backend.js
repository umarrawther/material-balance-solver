// Talking to the Python solver.
//
// The page never calls Python directly. It calls one of these two backends,
// which have the same methods:
//   PyodideBackend: runs the real Python package inside the browser (Pyodide
//                   is Python compiled to WebAssembly). Used on the live site.
//   HttpBackend:    sends the same requests to tools/dev_server.py. Used for
//                   development and the browser tests (open the page with ?backend=http).
// Everything goes in and out as JSON shaped like the Python Process, so the
// page works the same either way.

const PYODIDE_VERSION = "0.26.4";
const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
const PY_FILES = ["__init__.py", "model.py", "equations.py", "analysis.py", "solve.py",
                  "excel.py", "examples.py", "api.py"];
const PY_BASE = "../src/mbsolver/";   // the same files the tests run

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error(`Couldn't load ${src}`));
    document.head.appendChild(s);
  });
}

class PyodideBackend {
  async init(onStatus) {
    onStatus("Loading Python (first visit takes a few seconds)…");
    await loadScript(PYODIDE_URL + "pyodide.js");
    this.py = await loadPyodide({ indexURL: PYODIDE_URL });
    onStatus("Loading NumPy and openpyxl…");
    // NumPy ships with Pyodide; openpyxl is pure Python and comes from PyPI via micropip.
    await this.py.loadPackage(["numpy", "micropip"]);
    await this.py.runPythonAsync("import micropip\nawait micropip.install('openpyxl')");
    onStatus("Loading the solver…");
    this.py.FS.mkdirTree("/home/pyodide/mbsolver");
    for (const name of PY_FILES) {
      const res = await fetch(PY_BASE + name);
      if (!res.ok) throw new Error(`Couldn't fetch ${name}`);
      this.py.FS.writeFile(`/home/pyodide/mbsolver/${name}`, await res.text());
    }
    this.api = this.py.pyimport("mbsolver.api");
  }
  async solve(process) { return JSON.parse(this.api.solve_json(JSON.stringify(process))); }
  async examples() { return JSON.parse(this.api.examples_json()); }
  async example(id) { return JSON.parse(this.api.example_json(id)); }
  async readExcel(arrayBuffer) {
    return JSON.parse(this.api.excel_json(new Uint8Array(arrayBuffer)));
  }
  async template(process) {
    const pyBytes = this.api.template_from_json(process ? JSON.stringify(process) : null);
    const data = pyBytes.toJs();   // Python bytes -> JavaScript Uint8Array
    pyBytes.destroy();
    return new Blob([data], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  }
}

class HttpBackend {
  async init(onStatus) { onStatus("Using the development server…"); }
  async post(path, body, raw = false) {
    const res = await fetch(path, { method: "POST", body: raw ? body : JSON.stringify(body) });
    return res;
  }
  async solve(process) { return (await this.post("/api/solve", process)).json(); }
  async examples() { return (await fetch("/api/examples")).json(); }
  async example(id) { return (await fetch(`/api/example?id=${encodeURIComponent(id)}`)).json(); }
  async readExcel(arrayBuffer) { return (await this.post("/api/excel", arrayBuffer, true)).json(); }
  async template(process) { return (await this.post("/api/template", process || {})).blob(); }
}

export function makeBackend() {
  const useHttp = new URLSearchParams(location.search).get("backend") === "http";
  return useHttp ? new HttpBackend() : new PyodideBackend();
}
