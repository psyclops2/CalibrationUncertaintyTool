from pathlib import Path
import pytest
from src.utils.project_io import read_project
from examples.verification.check_units import require_valid_units
from examples.verification.euramet import build_cg21
from tests.test_project_safety import window

BASE=Path(__file__).resolve().parents[1]/'examples'/'euramet'


@pytest.mark.parametrize('key',build_cg21.KEYS)
def test_flow_models_match_independent_calculations_and_have_no_dimension_errors(window, key):
    p=read_project(BASE/'projects'/(key+'.cutp'))
    build_cg21.verify(p)
    require_valid_units(p,key)
    for result in p['result_variables']:
        assert p['variable_values'][result]['values']==[{} for _ in p['value_names']]
    assert 'calculation_results' not in p and 'simulation' not in p
    assert window.load_data(p, show_message=False)
    window.report_tab.result_combo.setCurrentText(p['result_variables'][0])
    html = window.report_tab.generate_report_html(p['last_equation'])
    assert 'data:image/png;base64,' in html
    assert 'GUM / モンテカルロ比較' not in html
