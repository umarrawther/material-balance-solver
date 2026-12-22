"""Solving the balances and reporting the result.

Method: Newton's method on F(x) = 0, where F are the equations from
equations.py. Each step solves the linear system  J dx = -F  with NumPy
(J is the Jacobian: how each equation changes with each unknown). For an
all-linear process J is just the matrix A of A x = b, so the first step lands
exactly on the answer. With an unknown split fraction it takes a few steps.

Before solving, the DOF is checked:
    DOF > 0  -> "underspecified", and which streams can't be determined
    DOF = 0  -> solve
    more equations than independent ones -> also check they agree
                (redundant is fine; contradictory is reported)
"""

from dataclasses import dataclass, field

import numpy as np

from .analysis import DofRow, SolveStep, dof_table, generic_point, process_dof, solving_order
from .equations import EquationSystem
from .model import Process

MAX_ITER = 60
TOL = 1e-9


@dataclass
class StreamResult:
    name: str
    source: str | None
    dest: str | None
    total: float
    flows: dict[str, float]
    fractions: dict[str, float]


@dataclass
class Result:
    status: str                       # "solved", "underspecified", "inconsistent", "no_convergence"
    dof: int
    message: str
    dof_table: list[DofRow]
    order: list[SolveStep]
    simultaneous: bool
    streams: list[StreamResult] = field(default_factory=list)
    extents: dict[str, float] = field(default_factory=dict)
    split_fractions: dict[str, float] = field(default_factory=dict)
    iterations: int = 0
    warnings: list[str] = field(default_factory=list)
    undetermined: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "solved"

    def stream(self, name: str) -> StreamResult:
        return next(s for s in self.streams if s.name == name)


def _newton(system: EquationSystem) -> tuple[np.ndarray, int, float]:
    x = np.ones(system.size)
    for i, v in enumerate(system.variables):
        if v.kind == "a":
            x[i] = 0.5
        elif v.kind == "xi":
            x[i] = 0.0
    scale = max(1.0, max((abs(e.rhs) for e in system.equations), default=1.0))
    for it in range(1, MAX_ITER + 1):
        F = system.residual(x)
        J = system.jacobian(x)
        dx, *_ = np.linalg.lstsq(J, -F, rcond=None)
        # Damping: take smaller steps if a full one makes things worse.
        step, best = 1.0, np.linalg.norm(F)
        while step > 1e-4:
            trial = x + step * dx
            if np.linalg.norm(system.residual(trial)) < best or step == 1.0 and best < TOL * scale:
                break
            step /= 2
        x = x + step * dx
        norm = np.linalg.norm(system.residual(x))
        if norm < TOL * scale and np.linalg.norm(step * dx) < 1e-7 * max(1.0, np.abs(x).max()):
            return x, it, norm
    return x, MAX_ITER, float(np.linalg.norm(system.residual(x)))


def _undetermined(system: EquationSystem) -> list[str]:
    """Unknowns the equations can't pin down: they move along the matrix's null space."""
    J = system.jacobian(generic_point(system))
    _, s, vt = np.linalg.svd(J)
    rank = int((s > 1e-9 * max(1.0, s.max() if s.size else 1.0)).sum())
    null = vt[rank:]
    if null.size == 0:
        return []
    weight = np.abs(null).max(axis=0)
    return [system.variables[i].label for i in np.where(weight > 1e-6)[0]]


def _stream_table(system: EquationSystem, x: np.ndarray) -> list[StreamResult]:
    p = system.process
    out = []
    for s in p.streams:
        flows = {sp: float(x[system.n(s.name, sp)]) for sp in p.species_in(s)}
        total = sum(flows.values())
        fractions = {sp: (f / total if abs(total) > 1e-12 else 0.0) for sp, f in flows.items()}
        out.append(StreamResult(s.name, s.source, s.dest, total, flows, fractions))
    return out


def solve(process: Process) -> Result:
    system = EquationSystem(process)
    table = dof_table(system)
    order, simultaneous = solving_order(system)
    dof = process_dof(system)

    if dof > 0:
        missing = _undetermined(system)
        streams = sorted({v.split("[")[1].split(",")[0].rstrip("]") for v in missing if v.startswith("n[")})
        return Result("underspecified", dof,
                      f"Underspecified: {dof} more piece{'s' if dof != 1 else ''} of information needed. "
                      f"Streams that can't be determined yet: {', '.join(streams) or 'none'}.",
                      table, order, simultaneous, undetermined=missing)

    x, iterations, norm = _newton(system)
    scale = max(1.0, max((abs(e.rhs) for e in system.equations), default=1.0))
    redundant = len(system.equations) - (system.size - dof)
    if norm > 1e-6 * scale:
        status = "inconsistent" if redundant > 0 else "no_convergence"
        msg = ("Overspecified: some of the given information contradicts the rest "
               f"({redundant} equation{'s' if redundant != 1 else ''} more than needed)."
               if status == "inconsistent" else "The solver didn't converge. Check the split fractions and specs.")
        return Result(status, dof, msg, table, order, simultaneous, iterations=iterations)

    result = Result("solved", dof, "Solved.", table, order, simultaneous,
                    streams=_stream_table(system, x), iterations=iterations)
    for i, v in enumerate(system.variables):
        if v.kind == "xi":
            result.extents[v.reaction] = float(x[i])
        elif v.kind == "a":
            result.split_fractions[v.stream] = float(x[i])
    if redundant > 0:
        verb = "are" if redundant != 1 else "is"
        result.warnings.append(f"{redundant} piece{'s' if redundant != 1 else ''} of information "
                               f"{verb} redundant (consistent with the rest).")
    negative = [f"{s.name} ({sp})" for s in result.streams for sp, f in s.flows.items() if f < -1e-9]
    if negative:
        result.warnings.append("Negative flows, which aren't physical: " + ", ".join(negative)
                               + ". Check the specs.")
    return result
