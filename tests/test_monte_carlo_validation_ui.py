import copy
import json

import numpy as np
import pytest
from PySide6.QtWidgets import QMessageBox, QFileDialog, QProgressDialog
from PySide6.QtCore import QTimer

from tests.test_certificate import window
from tests.test_monte_carlo_validation import project
from src.utils.coverage import student_factor


def prepare(window, monkeypatch):
    assert window.load_data(project(), show_message=False)
    def fail(*args):
        pytest.fail(f'Unexpected warning: {args}')
    monkeypatch.setattr(QMessageBox, 'warning', fail)
    mc = window.monte_carlo_tab
    mc.samples_spin.setValue(1000)
    mc.seed_edit.setText('371')
    return mc


def test_ui_comparison_is_saved_as_separate_html_without_changing_project_json(window, monkeypatch, tmp_path):
    mc = prepare(window, monkeypatch)
    mc.value_combo.setCurrentIndex(1)
    mc.probability_combo.setCurrentText('99')
    before = copy.deepcopy(window.variable_values['Y']['coverage'])
    project_before = copy.deepcopy(window.get_save_data())
    random_before = np.random.get_state()
    mc.run_simulation()
    random_after = np.random.get_state()
    assert all(np.array_equal(a, b) for a, b in zip(random_before, random_after))
    record = mc._trial_record
    assert record['probability'] == .99 and record['point_index'] == 1
    assert record['gum']['k'] == pytest.approx(student_factor(9, .99))
    assert record['comparison']['status'] == 'pending'
    assert window.variable_values['Y']['coverage'] == before
    assert '99%' in mc.comparison_display.toPlainText()
    assert '判定保留' in mc.comparison_display.toPlainText()
    assert '99%' in mc.interval95_empirical_label.text()
    assert mc.histogram_widget._interval95_bounds == tuple(record['gum']['interval']) or mc.histogram_widget._interval95_bounds == record['gum']['interval']
    window.report_tab.result_combo.setCurrentText('Y')
    markup = window.report_tab.generate_report_html('Y=x')
    assert 'GUM / モンテカルロ比較' not in markup
    assert '判定保留' not in markup
    path = tmp_path / 'comparison.html'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(path), ''))
    mc.save_trial()
    saved = path.read_text(encoding='utf-8')
    assert 'GUM / モンテカルロ比較' in saved and '包含確率 99%' in saved
    assert 'data:image/png;base64,' in saved
    assert saved.count('<table ') == 1
    assert '計算条件の識別値' not in saved and 'NumPy' not in saved
    assert 'application/json' not in saved and 'input_fingerprint' not in saved
    assert window.get_save_data() == project_before
    # The ordinary project's serialized source data also remains identical.
    assert json.dumps(window.get_save_data(), sort_keys=True) == json.dumps(project_before, sort_keys=True)


def test_adaptive_ui_passes_and_report_drops_stale_inputs(window, monkeypatch):
    mc = prepare(window, monkeypatch)
    mc.samples_spin.setValue(1000000)
    mc.tolerance_combo.setCurrentIndex(mc.tolerance_combo.findData('manual'))
    mc.tolerance_edit.setText('.15')
    mc.run_simulation()
    assert mc._trial_record['simulation']['stable']
    assert mc._trial_record['comparison']['status'] == 'within_tolerance'
    assert '許容差以内' in mc.comparison_display.toPlainText()
    assert mc.comparison_record('Y', 0)
    assert mc.comparison_record('Y', 1) is None
    window.variable_values['x']['values'][0]['central_value'] = '3'
    assert mc.comparison_record('Y', 0) is None
    window.report_tab.result_combo.setCurrentText('Y')
    markup = window.report_tab.generate_report_html('Y=x')
    assert 'GUM / モンテカルロ比較' not in markup
    window._check_modified()
    assert mc._trial_record is None and not mc.save_trial_button.isEnabled()


def test_switching_points_keeps_their_records_but_changing_conditions_invalidates_selected_trial(window, monkeypatch):
    mc = prepare(window, monkeypatch)
    mc.run_simulation()
    mc.value_combo.setCurrentIndex(1)
    mc.run_simulation()
    assert mc.comparison_record('Y', 0) and mc.comparison_record('Y', 1)
    mc.interval_combo.setCurrentIndex(mc.interval_combo.findData('shortest'))
    assert mc.comparison_record('Y', 1) is None and mc.comparison_record('Y', 0)
    assert mc._trial_record is None


def test_progress_can_cancel_without_a_favourable_verdict(window, monkeypatch):
    mc = prepare(window, monkeypatch)
    mc.samples_spin.setValue(1000000)
    def cancel():
        for dialog in mc.findChildren(QProgressDialog):
            dialog.cancel()
    QTimer.singleShot(0, cancel)
    mc.run_simulation()
    assert mc._trial_record['simulation']['reason'] == 'cancelled'
    assert mc._trial_record['comparison']['status'] == 'pending'
    assert '中断' in mc.comparison_display.toPlainText()


def test_correlated_nonnormal_inputs_do_not_claim_gum_validation(window, monkeypatch):
    mc = prepare(window, monkeypatch)
    data = project('Y=x+z')
    data['variables'].append('z')
    data['variable_values']['z'] = dict(type='B', distribution='RECTANGULAR_DISTRIBUTION', values=[
        dict(central_value='0', half_width='1.732050808', divisor='1.732050808',
             standard_uncertainty='1', degrees_of_freedom='inf') for _ in range(2)])
    data['correlation_coefficients'] = {'x': {'z': .9}, 'z': {'x': .9}}
    assert window.load_data(data, show_message=False)
    mc.samples_spin.setValue(1000000)
    mc.tolerance_combo.setCurrentIndex(mc.tolerance_combo.findData('manual'))
    mc.tolerance_edit.setText('.5')
    mc.run_simulation()
    assert mc._trial_record['simulation']['stable']
    assert mc._trial_record['comparison']['status'] == 'pending'
    assert mc._trial_record['comparison']['reason'] == 'correlation_model'
    assert '指定相関と生成後の相関' in mc.comparison_display.toPlainText()
    window.correlation_coefficients = {}
    assert mc._sampling_matches_gum_covariance('Y')
    window.variable_values['z']['distribution'] = 'NORMAL_DISTRIBUTION'
    window.correlation_coefficients = data['correlation_coefficients']
    assert mc._sampling_matches_gum_covariance('Y')
