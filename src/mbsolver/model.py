"""How a process is described: species, units, streams, reactions and specifications.

This is the same information you'd put on a CHE 100 flowchart:
  - species:   the chemicals (e.g. benzene, toluene)
  - units:     the boxes (mixer, splitter, separator, reactor)
  - streams:   the arrows, each going from one unit (or the outside) to another
  - reactions: stoichiometry, attached to a reactor unit
  - specs:     everything the problem tells you (flows, fractions, recoveries,
               split fractions, conversions)

Nothing in this file does maths; equations.py turns a Process into equations.
"""

from dataclasses import dataclass, field

UNIT_KINDS = ("mixer", "splitter", "separator", "reactor", "general")
SPEC_KINDS = ("total_flow", "component_flow", "fraction", "ratio", "split_fraction", "conversion", "extent")


@dataclass
class Stream:
    name: str
    source: str | None = None     # unit it leaves; None = comes in from outside the process
    dest: str | None = None       # unit it enters; None = leaves the process
    species: list[str] | None = None  # species that can be in it; None = all of them


@dataclass
class Unit:
    name: str
    kind: str = "general"


@dataclass
class Reaction:
    name: str
    unit: str
    stoich: dict[str, float]      # stoichiometric coefficients; negative = consumed


@dataclass
class Spec:
    """One piece of given information. Build these with the helper functions below."""
    kind: str
    value: float
    stream: str | None = None
    species: str | None = None
    stream2: str | None = None
    species2: str | None = None
    reaction: str | None = None

    def describe(self, flow_unit: str = "") -> str:
        u = f" {flow_unit}" if flow_unit else ""
        if self.kind == "total_flow":
            return f"{self.stream} total flow = {self.value:g}{u}"
        if self.kind == "component_flow":
            return f"{self.species} flow in {self.stream} = {self.value:g}{u}"
        if self.kind == "fraction":
            return f"fraction of {self.species} in {self.stream} = {self.value:g}"
        if self.kind == "ratio":
            a = f"{self.species} in {self.stream}" if self.species else f"{self.stream}"
            b = f"{self.species2} in {self.stream2}" if self.species2 else f"{self.stream2}"
            return f"{a} = {self.value:g} x {b}"
        if self.kind == "split_fraction":
            return f"{self.stream} gets {self.value:g} of its splitter's feed"
        if self.kind == "conversion":
            return f"{self.value:g} of the {self.species} fed is converted by {self.reaction}"
        if self.kind == "extent":
            return f"extent of {self.reaction} = {self.value:g}{u}"
        return f"{self.kind} = {self.value:g}"


# Helper constructors, so specs read like the problem statement.
def total_flow(stream, value):
    return Spec("total_flow", value, stream=stream)


def component_flow(stream, species, value):
    return Spec("component_flow", value, stream=stream, species=species)


def fraction(stream, species, value):
    return Spec("fraction", value, stream=stream, species=species)


def ratio(stream, species, stream2, species2, value):
    """flow(stream, species) = value * flow(stream2, species2). species None = total flow.

    Covers recoveries ("90% of the benzene fed leaves in the distillate"),
    reflux ratios and feed ratios.
    """
    return Spec("ratio", value, stream=stream, species=species, stream2=stream2, species2=species2)


def split_fraction(stream, value):
    """This splitter outlet gets `value` of the splitter's feed (e.g. a purge fraction)."""
    return Spec("split_fraction", value, stream=stream)


def conversion(reaction, species, value):
    """`value` (0-1) of the `species` entering the reactor is consumed by `reaction`."""
    return Spec("conversion", value, species=species, reaction=reaction)


def extent(reaction, value):
    return Spec("extent", value, reaction=reaction)


@dataclass
class Process:
    species: list[str]
    units: list[Unit]
    streams: list[Stream]
    reactions: list[Reaction] = field(default_factory=list)
    specs: list[Spec] = field(default_factory=list)
    flow_unit: str = "mol/h"
    name: str = "Process"

    # ----- lookups -----
    def unit(self, name: str) -> Unit:
        return next(u for u in self.units if u.name == name)

    def stream(self, name: str) -> Stream:
        return next(s for s in self.streams if s.name == name)

    def species_in(self, stream: Stream) -> list[str]:
        return list(stream.species) if stream.species else list(self.species)

    def inlets(self, unit: str) -> list[Stream]:
        return [s for s in self.streams if s.dest == unit]

    def outlets(self, unit: str) -> list[Stream]:
        return [s for s in self.streams if s.source == unit]

    def reactions_in(self, unit: str) -> list[Reaction]:
        return [r for r in self.reactions if r.unit == unit]

    def external_streams(self) -> list[Stream]:
        return [s for s in self.streams if s.source is None or s.dest is None]

    # ----- checks -----
    def validate(self) -> list[str]:
        """Problems that would make the flowchart meaningless. Empty list = fine."""
        errors = []
        unit_names = [u.name for u in self.units]
        stream_names = [s.name for s in self.streams]
        reaction_names = [r.name for r in self.reactions]
        for names, what in ((unit_names, "unit"), (stream_names, "stream"), (reaction_names, "reaction")):
            dupes = {n for n in names if names.count(n) > 1}
            if dupes:
                errors.append(f"Duplicate {what} name(s): {', '.join(sorted(dupes))}")
        if len(set(self.species)) != len(self.species):
            errors.append("Duplicate species names")
        for u in self.units:
            if u.kind not in UNIT_KINDS:
                errors.append(f"Unit {u.name}: unknown kind '{u.kind}'")
        for s in self.streams:
            for end in (s.source, s.dest):
                if end is not None and end not in unit_names:
                    errors.append(f"Stream {s.name} connects to unknown unit '{end}'")
            if s.source is None and s.dest is None:
                errors.append(f"Stream {s.name} isn't connected to any unit")
            for sp in s.species or []:
                if sp not in self.species:
                    errors.append(f"Stream {s.name} lists unknown species '{sp}'")
        for u in self.units:
            if u.kind == "splitter":
                ins, outs = self.inlets(u.name), self.outlets(u.name)
                if len(ins) != 1 or len(outs) < 2:
                    errors.append(f"Splitter {u.name} needs exactly 1 inlet and at least 2 outlets")
                elif any(set(self.species_in(o)) != set(self.species_in(ins[0])) for o in outs):
                    errors.append(f"Splitter {u.name}: outlets must carry the same species as the inlet")
        for r in self.reactions:
            if r.unit not in unit_names:
                errors.append(f"Reaction {r.name} is in unknown unit '{r.unit}'")
            for sp in r.stoich:
                if sp not in self.species:
                    errors.append(f"Reaction {r.name} uses unknown species '{sp}'")
        for sp in self.specs:
            if sp.kind not in SPEC_KINDS:
                errors.append(f"Unknown spec kind '{sp.kind}'")
                continue
            for st in (sp.stream, sp.stream2):
                if st is not None and st not in stream_names:
                    errors.append(f"Spec '{sp.describe()}' uses unknown stream '{st}'")
            if sp.reaction is not None and sp.reaction not in reaction_names:
                errors.append(f"Spec '{sp.describe()}' uses unknown reaction '{sp.reaction}'")
            if sp.kind in ("fraction", "split_fraction", "conversion") and not 0 <= sp.value <= 1:
                errors.append(f"Spec '{sp.describe()}' must be between 0 and 1")
            if sp.kind == "split_fraction" and sp.stream in stream_names:
                src = self.stream(sp.stream).source
                if src is None or self.unit(src).kind != "splitter":
                    errors.append(f"Split fraction for {sp.stream}: it doesn't leave a splitter")
        return errors
