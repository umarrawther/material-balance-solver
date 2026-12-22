"""Browser tests for the web page, using the dev server (the real Python solver over HTTP).

They click through the page the way a user would: load examples, solve, edit
a value, read the DOF table, open an Excel file and download the template.
Skipped if Playwright's Chromium isn't installed (`playwright install chromium`).
Set MBSOLVER_TEST_CHROME to use another Chrome executable.
"""

import os
import sys
import threading
from pathlib import Path

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dev_server import make_server  # noqa: E402

from mbsolver import api  # noqa: E402


@pytest.fixture(scope="module")
def base_url():
    server = make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=os.environ.get("MBSOLVER_TEST_CHROME"))
        except playwright_api.Error as e:
            pytest.skip(f"Chromium not available: {e}")
        yield b
        b.close()


@pytest.fixture
def page(browser, base_url):
    page = browser.new_page(viewport={"width": 1400, "height": 1000}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{base_url}/web/?backend=http")
    page.wait_for_selector("#solve-btn:not([disabled])")
    yield page
    assert errors == [], f"JavaScript errors: {errors}"
    page.close()


def table_rows(page, selector):
    return page.eval_on_selector_all(f"{selector} tr", "rows => rows.map(r => [...r.children].map(c => c.innerText.trim()))")


def test_page_starts_with_the_purge_example_and_draws_it(page):
    assert page.input_value("#proc-name") == "Reactor with recycle and purge"
    assert page.evaluate("cy.nodes('[label]').length") == 4      # four units
    assert page.evaluate("cy.edges().length") == 7               # seven streams


def test_solve_shows_dof_table_order_and_streams(page):
    page.click("#solve-btn")
    page.wait_for_selector("#result-body:not([hidden])")
    assert "Solved" in page.inner_text("#result-message")
    dof = {row[0]: row[5] for row in table_rows(page, "#dof-table")[1:]}
    assert dof["Overall"] == "0"
    order = page.inner_text("#order-list")
    assert order.startswith("Overall") and "Simultaneous" in order
    streams = {row[0]: row for row in table_rows(page, "#stream-table")[1:]}
    assert streams["Purge"][2] == "20"                    # 20 mol/h purge (hand calculation)
    assert streams["Product"][2] == "80"
    assert "(100%)" in streams["Product"][4]              # pure B (was shown as 1% before a fix)
    assert "0.075" in page.inner_text("#extras")          # split fraction
    assert "Product\n80 mol/h" in page.evaluate("cy.getElementById('s:Product').data('label')")


def test_editing_a_spec_makes_it_underspecified(page):
    # Remove the purge composition spec: one piece of information short.
    page.locator("#specs-table tr").nth(3).locator("button.remove").click()
    page.click("#solve-btn")
    page.wait_for_selector("#result-body:not([hidden])")
    assert "Underspecified: 1 more piece of information" in page.inner_text("#result-message")
    assert page.is_hidden("#streams-result")


def test_changing_a_value_changes_the_answer(page):
    page.select_option("#example-select", "distillation")
    page.wait_for_function("document.querySelector('#proc-name').value === 'Distillation column'")
    value = page.locator("#specs-table tr").nth(0).locator("input")
    value.fill("200")
    value.press("Tab")
    page.click("#solve-btn")
    page.wait_for_selector("#result-body:not([hidden])")
    streams = {row[0]: row for row in table_rows(page, "#stream-table")[1:]}
    assert streams["Feed"][2] == "200"
    assert streams["Bottoms"][3].startswith("10")         # benzene in bottoms doubles to 10


def test_adding_units_and_streams_redraws_the_flowchart(page):
    page.click("[data-add=unit]")
    page.click("[data-add=stream]")
    assert page.evaluate("cy.nodes('[label]').length") == 5
    assert page.evaluate("cy.edges().length") == 8


def test_manual_layout_keeps_dragged_positions(page):
    page.click("#mode-manual")
    page.evaluate("cy.getElementById('u:Mixer').position({x: 10, y: 10}); cy.getElementById('u:Mixer').emit('dragfree')")
    page.click("[data-add=spec]")                         # any edit that redraws
    pos = page.evaluate("cy.getElementById('u:Mixer').position()")
    assert pos == {"x": 10, "y": 10}
    page.click("#mode-auto")
    assert page.evaluate("cy.getElementById('u:Mixer').position()") != {"x": 10, "y": 10}


def test_open_excel_file(page, tmp_path):
    path = tmp_path / "combustion.xlsx"
    path.write_bytes(api.template_bytes(api.example_dict("combustion")))
    page.set_input_files("#excel-input", str(path))
    page.wait_for_function("document.querySelector('#proc-name').value.includes('combustion')")
    page.click("#solve-btn")
    page.wait_for_selector("#result-body:not([hidden])")
    assert "redundant" in page.inner_text("#result-message")  # the extent spec repeats the CH4 balance


def test_bad_excel_file_shows_the_problem(page, tmp_path):
    path = tmp_path / "bad.xlsx"
    path.write_bytes(b"this is not a workbook")
    page.set_input_files("#excel-input", str(path))
    page.wait_for_function("document.querySelector('#result-message').innerText.includes(\"Couldn't load\")")


def test_download_template(page, tmp_path):
    with page.expect_download() as info:
        page.click("#template-btn")
    saved = tmp_path / "t.xlsx"
    info.value.save_as(saved)
    from openpyxl import load_workbook
    assert "Specs" in load_workbook(saved).sheetnames
