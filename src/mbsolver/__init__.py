"""Material balance solver: degree-of-freedom analysis and balances as linear algebra."""

from .model import (Process, Reaction, Spec, Stream, Unit, component_flow, conversion, extent,  # noqa: F401
                    fraction, ratio, split_fraction, total_flow)
from .solve import Result, solve  # noqa: F401

__version__ = "0.1.0"
