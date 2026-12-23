"""The solver against CHE 100 practice problems.

Each test sets up one problem from the CHE 100 practice set (single unit through
recycle, purge and combustion, including the course's own lecture examples and
Quiz 9), gives the solver only what the problem states, and compares with the
answer key, which was worked out and checked independently.

How problem wording becomes specs:
  "92% of the benzene is recovered in the overhead"  ratio(D, B, F, B, 0.92)
  "20% excess air" (propane, 5 O2 per C3H8)          ratio(Air, O2, Fuel, C3H8, 1.2 * 5)
  "overall conversion 90%"                           ratio(Product, C3H8, Fresh, C3H8, 0.10)
  "same water:sugar ratio in both mill products"     ratio(Bagasse, W, Bagasse, S, 0.662 / 0.198)
  "the condenser removes all the methanol"           the gas stream simply can't carry methanol
Atomic balances (coal, fuel by wt%): the atoms are species and each burns in its own reaction.
"""

import pytest

from mbsolver import (Process, Reaction, Stream, Unit, component_flow, conversion, fraction, ratio, solve,
                      split_fraction, total_flow)

REL = 5e-3  # answer key values are rounded to 3-4 significant figures


def build(species, units, streams, reactions=(), specs=(), name="CHE 100"):
    return Process(
        name=name, species=species,
        units=[Unit(n, k) for n, k in units],
        streams=[Stream(n, s, d, sp) for n, s, d, sp in streams],
        reactions=[Reaction(n, u, st) for n, u, st in reactions],
        specs=list(specs),
    )


def solved(p):
    r = solve(p)
    assert r.ok, r.message
    assert r.dof == 0
    return r


def check(actual, expected, rel=REL):
    assert actual == pytest.approx(expected, rel=rel)


def dry(stream, water="H2O"):
    """Total on a dry basis, and a function for dry-basis mole fractions."""
    total = stream.total - stream.flows.get(water, 0.0)
    return total, lambda sp: stream.flows[sp] / total


# ---------------------------------------------------------------- Level 1: single unit

def test_p1_mixing_methanol_solutions():
    r = solved(build(["M", "W"], [("Mix", "mixer")],
                     [("S1", None, "Mix", None), ("S2", None, "Mix", None), ("S3", "Mix", None, None)],
                     specs=[total_flow("S1", 150), fraction("S1", "M", 0.40), fraction("S2", "M", 0.70),
                            fraction("S3", "M", 0.60)]))
    check(r.stream("S2").total, 300)
    check(r.stream("S3").total, 450)


def test_p2_column_with_recovery():
    r = solved(build(["B", "T"], [("Col", "separator")],
                     [("F", None, "Col", None), ("D", "Col", None, None), ("W", "Col", None, None)],
                     specs=[total_flow("F", 1000), fraction("F", "B", 0.45), fraction("D", "B", 0.95),
                            ratio("D", "B", "F", "B", 0.92)]))
    check(r.stream("D").total, 435.79)
    check(r.stream("W").total, 564.21)
    check(r.stream("W").fractions["B"], 0.0638)


def test_p3_drying_wet_solids():
    r = solved(build(["S", "W"], [("Dryer", "separator")],
                     [("Wet", None, "Dryer", None), ("Dried", "Dryer", None, None), ("Vapour", "Dryer", None, ["W"])],
                     specs=[total_flow("Wet", 1000), fraction("Wet", "W", 0.30), fraction("Dried", "W", 0.05)]))
    check(r.stream("Dried").total, 736.84)
    check(r.stream("Vapour").total, 263.16)


def test_p15_juice_evaporator_volume_units():
    m1 = 2000 * 1.04  # L/h x SG -> kg/h (volumes don't balance, so convert first)
    r = solved(build(["S", "W"], [("Evap", "separator")],
                     [("Juice", None, "Evap", None), ("Conc", "Evap", None, None), ("Steam", "Evap", None, ["W"])],
                     specs=[total_flow("Juice", m1), fraction("Juice", "S", 0.12), fraction("Conc", "S", 0.45)]))
    check(r.stream("Steam").total, 1525.3)
    check(r.stream("Conc").total, 554.67)
    check(r.stream("Conc").total / 1.18, 470.1)


# ---------------------------------------------------------------- Level 2: several units

def test_p4_two_columns_in_series():
    r = solved(build(["A", "B", "C"], [("Col1", "separator"), ("Col2", "separator")],
                     [("F", None, "Col1", None), ("D1", "Col1", None, ["A", "B"]), ("B1", "Col1", "Col2", None),
                      ("D2", "Col2", None, None), ("W2", "Col2", None, ["B", "C"])],
                     specs=[total_flow("F", 100), fraction("F", "A", 0.30), fraction("F", "B", 0.45),
                            fraction("D1", "A", 0.95), ratio("D1", "A", "F", "A", 0.98),
                            ratio("D2", "B", "B1", "B", 0.90), fraction("D2", "C", 0.04)]))
    check(r.stream("D1").total, 30.947)
    check(r.stream("B1").total, 69.053)
    check(r.stream("D2").total, 41.362)
    check(r.stream("W2").total, 27.691)
    check(r.stream("W2").fractions["C"], 0.8431)
    assert r.order[0].subsystem == "Col1"  # the column with the recovery spec goes first


def test_p5_evaporator_crystallizer_with_recycle():
    r = solved(build(["K", "W"], [("Mix", "mixer"), ("Evap", "separator"), ("Cryst", "separator")],
                     [("Fresh", None, "Mix", None), ("M", "Mix", "Evap", None), ("Water", "Evap", None, ["W"]),
                      ("E", "Evap", "Cryst", None), ("Cake", "Cryst", None, None), ("R", "Cryst", "Mix", None)],
                     specs=[total_flow("Fresh", 5000), fraction("Fresh", "K", 0.25), fraction("E", "K", 0.55),
                            fraction("Cake", "K", 0.95), ratio("R", "K", "R", "W", 0.6)]))
    check(r.stream("Water").total, 3684.2)
    check(r.stream("Cake").total, 1315.8)
    check(r.stream("R").total, 3007.5)


def sugar_plant(filter_ratio=False):
    """Course lecture example: mill, screen filter, evaporator, crystallizer."""
    specs = [fraction("Cane", "S", 0.15), fraction("Cane", "W", 0.25), fraction("Syrup", "S", 0.198),
             fraction("Syrup", "P", 0.14), fraction("Bagasse", "P", 0.80),
             ratio("Bagasse", "W", "Bagasse", "S", 0.662 / 0.198),   # same water:sugar ratio as the syrup
             fraction("Clear", "W", 0.77), fraction("Solids", "P", 0.95),
             fraction("Heavy", "S", 0.40), total_flow("Sugar", 1000)]
    if filter_ratio:
        specs.append(ratio("Solids", "W", "Solids", "S", 0.77 / 0.23))  # same ratio in both filter products
    return build(
        ["S", "W", "P"],
        [("Mill", "separator"), ("Filter", "separator"), ("Evap", "separator"), ("Cryst", "separator")],
        [("Cane", None, "Mill", None), ("HotWater", None, "Mill", ["W"]), ("Bagasse", "Mill", None, None),
         ("Syrup", "Mill", "Filter", None), ("Solids", "Filter", None, None), ("Clear", "Filter", "Evap", ["S", "W"]),
         ("Vap", "Evap", None, ["W"]), ("Heavy", "Evap", "Cryst", ["S", "W"]), ("Water", "Cryst", None, ["W"]),
         ("Sugar", "Cryst", None, ["S"])],
        specs=specs)


def test_e1_sugar_manufacture_prof_example():
    r = solved(sugar_plant())
    check(r.stream("Heavy").total, 2500)
    check(r.stream("Clear").total, 4348, rel=1e-3)
    check(r.stream("Syrup").total, 5100, rel=1e-3)
    check(r.stream("Bagasse").fractions["S"], 0.046, rel=1e-2)
    check(r.stream("Cane").total, 8387, rel=2e-3)
    check(r.stream("HotWater").total, 2110, rel=1e-2)
    assert r.order[0].subsystem == "Cryst"  # the course's route: crystallizer first


def test_e1_filter_ratio_conflicts_by_rounding():
    # The syrup's water:sugar ratio (0.662/0.198 = 3.343) and the clear syrup's (0.77/0.23 = 3.348)
    # agree only to rounding. Also stating "same ratio in both filter products" therefore adds a
    # slightly contradictory equation, and the solver says so instead of quietly averaging.
    r = solve(sugar_plant(filter_ratio=True))
    assert r.status == "inconsistent" and "contradicts" in r.message


def test_e2_vitamin_recovery_with_recycle_prof_example():
    r = solved(build(["V", "L"], [("Mix", "mixer"), ("Centrifuge", "separator"), ("Filter", "separator")],
                     [("Crude", None, "Mix", None), ("M", "Mix", "Centrifuge", None),
                      ("Liquid", "Centrifuge", None, ["L"]), ("Conc", "Centrifuge", "Filter", None),
                      ("Cake", "Filter", None, None), ("Filtrate", "Filter", "Mix", None)],
                     specs=[total_flow("Crude", 98), fraction("Crude", "V", 0.20), fraction("Conc", "V", 0.60),
                            fraction("Cake", "V", 0.96), fraction("Filtrate", "V", 0.286)]))
    check(r.stream("Cake").total, 20.4, rel=1e-2)
    check(r.stream("Liquid").total, 77.6, rel=1e-2)
    check(r.stream("Filtrate").total, 23.4, rel=1e-2)
    assert r.order[0].subsystem == "Overall"


def test_f1_absorber_and_column():
    r = solved(build(["A", "R", "W"], [("Absorber", "separator"), ("Column", "separator")],
                     [("Gas", None, "Absorber", ["A", "R"]), ("WaterIn", None, "Absorber", ["W"]),
                      ("GasOut", "Absorber", None, None), ("Liquid", "Absorber", "Column", ["A", "W"]),
                      ("D", "Column", None, ["A", "W"]), ("B", "Column", None, ["A", "W"])],
                     specs=[total_flow("Gas", 1000), fraction("Gas", "A", 0.08), ratio("Liquid", "A", "Gas", "A", 0.98),
                            fraction("GasOut", "W", 0.015), fraction("Liquid", "A", 0.15),
                            fraction("D", "A", 0.99), fraction("B", "A", 0.04)]))
    check(r.stream("GasOut").total, 935.63)
    check(r.stream("Liquid").total, 522.67)
    check(r.stream("WaterIn").total, 458.30)
    check(r.stream("D").total, 60.52)
    check(r.stream("B").total, 462.15)


def test_f2_two_columns_with_split_recycle():
    r = solved(build(["A", "B", "C"],
                     [("Mix", "mixer"), ("Col1", "separator"), ("Col2", "separator"), ("Split", "splitter")],
                     [("Fresh", None, "Mix", None), ("M", "Mix", "Col1", None), ("D1", "Col1", None, ["A", "B"]),
                      ("B1", "Col1", "Col2", None), ("Bot2", "Col2", None, ["C"]), ("D2", "Col2", "Split", None),
                      ("R", "Split", "Mix", None), ("Prod", "Split", None, None)],
                     specs=[total_flow("Fresh", 1000), fraction("Fresh", "A", 0.2), fraction("Fresh", "B", 0.3),
                            fraction("D1", "A", 0.95), ratio("D1", "A", "M", "A", 0.98),
                            fraction("D2", "C", 0.03), split_fraction("R", 0.5)]))
    check(r.stream("D2").flows["A"], 4.0404)
    check(r.stream("D1").total, 208.40)
    check(r.stream("D2").flows["B"], 579.16)
    check(r.stream("D2").total, 601.24)
    check(r.stream("R").total, 300.62)
    check(r.stream("Bot2").total, 490.98)
    assert r.simultaneous  # no unit is at DOF 0 by itself: the recycle loop is solved together


def test_f3_dryer_with_air_recycle_humidity_ratios():
    r = solved(build(["S", "W", "DA"], [("Mix", "mixer"), ("Dryer", "separator"), ("Split", "splitter")],
                     [("Wet", None, "Dryer", ["S", "W"]), ("Dried", "Dryer", None, ["S", "W"]),
                      ("FreshAir", None, "Mix", ["W", "DA"]), ("AirIn", "Mix", "Dryer", ["W", "DA"]),
                      ("Exhaust", "Dryer", "Split", ["W", "DA"]), ("R", "Split", "Mix", ["W", "DA"]),
                      ("Vent", "Split", None, ["W", "DA"])],
                     specs=[total_flow("Wet", 1000), fraction("Wet", "W", 0.40), fraction("Dried", "W", 0.05),
                            ratio("FreshAir", "W", "FreshAir", "DA", 0.010),
                            ratio("Exhaust", "W", "Exhaust", "DA", 0.100), split_fraction("R", 0.60)]))
    check(1000 - r.stream("Dried").total, 368.42)
    check(r.stream("FreshAir").flows["DA"], 4093.6)
    check(r.stream("FreshAir").total, 4134.5)
    check(r.stream("R").total, 6754.4)
    a = r.stream("AirIn")
    check(a.flows["W"] / a.flows["DA"], 0.0640)


# ---------------------------------------------------------------- Levels 3-4: reactions

def test_p6_ammonia_reactor_with_inert():
    r = solved(build(["N2", "H2", "NH3", "Ar"], [("Reactor", "reactor")],
                     [("Feed", None, "Reactor", ["N2", "H2", "Ar"]), ("Out", "Reactor", None, None)],
                     [("rxn", "Reactor", {"N2": -1, "H2": -3, "NH3": 2})],
                     [total_flow("Feed", 100), fraction("Feed", "N2", 0.22), fraction("Feed", "H2", 0.70),
                      conversion("rxn", "N2", 0.30)]))
    check(r.extents["rxn"], 6.6)
    check(r.stream("Out").total, 86.8)
    check(r.stream("Out").fractions["NH3"], 0.1521)


def test_p7_methanol_reactor_worked_backwards():
    r = solved(build(["CO", "H2", "M"], [("Reactor", "reactor")],
                     [("Feed", None, "Reactor", ["CO", "H2"]), ("Product", "Reactor", None, None)],
                     [("rxn", "Reactor", {"CO": -1, "H2": -2, "M": 1})],
                     [total_flow("Feed", 500), fraction("Product", "M", 0.10), fraction("Product", "CO", 0.25)]))
    feed = r.stream("Feed").flows
    check(r.extents["rxn"] / feed["CO"], 0.2857)                # conversion of CO (limiting)
    check((feed["H2"] - 2 * feed["CO"]) / (2 * feed["CO"]) * 100, 21.43)   # % excess H2
    check(r.stream("Product").flows["M"], 41.67)


def test_p10_ethane_dehydrogenation_yield_and_selectivity():
    r = solved(build(["E", "Y", "H2", "CH4", "I"], [("Reactor", "reactor")],
                     [("Feed", None, "Reactor", ["E", "I"]), ("Out", "Reactor", None, None)],
                     [("r1", "Reactor", {"E": -1, "Y": 1, "H2": 1}), ("r2", "Reactor", {"E": -1, "H2": -1, "CH4": 2})],
                     [total_flow("Feed", 100), fraction("Feed", "E", 0.90),
                      ratio("Out", "E", "Feed", "E", 0.40),    # 60% conversion of ethane
                      ratio("Out", "Y", "Feed", "E", 0.50)]))  # yield of ethylene 0.50
    check(r.extents["r1"], 45)
    check(r.extents["r2"], 9)
    check(r.stream("Out").total, 145)
    check(r.stream("Out").flows["Y"] / r.stream("Out").flows["CH4"], 2.5)


def test_p11_ethylene_oxide_with_side_reaction():
    r = solved(build(["E", "O2", "EO", "CO2", "H2O"], [("Reactor", "reactor")],
                     [("Feed", None, "Reactor", ["E", "O2"]), ("Out", "Reactor", None, None)],
                     [("r1", "Reactor", {"E": -1, "O2": -0.5, "EO": 1}),
                      ("r2", "Reactor", {"E": -1, "O2": -3, "CO2": 2, "H2O": 2})],
                     [component_flow("Feed", "E", 100), component_flow("Feed", "O2", 60),
                      ratio("Out", "E", "Feed", "E", 0.75), ratio("Out", "EO", "Feed", "E", 0.20)]))
    check(r.stream("Out").flows["O2"], 35)
    check(r.stream("Out").fractions["EO"], 0.1333)
    check(r.stream("Out").flows["EO"] / r.stream("Out").flows["CO2"], 2)


def test_p17_methane_chlorination_worked_backwards():
    r = solved(build(["M", "L", "A", "D", "H"], [("Reactor", "reactor")],
                     [("Feed", None, "Reactor", ["M", "L"]), ("HCl", "Reactor", None, ["H"]),
                      ("Gas", "Reactor", None, ["M", "L", "A", "D"])],
                     [("r1", "Reactor", {"M": -1, "L": -1, "A": 1, "H": 1}),
                      ("r2", "Reactor", {"A": -1, "L": -1, "D": 1, "H": 1})],
                     [total_flow("Gas", 100), fraction("Gas", "M", 0.70), fraction("Gas", "L", 0.16),
                      fraction("Gas", "A", 0.12)]))
    feed = r.stream("Feed")
    check(feed.fractions["M"], 0.7241)
    check((feed.flows["L"] - 16) / feed.flows["L"], 0.5)
    check(12 / feed.flows["L"], 0.375)


# ---------------------------------------------------------------- Level 5: recycle and purge

def test_p12_propane_dehydrogenation_with_recycle():
    r = solved(build(["P", "Y", "H2"], [("Mix", "mixer"), ("Reactor", "reactor"), ("Sep", "separator")],
                     [("Fresh", None, "Mix", ["P"]), ("Feed", "Mix", "Reactor", None), ("Out", "Reactor", "Sep", None),
                      ("Product", "Sep", None, None), ("R", "Sep", "Mix", ["P", "Y"])],
                     [("rxn", "Reactor", {"P": -1, "Y": 1, "H2": 1})],
                     [total_flow("Fresh", 100), ratio("Product", "P", "Fresh", "P", 0.10),  # 90% overall conversion
                      ratio("R", "P", "Out", "P", 0.98), ratio("R", "Y", "Out", "Y", 0.03)]))
    check(r.stream("Product").flows["Y"], 90)
    check(r.stream("R").total, 492.78)
    check(r.stream("Feed").flows["P"], 590)
    check(r.extents["rxn"] / r.stream("Feed").flows["P"] * 100, 15.25)


def test_p13_without_the_ratio_the_h2_recycle_is_undetermined():
    r = solve(build(["CO", "H2", "M"], [("Mix", "mixer"), ("Reactor", "reactor"), ("Cond", "separator")],
                    [("Fresh", None, "Mix", ["CO", "H2"]), ("Feed", "Mix", "Reactor", None),
                     ("Out", "Reactor", "Cond", None), ("Product", "Cond", None, ["M"]), ("R", "Cond", "Mix", ["CO", "H2"])],
                    [("rxn", "Reactor", {"CO": -1, "H2": -2, "M": 1})],
                    [component_flow("Fresh", "CO", 100), component_flow("Fresh", "H2", 200),
                     conversion("rxn", "CO", 0.20)]))
    assert r.status == "underspecified" and r.dof == 1
    assert all("H2" in v for v in r.undetermined)  # only the H2 circulating in the loop is free


def test_p13_methanol_loop_without_purge():
    r = solved(build(["CO", "H2", "M"], [("Mix", "mixer"), ("Reactor", "reactor"), ("Cond", "separator")],
                     [("Fresh", None, "Mix", ["CO", "H2"]), ("Feed", "Mix", "Reactor", None),
                      ("Out", "Reactor", "Cond", None), ("Product", "Cond", None, ["M"]), ("R", "Cond", "Mix", ["CO", "H2"])],
                     [("rxn", "Reactor", {"CO": -1, "H2": -2, "M": 1})],
                     [component_flow("Fresh", "CO", 100), component_flow("Fresh", "H2", 200),
                      conversion("rxn", "CO", 0.20),
                      # The feed is exactly stoichiometric and nothing is purged, so the H2 balance is
                      # dependent (the DOF guide's "stoichiometric ratio" exception). What fixes the H2
                      # recycle is that H2:CO = 2 in every stream, so it's stated for the recycle.
                      ratio("R", "H2", "R", "CO", 2)]))
    check(r.stream("Product").total, 100)
    check(r.stream("R").total, 1200)


def methanol_purge_loop(reactions, product_species, gas_species, fresh_species):
    """Fresh feed -> mixer -> reactor -> condenser (liquid product out) -> splitter (purge / recycle)."""
    return dict(
        units=[("Mix", "mixer"), ("Reactor", "reactor"), ("Cond", "separator"), ("Split", "splitter")],
        streams=[("Fresh", None, "Mix", fresh_species), ("Feed", "Mix", "Reactor", gas_species),
                 ("Out", "Reactor", "Cond", None), ("Product", "Cond", None, product_species),
                 ("Gas", "Cond", "Split", gas_species), ("Purge", "Split", None, gas_species),
                 ("R", "Split", "Mix", gas_species)],
        reactions=reactions,
    )


def test_p14_methanol_loop_with_inert_and_purge():
    loop = methanol_purge_loop([("rxn", "Reactor", {"CO": -1, "H2": -2, "M": 1})], ["M"],
                               ["CO", "H2", "CH4"], ["CO", "H2", "CH4"])
    r = solved(build(["CO", "H2", "M", "CH4"], **loop,
                     specs=[total_flow("Fresh", 100), fraction("Fresh", "CO", 0.32), fraction("Fresh", "H2", 0.64),
                            conversion("rxn", "CO", 0.18), fraction("Purge", "CH4", 0.15)]))
    check(r.stream("Purge").total, 26.667)
    check(r.stream("Product").total, 24.444)
    check(r.extents["rxn"] / 32 * 100, 76.39)
    check(r.stream("R").total, 366.36)
    check(r.stream("R").total / r.stream("Purge").total, 13.74)


def test_p18_ammonia_loop_with_argon_limit_at_reactor_inlet():
    loop = methanol_purge_loop([("rxn", "Reactor", {"N2": -1, "H2": -3, "NH3": 2})], ["NH3"],
                               ["N2", "H2", "Ar"], ["N2", "H2", "Ar"])
    r = solved(build(["N2", "H2", "NH3", "Ar"], **loop,
                     specs=[ratio("Fresh", "H2", "Fresh", "N2", 3), fraction("Fresh", "Ar", 0.005),
                            conversion("rxn", "N2", 0.25), component_flow("Product", "NH3", 100),
                            fraction("Feed", "Ar", 0.04)]))
    check(r.stream("Feed").total, 833.33)
    check(r.stream("Fresh").total, 221.0)
    check(r.stream("Purge").total, 20.99)
    check(r.stream("R").total, 612.3)
    check(r.extents["rxn"] / r.stream("Fresh").flows["N2"] * 100, 90.95)


def test_e3_quiz_9_methanol_from_co2_with_inert_purge():
    loop = methanol_purge_loop([("rxn", "Reactor", {"C": -1, "H": -3, "M": 1, "W": 1})], ["M", "W"],
                               ["C", "H", "I"], ["C", "H", "I"])
    r = solved(build(["C", "H", "M", "W", "I"], **loop,
                     specs=[ratio("Fresh", "H", "Fresh", "C", 3), fraction("Fresh", "I", 0.005),
                            total_flow("Feed", 100), fraction("Feed", "I", 0.02), conversion("rxn", "C", 0.60)]))
    check(r.extents["rxn"], 14.7)
    check(r.stream("Gas").total, 41.2)
    check(r.stream("Gas").fractions["I"], 0.04854)
    check(r.stream("Fresh").total, 65.55)
    check(r.stream("Purge").total, 6.752)


def test_e4_quiz_9_variant_with_purge_composition_given():
    loop = methanol_purge_loop([("rxn", "Reactor", {"C": -1, "H": -3, "M": 1, "W": 1})], ["M", "W"],
                               ["C", "H", "I"], ["C", "H", "I"])
    r = solved(build(["C", "H", "M", "W", "I"], **loop,
                     specs=[total_flow("Fresh", 100), ratio("Fresh", "H", "Fresh", "C", 3), fraction("Fresh", "I", 0.004),
                            fraction("Purge", "I", 0.06), conversion("rxn", "C", 0.30)]))
    check(r.stream("Purge").total, 6.667)
    check(r.extents["rxn"], 23.33)
    check(r.extents["rxn"] / r.stream("Fresh").flows["C"] * 100, 93.71)
    check(r.stream("R").total, 225.0)
    check(r.stream("Feed").total, 325.0)
    assert r.order[0].subsystem == "Overall"  # now overall is the DOF-0 starting point


def test_f4_methanol_from_co2_excess_h2_purged():
    loop = methanol_purge_loop([("rxn", "Reactor", {"C": -1, "H": -3, "M": 1, "W": 1})], ["M", "W"],
                               ["C", "H", "I"], ["C", "H", "I"])
    r = solved(build(["C", "H", "M", "W", "I"], **loop,
                     specs=[total_flow("Fresh", 100), fraction("Fresh", "I", 0.004), ratio("Fresh", "H", "Fresh", "C", 3.2),
                            conversion("rxn", "C", 0.25), ratio("Purge", "C", "Fresh", "C", 0.05)]))
    check(r.stream("Fresh").flows["C"], 23.714)
    check(r.extents["rxn"], 22.529)
    check(r.stream("Purge").total, 9.886)
    check(r.stream("Purge").fractions["C"], 0.1199)
    check(r.stream("R").total, 553.6)
    check(r.stream("R").total / r.stream("Purge").total, 56.0)


def test_f5_methanol_plant_sized_for_production_rate():
    loop = methanol_purge_loop([("rxn", "Reactor", {"CO": -1, "H2": -2, "M": 1})], ["M"],
                               ["CO", "H2", "CH4"], ["CO", "H2", "CH4"])
    r = solved(build(["CO", "H2", "M", "CH4"], **loop,
                     specs=[ratio("Fresh", "H2", "Fresh", "CO", 2), fraction("Fresh", "CH4", 0.01),
                            fraction("Feed", "CH4", 0.06), conversion("rxn", "CO", 0.15),
                            component_flow("Product", "M", 2500 / 32.04)]))
    check(r.extents["rxn"], 78.02)
    check(r.stream("Feed").total, 1660.1)
    check(r.stream("Gas").fractions["CH4"], 0.0698)
    check(r.stream("Fresh").total, 273.18)
    check(r.stream("Purge").total, 39.11)
    check(r.stream("R").total, 1386.9)


def test_f6_ammonia_loop_where_condenser_misses_product():
    loop = methanol_purge_loop([("rxn", "Reactor", {"N2": -1, "H2": -3, "NH3": 2})], ["NH3"],
                               ["N2", "H2", "NH3", "Ar"], ["N2", "H2", "Ar"])
    r = solved(build(["N2", "H2", "NH3", "Ar"], **loop,
                     specs=[total_flow("Fresh", 100), ratio("Fresh", "H2", "Fresh", "N2", 3), fraction("Fresh", "Ar", 0.003),
                            conversion("rxn", "N2", 0.20), ratio("Gas", "NH3", "Out", "NH3", 0.10),
                            fraction("Purge", "Ar", 0.05)]))
    check(r.stream("Purge").total, 6.000)
    check(r.extents["rxn"], 23.52)
    check(r.stream("R").total, 395.6)
    check(r.stream("Product").total, 46.96)
    check(r.extents["rxn"] / r.stream("Fresh").flows["N2"] * 100, 94.36)


# ---------------------------------------------------------------- Level 6: combustion

def test_p8_propane_combustion_excess_air():
    r = solved(build(["C3H8", "O2", "N2", "CO2", "H2O"], [("Burner", "reactor")],
                     [("Fuel", None, "Burner", ["C3H8"]), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", None, ["O2", "N2", "CO2", "H2O"])],
                     [("comb", "Burner", {"C3H8": -1, "O2": -5, "CO2": 3, "H2O": 4})],
                     [total_flow("Fuel", 100), fraction("Air", "O2", 0.21), ratio("Air", "O2", "Fuel", "C3H8", 1.2 * 5)]))
    s = r.stream("Stack")
    check(r.stream("Air").total, 2857.14)
    check(s.total, 3057.14)
    check(s.fractions["CO2"], 0.0981)
    total_dry, y = dry(s)
    check(y("CO2"), 0.1129)


def test_p9_incomplete_methane_combustion():
    r = solved(build(["CH4", "O2", "N2", "CO2", "CO", "H2O"], [("Burner", "reactor")],
                     [("Fuel", None, "Burner", ["CH4"]), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", None, None)],
                     [("r1", "Burner", {"CH4": -1, "O2": -2, "CO2": 1, "H2O": 2}),
                      ("r2", "Burner", {"CH4": -1, "O2": -1.5, "CO": 1, "H2O": 2})],
                     [total_flow("Fuel", 100), fraction("Air", "O2", 0.21), ratio("Air", "O2", "Fuel", "CH4", 1.1 * 2),
                      ratio("Stack", "CH4", "Fuel", "CH4", 0.05),        # 95% reacts
                      ratio("Stack", "CO2", "Fuel", "CH4", 0.80 * 0.95)]))  # 80% of what reacts forms CO2
    check(r.extents["r1"], 76)
    check(r.extents["r2"], 19)
    check(r.stream("Stack").flows["O2"], 39.5)
    _, y = dry(r.stream("Stack"))
    check(y("CO2"), 0.0786)
    check(y("CO"), 0.01965)


def test_p19_natural_gas_fuel_mixture():
    o2_theoretical = 2 * 85 + 3.5 * 10
    r = solved(build(["CH4", "C2H6", "N2", "O2", "CO2", "H2O"], [("Burner", "reactor")],
                     [("Fuel", None, "Burner", ["CH4", "C2H6", "N2"]), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", None, ["N2", "O2", "CO2", "H2O"])],
                     [("r1", "Burner", {"CH4": -1, "O2": -2, "CO2": 1, "H2O": 2}),
                      ("r2", "Burner", {"C2H6": -1, "O2": -3.5, "CO2": 2, "H2O": 3})],
                     [total_flow("Fuel", 100), fraction("Fuel", "CH4", 0.85), fraction("Fuel", "C2H6", 0.10),
                      fraction("Air", "O2", 0.21), component_flow("Air", "O2", 1.15 * o2_theoretical)]))
    check(r.stream("Air").total, 1122.6)
    check(r.stream("Stack").flows["H2O"], 200)
    _, y = dry(r.stream("Stack"))
    check(y("CO2"), 0.1022)
    check(y("O2"), 0.0299, rel=1e-2)


def test_f8_fuel_gas_with_co_incomplete_combustion():
    # Independent reactions: each fuel burns to CO2, and CO <-> CO2 (a negative extent means net CO made).
    r = solved(build(["CH4", "C2H6", "CO", "N2", "O2", "CO2", "H2O"], [("Burner", "reactor")],
                     [("Fuel", None, "Burner", ["CH4", "C2H6", "CO", "N2"]), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", None, ["CO", "N2", "O2", "CO2", "H2O"])],
                     [("r1", "Burner", {"CH4": -1, "O2": -2, "CO2": 1, "H2O": 2}),
                      ("r2", "Burner", {"C2H6": -1, "O2": -3.5, "CO2": 2, "H2O": 3}),
                      ("r3", "Burner", {"CO": -1, "O2": -0.5, "CO2": 1})],
                     [total_flow("Fuel", 100), fraction("Fuel", "CH4", 0.70), fraction("Fuel", "C2H6", 0.20),
                      fraction("Fuel", "CO", 0.05), fraction("Air", "O2", 0.21),
                      component_flow("Air", "O2", 1.2 * 212.5),
                      ratio("Stack", "CO", "Fuel", None, 0.05 * 115 / 100)]))  # 5% of all 115 mol C leaves as CO
    check(r.stream("Air").total, 1214.3)
    check(r.stream("Stack").flows["O2"], 45.375)
    _, y = dry(r.stream("Stack"))
    check(y("CO2"), 0.0971)
    check(y("CO"), 0.00511)
    check(r.stream("Stack").fractions["H2O"], 0.1510)
    assert r.extents["r3"] < 0  # net CO formed


def atom_combustion(atoms, with_co=False):
    """Fuel given by atoms (coal, fuel by wt%): each atom burns in its own reaction."""
    rxns = [("C to CO2", "Burner", {"C": -1, "O2": -1, "CO2": 1}),
            ("H to H2O", "Burner", {"H": -1, "O2": -0.25, "H2O": 0.5})]
    if with_co:
        rxns.append(("C to CO", "Burner", {"C": -1, "O2": -0.5, "CO": 1}))
    if "S" in atoms:
        rxns.append(("S to SO2", "Burner", {"S": -1, "O2": -1, "SO2": 1}))
    if "O" in atoms:
        rxns.append(("fuel O", "Burner", {"O": -1, "O2": 0.5}))
    products = ["CO2", "H2O"] + (["CO"] if with_co else []) + (["SO2"] if "S" in atoms else [])
    return rxns, products


def test_p21_coal_combustion_atomic_balances():
    n = {"C": 75 / 12.011, "H": 5 / 1.008, "S": 2 / 32.06}
    rxns, products = atom_combustion(n, with_co=True)
    o2_theoretical = n["C"] + n["H"] / 4 + n["S"]
    r = solved(build(list(n) + ["O2", "N2"] + products, [("Burner", "reactor")],
                     [("Coal", None, "Burner", list(n)), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", None, ["O2", "N2"] + products)],
                     rxns,
                     [*(component_flow("Coal", a, v) for a, v in n.items()), fraction("Air", "O2", 0.21),
                      component_flow("Air", "O2", 1.2 * o2_theoretical), ratio("Stack", "CO", "Coal", "C", 0.10)]))
    check(r.stream("Air").total, 43.12)
    check(r.stream("Stack").flows["O2"], 1.822)
    _, y = dry(r.stream("Stack"))
    check(y("CO2"), 0.1332)
    check(y("CO"), 0.0148)
    check(r.stream("Stack").fractions["H2O"], 0.0555)


def test_e6_fuel_by_wt_percent_with_sulphur_prof_example():
    n = {"C": 84 / 12, "H": 14 / 1, "S": 0.8 / 32}
    rxns, products = atom_combustion(n, with_co=True)
    o2_theoretical = n["C"] + n["H"] / 4 + n["S"]
    r = solved(build(list(n) + ["O2", "N2"] + products, [("Burner", "reactor")],
                     [("Fuel", None, "Burner", list(n)), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", None, ["O2", "N2"] + products)],
                     rxns,
                     [*(component_flow("Fuel", a, v) for a, v in n.items()), fraction("Air", "O2", 0.21),
                      component_flow("Air", "O2", 1.1 * o2_theoretical), ratio("Stack", "CO", "Fuel", "C", 0.14)]))
    check(o2_theoretical, 10.525)
    check(r.stream("Air").total, 55.13)
    check(r.stream("Stack").flows["O2"], 1.54, rel=1e-2)
    check(r.stream("Stack").fractions["CO2"], 0.102, rel=1e-2)
    _, y = dry(r.stream("Stack"))
    check(y("CO2"), 0.116, rel=1e-2)
    check(r.stream("Stack").fractions["H2O"], 0.118, rel=1e-2)


def test_f9_coal_containing_oxygen_excess_air_from_co2_reading():
    n = {"C": 80 / 12.011, "H": 6 / 1.008, "S": 1 / 32.06, "O": 3 / 16.00}
    rxns, products = atom_combustion(n)
    # Burner -> stack -> condenser; the analysis is on the dry gas (it includes the SO2).
    r = solved(build(list(n) + ["O2", "N2"] + products, [("Burner", "reactor"), ("Cond", "separator")],
                     [("Coal", None, "Burner", list(n)), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", "Cond", ["O2", "N2"] + products),
                      ("Water", "Cond", None, ["H2O"]), ("DryGas", "Cond", None, ["O2", "N2", "CO2", "SO2"])],
                     rxns,
                     [*(component_flow("Coal", a, v) for a, v in n.items()), fraction("Air", "O2", 0.21),
                      fraction("DryGas", "CO2", 0.12)]))
    o2_theoretical = n["C"] + n["H"] / 4 + n["S"] - n["O"] / 2
    check(o2_theoretical, 8.086)
    check(r.stream("DryGas").flows["O2"], 3.868)
    check((r.stream("Air").flows["O2"] - o2_theoretical) / o2_theoretical * 100, 47.8)
    check(r.stream("Air").total, 56.92)


def test_f7_identify_the_fuel_from_an_orsat_analysis():
    # Unknown hydrocarbon CxHy: its C and H atoms are unknowns, found from the dry stack analysis.
    r = solved(build(["C", "H", "O2", "N2", "CO2", "CO", "H2O"], [("Burner", "reactor"), ("Cond", "separator")],
                     [("Fuel", None, "Burner", ["C", "H"]), ("Air", None, "Burner", ["O2", "N2"]),
                      ("Stack", "Burner", "Cond", ["O2", "N2", "CO2", "CO", "H2O"]),
                      ("Water", "Cond", None, ["H2O"]), ("DryGas", "Cond", None, ["O2", "N2", "CO2", "CO"])],
                     [("C to CO2", "Burner", {"C": -1, "O2": -1, "CO2": 1}),
                      ("C to CO", "Burner", {"C": -1, "O2": -0.5, "CO": 1}),
                      ("H to H2O", "Burner", {"H": -1, "O2": -0.25, "H2O": 0.5})],
                     [total_flow("DryGas", 100), fraction("DryGas", "CO2", 0.1082), fraction("DryGas", "CO", 0.0094),
                      fraction("DryGas", "O2", 0.0341), fraction("Air", "O2", 0.21)]))
    fuel = r.stream("Fuel").flows
    check(r.stream("Air").total, 107.37)
    check(r.stream("Water").total, 15.69)
    check(fuel["H"] / fuel["C"], 2.669)    # about 8/3: propane
    o2_theoretical = fuel["C"] + fuel["H"] / 4
    check((r.stream("Air").flows["O2"] - o2_theoretical) / o2_theoretical * 100, 15.0, rel=1e-2)


def liquid_fuel_burner(fuel, n_fuel, co_rxn, co2_rxn, dry_fractions):
    """Liquid fuel burned with air; water leaves separately; dry product gas analysis given."""
    return build([fuel, "O2", "N2", "CO", "CO2", "H2O"], [("Burner", "reactor")],
                 [("Fuel", None, "Burner", [fuel]), ("Air", None, "Burner", ["O2", "N2"]),
                  ("DryGas", "Burner", None, [fuel, "O2", "N2", "CO", "CO2"]), ("Water", "Burner", None, ["H2O"])],
                 [("to CO", "Burner", co_rxn), ("to CO2", "Burner", co2_rxn)],
                 [total_flow("Fuel", n_fuel), fraction("Air", "O2", 0.21),
                  *(fraction("DryGas", sp, v) for sp, v in dry_fractions.items())])


def test_e5_liquid_methanol_burner_prof_example():
    n_fuel = 10 * 792 / 32
    r = solved(liquid_fuel_burner("M", n_fuel, {"M": -1, "O2": -1, "CO": 1, "H2O": 2},
                                  {"M": -1, "O2": -1.5, "CO2": 1, "H2O": 2},
                                  {"M": 0.0084, "CO2": 0.071, "CO": 0.024}))
    check(n_fuel, 247.5)
    check(r.stream("DryGas").total, 2394, rel=1e-3)
    check((n_fuel - r.stream("DryGas").flows["M"]) / n_fuel * 100, 91.9, rel=1e-3)
    air_theoretical = 1.5 * n_fuel / 0.21
    check((r.stream("Air").total - air_theoretical) / air_theoretical * 100, 39.1, rel=1e-2)
    check(r.stream("Water").total, 455, rel=1e-3)


def test_p20_liquid_ethanol_burner_from_dry_analysis():
    n_fuel = 5.0 * 789 / 46.07
    r = solved(liquid_fuel_burner("E", n_fuel, {"E": -1, "O2": -2, "CO": 2, "H2O": 3},
                                  {"E": -1, "O2": -3, "CO2": 2, "H2O": 3},
                                  {"E": 0.005, "CO2": 0.090, "CO": 0.015}))
    check(n_fuel, 85.63)
    check((n_fuel - r.stream("DryGas").flows["E"]) / n_fuel, 0.913)
    air_theoretical = 3 * n_fuel / 0.21
    check((r.stream("Air").total - air_theoretical) / air_theoretical * 100, 26.6, rel=1e-2)
    check(r.stream("Water").total, 234.6)
