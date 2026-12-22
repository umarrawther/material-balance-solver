"""Worked example processes (numbers made up, answers checked by hand in tests/test_solver.py).

Used as demos in the web app and as filled-in Excel examples.
"""

from .model import (Process, Reaction, Stream, Unit, component_flow, conversion, extent, fraction,
                    ratio, total_flow)


def distillation() -> Process:
    """100 mol/h of 50% benzene / 50% toluene. The distillate is 95% benzene and
    holds 90% of the benzene fed."""
    return Process(
        name="Distillation column",
        species=["Benzene", "Toluene"],
        units=[Unit("Column", "separator")],
        streams=[Stream("Feed", None, "Column"), Stream("Distillate", "Column", None),
                 Stream("Bottoms", "Column", None)],
        specs=[total_flow("Feed", 100), fraction("Feed", "Benzene", 0.5), fraction("Distillate", "Benzene", 0.95),
               ratio("Distillate", "Benzene", "Feed", "Benzene", 0.9)],
    )


def purge_example() -> Process:
    """100 mol/h fresh feed (98% A, 2% inert I). A -> B with 25% single-pass conversion.
    The separator removes all the B; A and I are recycled, with a purge kept at 10% I."""
    return Process(
        name="Reactor with recycle and purge",
        species=["A", "B", "I"],
        units=[Unit("Mixer", "mixer"), Unit("Reactor", "reactor"), Unit("Separator", "separator"),
               Unit("Splitter", "splitter")],
        streams=[
            Stream("Fresh", None, "Mixer", ["A", "I"]),
            Stream("Feed", "Mixer", "Reactor"),
            Stream("Out", "Reactor", "Separator"),
            Stream("Product", "Separator", None, ["B"]),
            Stream("Top", "Separator", "Splitter", ["A", "I"]),
            Stream("Purge", "Splitter", None, ["A", "I"]),
            Stream("Recycle", "Splitter", "Mixer", ["A", "I"]),
        ],
        reactions=[Reaction("A to B", "Reactor", {"A": -1, "B": 1})],
        specs=[total_flow("Fresh", 100), fraction("Fresh", "I", 0.02), conversion("A to B", "A", 0.25),
               fraction("Purge", "I", 0.10)],
    )


def combustion() -> Process:
    """100 mol/h methane burns completely with 20% excess air: CH4 + 2 O2 -> CO2 + 2 H2O."""
    return Process(
        name="Methane combustion with excess air",
        species=["CH4", "O2", "N2", "CO2", "H2O"],
        units=[Unit("Burner", "reactor")],
        streams=[Stream("Fuel", None, "Burner", ["CH4"]), Stream("Air", None, "Burner", ["O2", "N2"]),
                 Stream("Flue", "Burner", None, ["O2", "N2", "CO2", "H2O"])],
        reactions=[Reaction("Combustion", "Burner", {"CH4": -1, "O2": -2, "CO2": 1, "H2O": 2})],
        specs=[total_flow("Fuel", 100), fraction("Air", "O2", 0.21), component_flow("Air", "O2", 240),
               extent("Combustion", 100)],
    )


EXAMPLES = {"distillation": distillation, "purge": purge_example, "combustion": combustion}
