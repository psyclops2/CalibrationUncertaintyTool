import pytest
from PySide6.QtWidgets import QApplication

from src.main_window import MainWindow


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _project_with_error_and_valid_points():
    return {
        "last_equation": "Y = X",
        "variables": ["Y", "X"],
        "result_variables": ["Y"],
        "value_names": ["P1_error", "P2_ok", "P3_same_error"],
        "value_count": 3,
        "current_value_index": 0,
        "variable_values": {
            "X": {
                "unit": "V",
                "type": "A",
                "values": [
                    {
                        "evaluation_mode": "pooled",
                        "measurements": "1,2",
                        "pooled_standard_deviation": "-1",
                        "pooled_degrees_of_freedom": "5",
                    },
                    {
                        "evaluation_mode": "summary",
                        "central_value": "10",
                        "standard_uncertainty": "0.1",
                        "degrees_of_freedom": "inf",
                    },
                    {
                        "evaluation_mode": "pooled",
                        "measurements": "1,2",
                        "pooled_standard_deviation": "-1",
                        "pooled_degrees_of_freedom": "5",
                    },
                ],
            },
            "Y": {"unit": "V", "type": "result", "values": [{}, {}, {}]},
        },
    }


def test_point_selector_and_overview_work_when_some_points_have_errors(qapp):
    window = MainWindow()
    assert window.load_data(_project_with_error_and_valid_points(), show_message=False)
    tab = window.uncertainty_calculation_tab

    assert tab.value_combo.count() == 3
    assert tab.value_combo.isEnabled()
    assert not tab.value_combo.signalsBlocked()
    assert tab.warning_label.text()
    assert not tab.warning_label.isHidden()
    assert tab.central_value_label.text() == "--"

    # Switch to valid point P2_ok
    tab.value_combo.setCurrentIndex(1)
    assert tab.warning_label.text() == ""
    assert tab.warning_label.isHidden()
    assert tab.central_value_label.text() == "10.00 V"
    assert tab.effective_degrees_of_freedom_label.text() == "Infinite"

    # Switch to another error point P3_same_error with the same error message
    tab.value_combo.setCurrentIndex(2)
    assert tab.warning_label.text()
    assert not tab.warning_label.isHidden()

    # Point overview must not crash when some points have errors
    rows = tab.collect_point_overview()
    assert len(rows) == 3
    assert rows[0][0] == "P1_error"
    assert rows[0][1] == "--"
    assert "Type A" in rows[0][5]
    assert rows[1][0] == "P2_ok"
    assert rows[1][1] == "10.00 V"
    assert rows[1][5] == "OK"
    assert rows[2][0] == "P3_same_error"
    assert rows[2][1] == "--"


def test_point_indices_accepts_empty_result_quantity_and_missing_std_u_shows_dash(qapp):
    window = MainWindow()
    data = {
        "last_equation": "Y = X",
        "variables": ["Y", "X"],
        "result_variables": ["Y"],
        "value_names": ["P1", "P2"],
        "value_count": 2,
        "current_value_index": 0,
        "variable_values": {
            "X": {
                "unit": "V",
                "type": "B",
                "values": [
                    {"central_value": "5", "standard_uncertainty": "", "degrees_of_freedom": "inf"},
                    {"central_value": "6", "standard_uncertainty": "0.1", "degrees_of_freedom": "inf"},
                ],
            },
            "Y": {"unit": "V", "type": "result", "values": [{}, {}]},
        },
    }
    assert window.load_data(data, show_message=False)
    tab = window.uncertainty_calculation_tab

    assert tab.calibration_table.item(0, 2).text() == "--"

    tab.value_combo.setCurrentIndex(1)
    assert tab.central_value_label.text() == "6.00 V"

    window.value_references = {
        "points": ["pt1", "pt2"],
        "variables": {"Y": "res_y", "X": "in_x"},
        "references": {},
        "parameters": {},
        "rules": {},
    }
    window.point_attributes = {"pt1": {"Result quantity": "", "Related results": None}, "pt2": None}
    tab.update_value_combo()
    assert tab.point_indices("Y") == [0, 1]
    assert tab.value_combo.count() == 2
