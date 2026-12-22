"""Solver tests on problems worked out by hand.

Each test states the problem the way a CHE 100 question would, then checks the
solver's answer, DOF table and solving order against a hand calculation.
"""

import pytest

from mbsolver import (Process, Reaction, Stream, Unit, component_flow, conversion, extent, fraction,
                      ratio, solve, split_fraction, total_flow)


def approx(x, rel=1e-6):
    return pytest.approx(x, rel=rel, abs=1e-9)


# ---------- 1. Single unit, no reaction ----------

def distillation(specs=None):
    """100 mol/h of 50% benzene / 50% toluene is distilled. The distillate is
    95% benzene and holds 90% of the benzene fed. Find the distillate and bottoms."""
    return Process(
        species=["B", "T"],
        units=[Unit("Column", "separator")],
        streams=[Stream("F", None, "Column"), Stream("D", "Column", None), Stream("W", "Column", None)],
        specs=specs if specs is not None else [
            total_flow("F", 100), fraction("F", "B", 0.5), fraction("D", "B", 0.95),
            ratio("D", "B", "F", "B", 0.9),
        ],
    )


def test_distillation_column():
    # By hand: D benzene = 0.9 * 50 = 45, D = 45 / 0.95 = 47.368, D toluene = 2.368,
    # W benzene = 5, W toluene = 50 - 2.368 = 47.632
    r = solve(distillation())
    assert r.ok and r.dof == 0
    D, W = r.stream("D"), r.stream("W")
    assert D.total == approx(45 / 0.95)
    assert D.flows["T"] == approx(45 / 0.95 - 45)
    assert W.flows == {"B": approx(5), "T": approx(50 - (45 / 0.95 - 45))}
    assert W.fractions["B"] == approx(5 / W.total)


def test_dof_table_for_single_unit():
    [row] = solve(distillation()).dof_table
    # 6 unknowns (B and T in F, D, W); 2 balances + 4 specs = 6 independent equations
    assert (row.name, row.unknowns, row.balances, row.other_equations, row.independent, row.dof) == \
           ("Column", 6, 2, 4, 6, 0)


def test_underspecified_says_what_is_missing():
    r = solve(distillation([total_flow("F", 100), fraction("F", "B", 0.5), fraction("D", "B", 0.95)]))
    assert r.status == "underspecified" and r.dof == 1
    assert "1 more piece of information" in r.message
    assert "D" in r.message and "W" in r.message


def test_contradictory_specs_are_caught():
    # Distillate total given as 60 contradicts "95% benzene holding 45 mol/h of benzene" (= 47.37)
    specs = [total_flow("F", 100), fraction("F", "B", 0.5), fraction("D", "B", 0.95),
             ratio("D", "B", "F", "B", 0.9), total_flow("D", 60)]
    r = solve(distillation(specs))
    assert r.status == "inconsistent" and "contradicts" in r.message


def test_redundant_but_consistent_specs_solve_with_a_warning():
    specs = [total_flow("F", 100), fraction("F", "B", 0.5), fraction("D", "B", 0.95),
             ratio("D", "B", "F", "B", 0.9), component_flow("W", "B", 5)]
    r = solve(distillation(specs))
    assert r.ok and r.warnings and "redundant" in r.warnings[0]


# ---------- 2. Several units ----------

def two_units():
    """A mixer then a separator. Feed 1 (60 mol/h, 30% A in B) and feed 2 (40 mol/h pure A)
    mix; the separator's top is 80% A and takes 90% of the A."""
    return Process(
        species=["A", "B"],
        units=[Unit("Mixer", "mixer"), Unit("Sep", "separator")],
        streams=[Stream("F1", None, "Mixer"), Stream("F2", None, "Mixer", species=["A"]),
                 Stream("M", "Mixer", "Sep"), Stream("Top", "Sep", None), Stream("Bot", "Sep", None)],
        specs=[total_flow("F1", 60), fraction("F1", "A", 0.3), total_flow("F2", 40),
               fraction("Top", "A", 0.8), ratio("Top", "A", "M", "A", 0.9)],
    )


def test_two_units_in_series():
    # By hand: A in = 18 + 40 = 58, B in = 42. Top A = 52.2, Top = 65.25, Top B = 13.05.
    r = solve(two_units())
    assert r.ok
    assert r.stream("M").flows == {"A": approx(58), "B": approx(42)}
    assert r.stream("Top").total == approx(52.2 / 0.8)
    assert r.stream("Bot").flows == {"A": approx(5.8), "B": approx(42 - 13.05)}


def test_solving_order_starts_where_dof_is_zero():
    r = solve(two_units())
    # The mixer must go first; after that the separator and the overall balance
    # both have DOF 0, so either is a valid next step.
    assert r.order[0].subsystem == "Mixer" and r.order[1].subsystem in ("Sep", "Overall")
    assert not r.simultaneous
    dof = {row.name: row.dof for row in r.dof_table}
    assert dof["Mixer"] == 0 and dof["Sep"] == 2  # the separator can't go first


# ---------- 3. Reaction with recycle ----------

def recycle_reactor(purge=False):
    """Fresh feed A reacts A -> B with 25% single-pass conversion. A separator sends all
    the B out as product and all unreacted A back to the reactor."""
    species = ["A", "B", "I"] if purge else ["A", "B"]
    streams = [
        Stream("Fresh", None, "Mix", species=["A", "I"] if purge else ["A"]),
        Stream("Feed", "Mix", "Reactor"),
        Stream("Out", "Reactor", "Sep"),
        Stream("Product", "Sep", None, species=["B"]),
    ]
    units = [Unit("Mix", "mixer"), Unit("Reactor", "reactor"), Unit("Sep", "separator")]
    if purge:
        streams += [Stream("Top", "Sep", "Split", species=["A", "I"]),
                    Stream("Purge", "Split", None, species=["A", "I"]),
                    Stream("Recycle", "Split", "Mix", species=["A", "I"])]
        units.append(Unit("Split", "splitter"))
    else:
        streams.append(Stream("Recycle", "Sep", "Mix", species=["A"]))
    specs = [total_flow("Fresh", 100), conversion("rxn", "A", 0.25)]
    if purge:
        specs += [fraction("Fresh", "I", 0.02), fraction("Purge", "I", 0.10)]
    return Process(species=species, units=units, streams=streams,
                   reactions=[Reaction("rxn", "Reactor", {"A": -1, "B": 1})], specs=specs)


def test_recycle_without_purge():
    # By hand: overall all A becomes B, so Product = 100. Reactor: 0.25 * (100 + R) = 100 -> R = 300.
    r = solve(recycle_reactor())
    assert r.ok
    assert r.stream("Product").total == approx(100)
    assert r.stream("Recycle").total == approx(300)
    assert r.extents["rxn"] == approx(100)


def test_recycle_with_purge_and_unknown_split_fraction():
    # Inert I enters at 2%; the purge may be at most 10% I. The purge fraction isn't given,
    # so outlet = a * inlet multiplies two unknowns and Newton's method is needed.
    # By hand: reactor feed A = 320, purge fraction a = 0.075, purge = 20 mol/h (18 A, 2 I),
    # product = 0.25 * 320 = 80 mol/h of B.
    r = solve(recycle_reactor(purge=True))
    assert r.ok and r.iterations > 1
    assert r.stream("Feed").flows["A"] == approx(320)
    assert r.split_fractions["Purge"] == approx(0.075)
    assert r.stream("Purge").flows == {"A": approx(18), "I": approx(2)}
    assert r.stream("Product").total == approx(80)


def test_recycle_loop_needs_a_simultaneous_solve():
    r = solve(recycle_reactor(purge=True))
    assert r.simultaneous or any(s.subsystem == "Overall" for s in r.order)


def test_given_split_fraction_makes_it_linear():
    p = recycle_reactor(purge=True)
    p.specs = [total_flow("Fresh", 100), fraction("Fresh", "I", 0.02), conversion("rxn", "A", 0.25),
               split_fraction("Purge", 0.075)]
    r = solve(p)
    assert r.ok and r.stream("Purge").flows["I"] == approx(2)


# ---------- 4. Reaction with extent ----------

def test_combustion_with_excess_air():
    """100 mol/h CH4 burns completely with 20% excess air (21% O2, 79% N2): CH4 + 2 O2 -> CO2 + 2 H2O."""
    # By hand: O2 needed 200, fed 240, air = 240 / 0.21. Out: CO2 100, H2O 200, O2 40, N2 = 0.79 * air.
    p = Process(
        species=["CH4", "O2", "N2", "CO2", "H2O"],
        units=[Unit("Burner", "reactor")],
        streams=[Stream("Fuel", None, "Burner", species=["CH4"]),
                 Stream("Air", None, "Burner", species=["O2", "N2"]),
                 Stream("Flue", "Burner", None, species=["O2", "N2", "CO2", "H2O"])],
        reactions=[Reaction("comb", "Burner", {"CH4": -1, "O2": -2, "CO2": 1, "H2O": 2})],
        specs=[total_flow("Fuel", 100), fraction("Air", "O2", 0.21), component_flow("Air", "O2", 240),
               extent("comb", 100)],
    )
    r = solve(p)
    assert r.ok
    air = 240 / 0.21
    assert r.stream("Air").total == approx(air)
    assert r.stream("Flue").flows == {"O2": approx(40), "N2": approx(0.79 * air), "CO2": approx(100),
                                      "H2O": approx(200)}


# ---------- 5. Input checking ----------

def test_bad_flowchart_is_rejected_with_reasons():
    p = Process(species=["A"], units=[Unit("U", "mixer")],
                streams=[Stream("S1", None, "Nowhere"), Stream("S2", "U", None)],
                specs=[fraction("S1", "A", 1.5)])
    with pytest.raises(ValueError) as err:
        solve(p)
    assert "unknown unit 'Nowhere'" in str(err.value)
    assert "between 0 and 1" in str(err.value)


def test_species_not_in_stream_is_reported():
    p = distillation([total_flow("F", 100), component_flow("W", "X", 1)])
    with pytest.raises(Exception):
        solve(p)
