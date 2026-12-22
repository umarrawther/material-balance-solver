"""Degree-of-freedom analysis, the way it's done in CHE 100.

For a subsystem (one unit, or the whole process boundary):
    DOF = (number of unknowns) - (number of independent equations)
"Independent" is the rank of that subsystem's equation matrix: an equation
that's a combination of others (like the total balance when every species
balance is already written) adds no information, and the rank sees that.

    DOF > 0   underspecified: not enough information
    DOF = 0   can be solved on its own
    DOF < 0   overspecified: some information is redundant or contradicts itself

Solving order: start with any subsystem whose DOF is 0, treat what it solves
as known, recount the others, and repeat. When a recycle loop means nothing
has DOF 0 on its own, the rest has to be solved simultaneously, which is
exactly what the linear algebra does anyway.
"""

from dataclasses import dataclass

import numpy as np

from .equations import Equation, EquationSystem

RANK_TOL = 1e-9


@dataclass
class Subsystem:
    name: str
    variables: set[int]
    equations: list[Equation]


@dataclass
class DofRow:
    name: str
    unknowns: int
    balances: int
    other_equations: int      # splitter restrictions + specs
    independent: int          # rank: equations that actually add information
    dof: int


@dataclass
class SolveStep:
    subsystem: str
    solves: list[str]         # variable labels found at this step


def generic_point(system: EquationSystem, seed: int = 7) -> np.ndarray:
    """A random point to measure ranks at, so 'a * n' terms don't accidentally vanish."""
    rng = np.random.default_rng(seed)
    x = np.empty(system.size)
    for i, v in enumerate(system.variables):
        x[i] = rng.uniform(0.2, 0.8) if v.kind == "a" else rng.uniform(1.0, 2.0)
    return x


def _rank(system: EquationSystem, eqs: list[Equation], cols: list[int], x: np.ndarray) -> int:
    if not eqs or not cols:
        return 0
    J = np.zeros((len(eqs), system.size))
    for k, eq in enumerate(eqs):
        for v, c in eq.linear.items():
            J[k, v] += c
        for c, a, b in eq.bilinear:
            J[k, a] += c * x[b]
            J[k, b] += c * x[a]
    sub = J[:, cols]
    return int(np.linalg.matrix_rank(sub, tol=RANK_TOL * max(1.0, np.abs(sub).max())))


def subsystems(system: EquationSystem) -> list[Subsystem]:
    p = system.process
    specs = [e for e in system.equations if e.kind == "spec"]
    result = []
    for u in p.units:
        vars_u = set()
        for s in p.inlets(u.name) + p.outlets(u.name):
            vars_u |= set(system.stream_vars(s.name))
        vars_u |= {system.index[("xi", r.name)] for r in p.reactions_in(u.name)}
        vars_u |= {i for i, v in enumerate(system.variables) if v.kind == "a"
                   and p.stream(v.stream).source == u.name}
        own = [e for e in system.equations if e.kind in ("balance", "splitter") and e.unit == u.name]
        own += [e for e in specs if e.variables() <= vars_u]
        result.append(Subsystem(u.name, vars_u, own))

    # Overall: add up every unit's balance for each species. Internal streams
    # leave one unit and enter another, so they cancel and only the streams
    # crossing the process boundary (plus reaction extents) remain.
    if len(p.units) > 1:
        vars_o = set()
        for s in p.external_streams():
            vars_o |= set(system.stream_vars(s.name))
        vars_o |= {system.index[("xi", r.name)] for r in p.reactions}
        overall = []
        for sp in p.species:
            total = Equation(f"Overall: {sp} balance", "balance", species=sp)
            for e in system.equations:
                if e.kind == "balance" and e.species == sp:
                    for v, c in e.linear.items():
                        total.add(v, c)
            if total.linear:
                overall.append(total)
        overall += [e for e in specs if e.variables() <= vars_o]
        result.insert(0, Subsystem("Overall", vars_o, overall))
    return result


def dof_table(system: EquationSystem) -> list[DofRow]:
    x = generic_point(system)
    rows = []
    for sub in subsystems(system):
        cols = sorted(sub.variables)
        balances = sum(e.kind == "balance" for e in sub.equations)
        independent = _rank(system, sub.equations, cols, x)
        rows.append(DofRow(sub.name, len(cols), balances, len(sub.equations) - balances,
                           independent, len(cols) - independent))
    return rows


def process_dof(system: EquationSystem) -> int:
    """DOF of the whole flowchart: unknowns minus independent equations."""
    x = generic_point(system)
    return system.size - _rank(system, system.equations, list(range(system.size)), x)


def solving_order(system: EquationSystem) -> tuple[list[SolveStep], bool]:
    """The hand-calculation order. Returns (steps, whether the rest must be solved simultaneously)."""
    x = generic_point(system)
    subs = subsystems(system)
    all_specs = [e for e in system.equations if e.kind == "spec"]
    known: set[int] = set()
    steps: list[SolveStep] = []
    while len(known) < system.size:
        progressed = False
        for sub in subs:
            unknown = sorted(sub.variables - known)
            if not unknown:
                continue
            # Equations usable now: this subsystem's, plus specs linking it to things already known.
            usable = list(sub.equations) + [e for e in all_specs if e not in sub.equations
                                             and e.variables() <= sub.variables | known]
            usable = [e for e in usable if e.variables() & set(unknown)]
            if _rank(system, usable, unknown, x) == len(unknown):
                steps.append(SolveStep(sub.name, [system.variables[i].label for i in unknown]))
                known |= set(unknown)
                progressed = True
                break
        if not progressed:
            remaining = [system.variables[i].label for i in range(system.size) if i not in known]
            if remaining:
                steps.append(SolveStep("Simultaneous (recycle loop)", remaining))
            return steps, True
    return steps, False
