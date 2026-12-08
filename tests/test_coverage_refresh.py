from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src.dialogs.coverage_dialog import CoverageDialog
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.project_io import write_project, read_project
from tests.test_certificate import wait_for_print_preview, window


def print_preview_text(report):
    preview = report.print_preview
    wait_for_print_preview(preview)
    return '\n'.join(preview.document.getAllText(index).text()
                     for index in range(preview.document.pageCount()))


def test_actual_coverage_dialog_updates_calculation_and_existing_certificate(window):
    window.variable_values['V']['coverage'] = {'method': 'manual', 'k': '2', 'probability': .95, 'note': '試験用の指定'}
    report = window.report_tab
    report.document_type.setCurrentIndex(1)
    window.tab_widget.setCurrentWidget(window.uncertainty_calculation_tab)
    calculation = window.uncertainty_calculation_tab
    calculation.result_combo.setCurrentText('V')
    calculation.value_combo.setCurrentIndex(0)
    assert '信頼の水準：95%' in report._last_generated_html
    def accept_dialog():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, CoverageDialog)
        dialog.probability.lineEdit().setText('99')
        dialog.accept()
    QTimer.singleShot(0, accept_dialog)
    calculation.coverage_settings_button.click()
    assert window.variable_values['V']['coverage']['probability'] == .99
    assert all('coverage' not in value for value in window.variable_values['V']['values'])
    assert '99%' in calculation.coverage_method_label.text()
    assert '<div class="coverage">信頼の水準：99%</div>' in report._last_generated_html
    window.tab_widget.setCurrentWidget(report)
    assert '99%' in print_preview_text(report)


def test_point_selection_and_coverage_edit_use_the_same_point(window):
    calculation = window.uncertainty_calculation_tab
    calculation.on_value_changed(2)
    window.current_value_index = 0
    calculation.update_value_combo()
    assert calculation.value_combo.currentIndex() == 0
    assert calculation.value_handler.current_value_index == 0


def test_selecting_legacy_above_ten_df_reports_approximately_95_percent(window):
    report = window.report_tab
    report.document_type.setCurrentIndex(1)
    calculation = window.uncertainty_calculation_tab
    window.tab_widget.setCurrentWidget(calculation)
    calculation.result_combo.setCurrentText('V')
    calculation.value_combo.setCurrentIndex(0)
    def accept_dialog():
        dialog = QApplication.activeModalWidget()
        dialog.method.setCurrentIndex(dialog.method.findData('legacy'))
        dialog.accept()
    QTimer.singleShot(0, accept_dialog)
    calculation.coverage_settings_button.click()
    result = EvaluationSnapshot(window.get_save_data()).output('V', 0)
    assert result['df'] >= 10
    assert result['k'] == 2 and result['coverage_probability'] == .95
    assert '<div class="coverage">信頼の水準：約95%</div>' in report._last_generated_html
    assert '未設定' not in report._last_generated_html
    window.tab_widget.setCurrentWidget(report)
    assert '95%' in print_preview_text(report)


def test_common_probability_policy_uses_each_points_df_and_survives_reload(window, tmp_path):
    calculation = window.uncertainty_calculation_tab
    window.tab_widget.setCurrentWidget(calculation)
    calculation.result_combo.setCurrentText('V')
    calculation.value_combo.setCurrentIndex(2)
    other_output = window.variable_values['V_ref']['coverage'].copy()
    def accept_dialog():
        dialog = QApplication.activeModalWidget()
        dialog.method.setCurrentIndex(dialog.method.findData('student'))
        dialog.probability.setCurrentText('95')
        dialog.accept()
    QTimer.singleShot(0, accept_dialog)
    calculation.coverage_settings_button.click()
    assert window.variable_values['V']['coverage']['method'] == 'student'
    assert window.variable_values['V_ref']['coverage'] == other_output
    snapshot = EvaluationSnapshot(window.get_save_data())
    results = [snapshot.output('V', point) for point in range(3)]
    assert all(result['coverage_probability'] == .95 for result in results)
    assert len({result['k'] for result in results}) > 1
    path = tmp_path / 'common.cutp'
    write_project(path, window.get_save_data())
    assert window.load_data(read_project(path), show_message=False)
    for point in range(3):
        calculation.value_combo.setCurrentIndex(point)
        assert calculation.current_coverage_settings()['method'] == 'student'
        assert calculation.current_coverage_settings()['probability'] == .95
    assert all('coverage' not in value for value in window.get_save_data()['variable_values']['V']['values'])


