"""Turning a Process into equations.

Unknowns (the vector x):
    n[s,i]   flow of species i in stream s        (one per species a stream can carry)
    xi[r]    extent of reaction r                 (one per reaction)
    a[s]     split fraction of splitter outlet s  (all outlets but the last of each splitter)

Equations, each written as  sum(c_j * x_j) + sum(c * x_a * x_b) = rhs:
    balance     for each unit and species:  in - out + sum(nu * xi) = 0
    splitter    each outlet (but the last) has the inlet's composition:
                n[out,i] - a[out] * n[in,i] = 0       (the only non-linear kind)
    spec        one per given piece of information (see model.Spec)

Because almost everything is linear, x usually comes from one linear solve,
A x = b. The "a * n" terms are only there when a split fraction isn't given.
"""

from dataclasses import dataclass, field

import numpy as np

from .model import Process, Spec


@dataclass
class Variable:
    kind: str            # "n", "xi" or "a"
    stream: str | None = None
    species: str | None = None
    reaction: str | None = None

    @property
    def label(self) -> str:
        if self.kind == "n":
            return f"n[{self.stream},{self.species}]"
        if self.kind == "xi":
            return f"xi[{self.reaction}]"
        return f"a[{self.stream}]"


@dataclass
class Equation:
    label: str
    kind: str                       # "balance", "splitter" or "spec"
    unit: str | None = None         # the unit a balance or splitter equation belongs to
    species: str | None = None
    linear: dict[int, float] = field(default_factory=dict)
    bilinear: list[tuple[float, int, int]] = field(default_factory=list)
    rhs: float = 0.0

    def variables(self) -> set[int]:
        vs = set(self.linear)
        for _, a, b in self.bilinear:
            vs |= {a, b}
        return vs

    def add(self, var: int, coef: float) -> None:
        self.linear[var] = self.linear.get(var, 0.0) + coef
        if abs(self.linear[var]) < 1e-15:
            del self.linear[var]


class EquationSystem:
    def __init__(self, process: Process):
        errors = process.validate()
        if errors:
            raise ValueError("The process has problems:\n  " + "\n  ".join(errors))
        self.process = process
        self.variables: list[Variable] = []
        self.index: dict[tuple, int] = {}
        self.equations: list[Equation] = []
        self._make_variables()
        self._make_balances()
        self._make_splitter_equations()
        for spec in process.specs:
            self.equations.append(self._spec_equation(spec))

    # ----- variables -----
    def _var(self, key: tuple, variable: Variable) -> int:
        self.index[key] = len(self.variables)
        self.variables.append(variable)
        return self.index[key]

    def _make_variables(self) -> None:
        p = self.process
        for s in p.streams:
            for sp in p.species_in(s):
                self._var(("n", s.name, sp), Variable("n", stream=s.name, species=sp))
        for r in p.reactions:
            self._var(("xi", r.name), Variable("xi", reaction=r.name))
        for u in p.units:
            if u.kind == "splitter":
                for out in p.outlets(u.name)[:-1]:
                    self._var(("a", out.name), Variable("a", stream=out.name))

    def n(self, stream: str, species: str) -> int | None:
        return self.index.get(("n", stream, species))

    def stream_vars(self, stream: str) -> list[int]:
        return [self.index[("n", stream, sp)] for sp in self.process.species_in(self.process.stream(stream))]

    @property
    def size(self) -> int:
        return len(self.variables)

    # ----- equations -----
    def _make_balances(self) -> None:
        p = self.process
        for u in p.units:
            reactions = p.reactions_in(u.name)
            present = set()
            for s in p.inlets(u.name) + p.outlets(u.name):
                present |= set(p.species_in(s))
            for r in reactions:
                present |= set(r.stoich)
            for sp in p.species:
                if sp not in present:
                    continue
                eq = Equation(f"{u.name}: {sp} balance", "balance", unit=u.name, species=sp)
                for s in p.inlets(u.name):
                    if (v := self.n(s.name, sp)) is not None:
                        eq.add(v, 1.0)
                for s in p.outlets(u.name):
                    if (v := self.n(s.name, sp)) is not None:
                        eq.add(v, -1.0)
                for r in reactions:
                    if sp in r.stoich:
                        eq.add(self.index[("xi", r.name)], r.stoich[sp])
                self.equations.append(eq)

    def _make_splitter_equations(self) -> None:
        p = self.process
        for u in p.units:
            if u.kind != "splitter":
                continue
            inlet = p.inlets(u.name)[0]
            for out in p.outlets(u.name)[:-1]:
                a = self.index[("a", out.name)]
                for sp in p.species_in(inlet):
                    eq = Equation(f"{u.name}: {out.name} has the feed's {sp} fraction", "splitter",
                                  unit=u.name, species=sp)
                    eq.add(self.n(out.name, sp), 1.0)
                    eq.bilinear.append((-1.0, a, self.n(inlet.name, sp)))
                    self.equations.append(eq)

    def _flow_terms(self, stream: str, species: str | None) -> dict[int, float]:
        """The variables (with coefficient 1) that make up a stream's species flow, or its total."""
        if species is None:
            return {v: 1.0 for v in self.stream_vars(stream)}
        v = self.n(stream, species)
        if v is None:
            raise ValueError(f"{species} can't be in stream {stream} (it isn't in that stream's species list)")
        return {v: 1.0}

    def _spec_equation(self, spec: Spec) -> Equation:
        p = self.process
        eq = Equation(spec.describe(p.flow_unit), "spec")
        k = spec.kind
        if k == "total_flow":
            eq.linear = self._flow_terms(spec.stream, None)
            eq.rhs = spec.value
        elif k == "component_flow":
            eq.linear = self._flow_terms(spec.stream, spec.species)
            eq.rhs = spec.value
        elif k == "fraction":
            # n[s,i] = x * total[s]   ->   n[s,i] - x * sum_j n[s,j] = 0   (linear)
            for v in self.stream_vars(spec.stream):
                eq.add(v, -spec.value)
            eq.add(self._flow_terms(spec.stream, spec.species).popitem()[0], 1.0)
        elif k == "ratio":
            for v, c in self._flow_terms(spec.stream, spec.species).items():
                eq.add(v, c)
            for v, c in self._flow_terms(spec.stream2, spec.species2).items():
                eq.add(v, -spec.value * c)
        elif k == "split_fraction":
            src = p.stream(spec.stream).source
            outlets = p.outlets(src)
            if spec.stream != outlets[-1].name:
                eq.add(self.index[("a", spec.stream)], 1.0)
                eq.rhs = spec.value
            else:
                # The last outlet has no variable of its own: its fraction is
                # 1 - (sum of the others), so it's a total-flow ratio instead.
                inlet = p.inlets(src)[0].name
                for v, c in self._flow_terms(spec.stream, None).items():
                    eq.add(v, c)
                for v, c in self._flow_terms(inlet, None).items():
                    eq.add(v, -spec.value * c)
        elif k == "conversion":
            # Amount consumed = -nu * xi = X * (amount entering the reactor)
            r = next(r for r in p.reactions if r.name == spec.reaction)
            nu = r.stoich.get(spec.species)
            if nu is None or nu >= 0:
                raise ValueError(f"Conversion spec: {spec.species} isn't consumed by {r.name}")
            eq.add(self.index[("xi", r.name)], -nu)
            for s in p.inlets(r.unit):
                if (v := self.n(s.name, spec.species)) is not None:
                    eq.add(v, -spec.value)
        elif k == "extent":
            eq.add(self.index[("xi", spec.reaction)], 1.0)
            eq.rhs = spec.value
        return eq

    # ----- evaluating -----
    def residual(self, x: np.ndarray, rows: list[int] | None = None) -> np.ndarray:
        eqs = self.equations if rows is None else [self.equations[i] for i in rows]
        out = np.empty(len(eqs))
        for k, eq in enumerate(eqs):
            val = sum(c * x[v] for v, c in eq.linear.items())
            val += sum(c * x[a] * x[b] for c, a, b in eq.bilinear)
            out[k] = val - eq.rhs
        return out

    def jacobian(self, x: np.ndarray, rows: list[int] | None = None) -> np.ndarray:
        eqs = self.equations if rows is None else [self.equations[i] for i in rows]
        J = np.zeros((len(eqs), self.size))
        for k, eq in enumerate(eqs):
            for v, c in eq.linear.items():
                J[k, v] += c
            for c, a, b in eq.bilinear:
                J[k, a] += c * x[b]
                J[k, b] += c * x[a]
        return J

    def is_linear(self) -> bool:
        return not any(eq.bilinear for eq in self.equations)
