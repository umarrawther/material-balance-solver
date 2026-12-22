"""The bridge between the web page and the solver: plain dicts (JSON) in and out.

The page keeps the process as a JavaScript object with the same fields as
model.Process. In the browser it calls these functions through Pyodide; in
development, tools/dev_server.py calls them over HTTP. Either way the page
sees the same JSON, so the interface only has one contract to keep.
"""

import io
import json
from dataclasses import asdict

from .examples import EXAMPLES
from .excel import make_template, read_process
from .model import Process, Reaction, Spec, Stream, Unit
from .solve import solve


def process_from_dict(d: dict) -> Process:
    def opt(v):
        return None if v in (None, "") else v

    return Process(
        name=d.get("name") or "Process",
        flow_unit=d.get("flow_unit") or "mol/h",
        species=[str(s).strip() for s in d.get("species", []) if str(s).strip()],
        units=[Unit(u["name"], u.get("kind", "general")) for u in d.get("units", [])],
        streams=[Stream(s["name"], opt(s.get("source")), opt(s.get("dest")), s.get("species") or None)
                 for s in d.get("streams", [])],
        reactions=[Reaction(r["name"], r["unit"], {k: float(v) for k, v in r.get("stoich", {}).items()})
                   for r in d.get("reactions", [])],
        specs=[Spec(s["kind"], float(s["value"]), opt(s.get("stream")), opt(s.get("species")),
                    opt(s.get("stream2")), opt(s.get("species2")), opt(s.get("reaction")))
               for s in d.get("specs", [])],
    )


def process_to_dict(p: Process) -> dict:
    return {
        "name": p.name, "flow_unit": p.flow_unit, "species": list(p.species),
        "units": [asdict(u) for u in p.units],
        "streams": [asdict(s) for s in p.streams],
        "reactions": [asdict(r) for r in p.reactions],
        "specs": [{k: v for k, v in asdict(s).items() if v is not None} for s in p.specs],
    }


def solve_dict(d: dict) -> dict:
    """Solve and return everything the page shows. Never raises: errors come back as status 'error'."""
    try:
        process = process_from_dict(d)
        result = solve(process)
    except (ValueError, KeyError, TypeError) as e:
        return {"status": "error", "message": str(e)}
    out = asdict(result)
    out["ok"] = result.ok
    out["flow_unit"] = process.flow_unit
    return out


def example_dict(name: str) -> dict:
    return process_to_dict(EXAMPLES[name]())


def examples_list() -> list[dict]:
    return [{"id": k, "name": f().name} for k, f in EXAMPLES.items()]


def excel_bytes_to_dict(data: bytes) -> dict:
    try:
        return {"status": "ok", "process": process_to_dict(read_process(io.BytesIO(data)))}
    except Exception as e:  # any problem reading the file goes back to the page as a message
        return {"status": "error", "message": str(e)}


def template_bytes(process: dict | None = None) -> bytes:
    """An .xlsx template, filled in with `process` if given."""
    buf = io.BytesIO()
    make_template(buf, process_from_dict(process) if process else None)
    return buf.getvalue()


# JSON-string versions, which are the simplest thing to pass through Pyodide.
def solve_json(text: str) -> str:
    return json.dumps(solve_dict(json.loads(text)))


def example_json(name: str) -> str:
    return json.dumps(example_dict(name))


def examples_json() -> str:
    return json.dumps(examples_list())


def excel_json(data) -> str:
    """Read an uploaded workbook. `data` is bytes, or (in Pyodide) a JavaScript Uint8Array."""
    if hasattr(data, "to_bytes"):  # Pyodide passes JavaScript typed arrays as JsProxy objects
        data = data.to_bytes()
    return json.dumps(excel_bytes_to_dict(bytes(data)))


def template_from_json(text: str | None = None) -> bytes:
    return template_bytes(json.loads(text) if text else None)
