import copy

from src.dialogs.coverage_dialog import CoverageDialog
from tests.test_certificate import window
from tests.test_monte_carlo_validation import project


def test_preview_updates_coefficient_and_expanded_uncertainty_without_editing_source(window):
    assert window.load_data(project(), show_message=False)
    before = copy.deepcopy(window.get_save_data())
    dialog = CoverageDialog({'method': 'student', 'probability': .95}, window.uncertainty_calculation_tab)
    assert dialog.output_name == 'Y'
    assert dialog.preview_table.rowCount() == 2
    assert dialog.preview_table.item(0, 1).text() == '∞'
    assert dialog.preview_table.item(0, 2).text() == '1.96'
    previous_u = dialog.preview_table.item(0, 3).text()
    dialog.probability.setCurrentText('99')
    assert dialog.preview_table.item(0, 2).text() == '2.58'
    assert dialog.preview_table.item(0, 3).text() != previous_u
    dialog.method.setCurrentIndex(dialog.method.findData('manual'))
    dialog.factor.setText('3')
    assert dialog.preview_table.item(0, 1).text() == '—'
    assert dialog.preview_table.item(0, 2).text() == '3.00'
    assert dialog.preview_table.item(0, 3).text() == '3.0'
    dialog.reject()
    assert window.get_save_data() == before


def test_preview_shows_the_df_used_by_rounding_and_the_ea_table(window):
    data = project()
    data['variable_values']['x']['values'][1]['degrees_of_freedom'] = '9.8'
    assert window.load_data(data, show_message=False)
    dialog = CoverageDialog({'method': 'student', 'probability': .95}, window)
    assert dialog.preview_table.item(1, 1).text() == '9.8'
    original_k = dialog.preview_table.item(1, 2).text()
    dialog.floor_df.setChecked(True)
    assert dialog.preview_table.item(1, 1).text() == '9'
    assert float(dialog.preview_table.item(1, 2).text()) > float(original_k)
    dialog.method.setCurrentIndex(dialog.method.findData('ea'))
    assert dialog.fixed_probability.text() == '95.45%'
    assert dialog.preview_table.item(1, 1).text() == '9'
    assert dialog.preview_table.item(1, 2).text() == '2.32'
    assert window.variable_values['x']['values'][1]['degrees_of_freedom'] == '9.8'
    dialog.reject()
