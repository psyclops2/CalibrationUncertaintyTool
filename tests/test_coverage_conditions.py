import copy
import math

import pytest
from PySide6.QtWidgets import QMessageBox

from src.dialogs.coverage_dialog import CoverageDialog
from src.utils.coverage import coverage_probability, validate_coverage
from src.utils.certificate import render_certificate
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.project_io import read_project, write_project
from tests.test_certificate import window


@pytest.mark.parametrize('settings,df,expected', [
    ({'method': 'ea'}, 12, .9545),
    ({'method': 'table'}, 12, .95),
    ({'method': 'student', 'probability': .99}, 12, .99),
    ({'method': 'manual', 'k': '2', 'note': 'source'}, 12, None),
    ({'method': 'manual', 'k': '2', 'note': 'source', 'probability': .99}, 12, .99),
    ({'method': 'legacy'}, 4, .95),
    ({'method': 'legacy'}, 10, .95),
    ({'method': 'legacy'}, math.inf, .95),
])
def test_level_is_from_calculation_policy_not_k(settings, df, expected):
    assert coverage_probability(settings) == expected


@pytest.mark.parametrize('probability', [0, 1, -.1, float('nan'), float('inf')])
def test_invalid_manual_probability_is_rejected(probability):
    with pytest.raises(ValueError):
        validate_coverage(dict(method='manual', k='2', note='source', probability=probability))


def test_fixed_table_cannot_be_labelled_with_a_different_level():
    with pytest.raises(ValueError): validate_coverage(dict(method='table', probability=.99))
    with pytest.raises(ValueError): validate_coverage(dict(method='ea', probability=.95))


def test_manual_level_is_entered_in_calculation_dialog(window, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args))
    settings = dict(method='manual', k='2', note='adopted conditions')
    dialog = CoverageDialog(settings, window)
    assert dialog.probability.currentText() == ''
    dialog.accept()
    assert warnings and dialog.settings is None
    dialog.probability.setCurrentText('99'); dialog.accept()
    assert dialog.settings['probability'] == .99
    assert dialog.settings['k'] == '2'
    assert 'probability' not in settings
    for method, expected in [('table', .95), ('ea', .9545)]:
        dialog = CoverageDialog({'method': method}, window)
        assert dialog.probability.isHidden()
        dialog.accept()
        assert dialog.settings['probability'] == expected


def test_point_settings_are_rejected(window):
    data = window.get_save_data()
    data['variable_values']['V']['values'][0]['coverage'] = {'method': 'ea'}
    from src.utils.project_io import validate_project
    with pytest.raises(ValueError, match='coverage belongs to the output'):
        validate_project(data)


def test_format_coverage_factor_uses_2_only_for_nite_legacy():
    from src.utils.number_formatter import format_coverage_factor
    assert format_coverage_factor(2.0, {'method': 'legacy'}) == '2'
    assert format_coverage_factor(2.262, {'method': 'legacy'}) == '2.26'
    assert format_coverage_factor(2.0, {'method': 'ea'}) == '2.00'
    assert format_coverage_factor(2.0, {'method': 'table'}) == '2.00'
    assert format_coverage_factor(2.0, {'method': 'manual', 'k': '2', 'note': 'x'}) == '2.00'
    assert format_coverage_factor(2.0, {'method': 'student', 'probability': 0.95}) == '2.00'
    assert format_coverage_factor(2.0) == '2.00'
