# Material Balance Solver

[![CI](https://github.com/umarrawther/material-balance-solver/actions/workflows/ci.yml/badge.svg)](https://github.com/umarrawther/material-balance-solver/actions/workflows/ci.yml)

A web app for steady-state material balances. You describe a process (units, streams, species, reactions and the information the problem gives you), and it runs the degree-of-freedom analysis, shows the order you'd solve it in by hand, and solves every balance at once with linear algebra. It ties together **CHE 100** (material balances, recycle, purge, reactions) and **MATH 115** (linear systems, rank).

**Live demo:** https://umarrawther.github.io/material-balance-solver/ *(runs entirely in your browser)*

![Reactor with recycle and purge, solved](docs/screenshot.png)

## What it does

- **Flowchart:** units and streams drawn automatically left to right, or dragged into place by hand (manual mode keeps your layout).
- **Degree-of-freedom table:** for every unit and the overall process boundary, using the matrix rank so redundant equations aren't counted twice.
- **Solving order:** the hand-calculation strategy. Start with a subsystem at DOF 0, treat what it gives as known, and repeat. When a recycle loop means no unit can be solved alone, it says so.
- **Solves everything:** non-reactive and reactive (extent of reaction), multiple units, recycle and purge (including a purge whose split fraction isn't given), and combustion with molecular or atomic balances. Checked against 35 CHE 100 problems.
- **Clear diagnostics:** underspecified ("1 more piece of information needed; streams D and W can't be determined"), redundant, or contradictory specifications.
- **Excel in and out:** define a process in an Excel template, or save the current one as a workbook.

## The maths

The unknowns are each stream's **component flows** $\dot n_{s,i}$ (flow of species $i$ in stream $s$) and each reaction's **extent** $\xi_r$. With those choices almost everything is linear:

**Species balance** on unit $u$ (in − out + generation = 0):

$$\sum_{s \in \text{in}(u)} \dot n_{s,i} - \sum_{s \in \text{out}(u)} \dot n_{s,i} + \sum_{r \in u} \nu_{r,i}\,\xi_r = 0$$

**A mole fraction spec** $x_{s,i} = 0.95$ becomes linear by multiplying out the total:

$$\dot n_{s,i} - x_{s,i} \sum_j \dot n_{s,j} = 0$$

**A conversion spec** (fraction $X$ of the species fed to the reactor is consumed):

$$-\nu_{r,i}\,\xi_r = X \sum_{s \in \text{in}(u)} \dot n_{s,i}$$

Stacking every equation gives $A\mathbf{x} = \mathbf{b}$, solved with NumPy. The **degrees of freedom** are

$$\text{DOF} = (\text{number of unknowns}) - \operatorname{rank}(A)$$

Using the rank (not just counting equations) means an equation that repeats information, like a total balance when every species balance is already written, isn't counted.

The one non-linear case is a **splitter with an unknown split fraction** $a$ (for example a purge set by a composition limit): every outlet has the inlet's composition, $\dot n_{\text{out},i} = a\,\dot n_{\text{in},i}$, which multiplies two unknowns. Those are solved with **Newton's method**, where each step is a linear solve with the Jacobian $J$:

$$J\,\Delta\mathbf{x} = -F(\mathbf{x})$$

For an all-linear process $J = A$ and the first step lands exactly on the answer.

## Excel template

Download the [blank template](examples/process_template.xlsx) or a [filled-in example](examples/purge.xlsx), fill it in, and open it in the app. Each sheet is one tidy table (one row per item):

| Sheet | What goes there |
| --- | --- |
| Species, Units, Streams, Reactions, Specs | The process. Units, streams, species and reactions are dropdowns (data validation) that look up the names on the other sheets |
| Check columns | `COUNTIF` / `SUMIFS` formulas flag typos, values outside 0–1, and fractions in a stream adding up to over 1 (green OK, red problem) |
| Balance matrix | `SUMPRODUCT` / `SEARCH` / `SUBSTITUTE` formulas work out which species need a balance at which unit |
| Checks | A degree-of-freedom count done in Excel: unknowns − balances − specs − splitter restrictions |

The Excel count matches the app unless some information is redundant. In the combustion example, saying "complete combustion" (no CH₄ in the flue gas) already fixes the extent, so the extent spec repeats it. Excel counts it as another equation (DOF −1), but the rank doesn't (DOF 0), and the app reports the spec as redundant.

## How it's built

| Path | Job |
| --- | --- |
| `src/mbsolver/model.py` | The process description: species, units, streams, reactions, specs |
| `src/mbsolver/equations.py` | Turns a process into equations: balances, splitter restrictions, specs; residuals and Jacobian |
| `src/mbsolver/analysis.py` | DOF table (rank of each subsystem's equations) and the solving order |
| `src/mbsolver/solve.py` | Newton's method with NumPy, diagnostics, stream table |
| `src/mbsolver/excel.py` | Writes the Excel template (openpyxl) and reads filled-in workbooks |
| `src/mbsolver/api.py` | JSON in and out, for the web page |
| `web/` | The page: plain JavaScript, Cytoscape.js + dagre for the flowchart |
| `tools/dev_server.py` | Serves the page and runs the solver over HTTP, for development and tests |

The page runs the **same Python package** in the browser with [Pyodide](https://pyodide.org) (Python compiled to WebAssembly), so the site is static: no server, hosted free on GitHub Pages.

## Run it locally

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python tools/dev_server.py
```

Then open http://localhost:8000/web/?backend=http (uses the local Python), or http://localhost:8000/web/ (uses Pyodide, like the live site).

Use it from Python too:

```python
from mbsolver import solve
from mbsolver.examples import purge_example

result = solve(purge_example())
purge = result.stream("Purge")
print(result.message, {k: round(v, 3) for k, v in purge.flows.items()})   # Solved. {'A': 18.0, 'I': 2.0}
```

## Tests

```powershell
python -m playwright install chromium
python -m pytest
```

72 tests, run on every push by GitHub Actions:
- **CHE 100 problems (37 tests):** problems from the CHE 100 practice set, from single units through recycle, purge and combustion, including the course's lecture examples (sugar manufacture, vitamin recycle, liquid methanol burner, fuel by wt% with sulphur) and Quiz 9. The solver gets only what each problem states and must match the answer key. Two tests check the subtle cases: a stoichiometric recycle loop where the H₂ balance is dependent (reported as underspecified until the H₂:CO ratio is stated), and a problem whose given ratios agree only to rounding (reported as contradictory).
- **Solver:** problems worked out by hand first (distillation, mixer + separator, reactor with recycle, recycle with purge and an unknown split fraction, combustion with excess air), plus underspecified, redundant and contradictory cases.
- **Excel:** every example round-trips through a workbook with the same answer; mistakes in a workbook give clear messages; the check and DOF formulas are written.
- **Web page:** a real browser (Playwright) loads examples, solves, edits values, drags units in manual mode, opens an Excel file and downloads the template.
