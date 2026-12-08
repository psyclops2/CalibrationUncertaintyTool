import numpy as np
import pytest
import sympy as sp

from src.dialogs.model_functions_dialog import ModelFunctionsDialog
from src.utils.model_expression import parse_expression, variable_names
from src.utils.model_functions import check_model_function_units, compile_model_functions
from tests.test_certificate import window


def definition(expression='x**2', **overrides):
    return {'argument': 'x', 'expression': expression, 'input_unit': '1', 'output_unit': '1',
            'lower': '0', 'upper': '20', 'tolerance': '0.00001', **overrides}


def test_inverse_has_a_sensitivity_and_uses_the_declared_units():
    definitions = {'square': definition(input_unit='A', output_unit='V')}
    y = sp.Symbol('Y', real=True)
    expression = parse_expression('inverse(square, Y)', {'Y': y}, definitions)
    check_model_function_units(expression, {'Y': 'V'}, 'A')
    with pytest.raises(ValueError, match='V'):
        check_model_function_units(expression, {'Y': 'mV'}, 'A')
    assert variable_names('inverse(square, Y)', definitions) == ['Y']
    assert float(expression.subs(y, 36)) == pytest.approx(6, abs=1e-5)
    assert float(sp.diff(expression, y).subs(y, 36)) == pytest.approx(1 / 12, abs=1e-6)
    with pytest.raises(ValueError, match='有効範囲外'):
        expression.subs(y, 401)


def test_decreasing_and_piecewise_functions():
    forward, inverse = compile_model_functions({
        'descending': definition('2 - x if x < 2 else 4 - 2*x'),
    })['descending']
    np.testing.assert_allclose(forward._imp_(np.array([0, 1, 2, 10, 20])), [2, 1, 0, -16, -36])
    np.testing.assert_allclose(inverse._imp_(np.array([2, 1, 0, -16, -36, 3])),
                               [0, 1, 2, 10, 20, np.nan], atol=1e-5)
    with pytest.raises(ValueError, match='連続'):
        compile_model_functions({'jump': definition('x if x < 2 else x + 1')})
    with pytest.raises(ValueError, match='単調'):
        compile_model_functions({'turn': definition('(x - 2)**2')})


def test_function_registered_in_gui_is_available_to_monte_carlo(window, monkeypatch):
    dialog = ModelFunctionsDialog(window)
    dialog.add_function()
    for key, value in {'name': 'square', **definition()}.items():
        if key == 'expression':
            dialog.fields[key].setPlainText(value)
        else:
            dialog.fields[key].setText(value)
    dialog.save()
    assert dialog.error.text() == ''
    window.model_functions = dialog.definitions
    editor = window.model_equation_tab
    editor.equation_input.clear()
    editor.refresh_model_function_menu()
    action = editor.registered_functions_menu.actions()[1]
    assert action.text() == 'inverse(square, y)'
    action.trigger()
    assert editor.equation_input.toPlainText() == 'inverse(square, y)'
    assert editor.equation_input.textCursor().selectedText() == 'y'
    window.last_equation = 'Estimate = inverse(square, Y)'
    assert window.get_save_data()['model_functions'] == dialog.definitions
    tab = window.monte_carlo_tab
    monkeypatch.setattr(tab, '_sample_input_variables', lambda variables, count: [np.array([4, 36, 81])])
    np.testing.assert_allclose(tab._evaluate_result_samples('Estimate', 3), [2, 6, 9], atol=1e-5)
    monkeypatch.setattr(tab, '_sample_input_variables', lambda variables, count: [np.array([4, 36, 401])])
    with pytest.raises(ValueError, match='有効範囲外'):
        tab._evaluate_result_samples('Estimate', 3)
