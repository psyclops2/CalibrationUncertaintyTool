from decimal import Decimal
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from src.i18n.translations_ja import translations as ja_translations
from src.i18n.translations_en import translations as en_translations
from src.tabs.report_tab import ReportTab
from src.tabs.uncertainty_calculation_tab import UncertaintyCalculationTab
from src.tabs.variables_tab import VariablesTab
from src.utils.budget_report import render_budget_report
from src.utils.number_formatter import (
    format_central_value_with_uncertainty,
    format_effective_degrees_of_freedom,
    format_zero_safe_str,
    normalize_zero_decimal,
)
from src.utils.translation_keys import (
    NORMAL_DISTRIBUTION,
    RECTANGULAR_DISTRIBUTION,
    TRIANGULAR_DISTRIBUTION,
    U_DISTRIBUTION,
)
from src.utils.variable_utils import (
    calculate_type_b_uncertainty,
    format_divisor_display,
)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_translation_labels_updated_and_median_preserved():
    assert ja_translations["BulkInputDialog"]["BULK_INPUT_ROW_CENTRAL_VALUE"] == "推定値"
    assert ja_translations["ReportTab"]["REPORT_CENTRAL_VALUE"] == "推定値"
    assert ja_translations["UncertaintyCalculationTab"]["CENTRAL_VALUE"] == "推定値"
    assert ja_translations["VariablesTab"]["CENTRAL_VALUE"] == "推定値"
    assert ja_translations["MonteCarloTab"]["MONTE_CARLO_MEDIAN"] == "中央値"

    assert ja_translations["ReportTab"]["REPORT_UNCERTAINTY_TYPE"] == "区分"
    assert ja_translations["VariablesTab"]["UNCERTAINTY_TYPE"] == "区分"

    assert ja_translations["ModelEquationTab"]["MODEL_EQUATION_INPUT"] == "校正のモデル式"
    assert ja_translations["ReportTab"]["REPORT_MODEL_EQUATION"] == "校正のモデル式"

    assert en_translations["ReportTab"]["REPORT_CENTRAL_VALUE"] == "Estimate"
    assert en_translations["ReportTab"]["REPORT_UNCERTAINTY_TYPE"] == "Category"
    assert en_translations["ReportTab"]["REPORT_MODEL_EQUATION"] == "Calibration Model Equation"


def test_zero_formatting_and_normalization():
    assert str(normalize_zero_decimal(Decimal("0E+27"))) == "0"
    assert format_zero_safe_str("0E+27") == "0"
    assert format_zero_safe_str("0E+9") == "0"
    assert format_zero_safe_str("-0E+27") == "0"
    assert format_zero_safe_str("0.00") == "0.00"
    assert format_zero_safe_str("-0.00") == "0.00"
    assert format_zero_safe_str(Decimal("0") / Decimal("1.732050808")) == "0"
    assert format_central_value_with_uncertainty(-0.0, 0.02) == "0.000"

    hw, std_u = calculate_type_b_uncertainty("0", "1.732050808")
    assert str(hw) == "0"
    assert str(std_u) == "0"


def test_effective_degrees_of_freedom_infinite_display():
    assert format_effective_degrees_of_freedom(1e99) == "Infinite"
    assert format_effective_degrees_of_freedom(1e100) == "Infinite"
    assert format_effective_degrees_of_freedom(float("inf")) == "Infinite"
    assert format_effective_degrees_of_freedom(20) == "20"


def test_divisor_symbolic_display():
    assert format_divisor_display("1.732050808", RECTANGULAR_DISTRIBUTION) == "√3"
    assert format_divisor_display("2.449489743", TRIANGULAR_DISTRIBUTION) == "√6"
    assert format_divisor_display("1.414213562", U_DISTRIBUTION) == "√2"
    assert format_divisor_display("2", NORMAL_DISTRIBUTION) == "2"


def test_variables_tab_shows_sqrt_divisor_but_keeps_numeric_model_value(qapp):
    class DummyParent(QWidget):
        def __init__(self):
            super().__init__()
            self.variables = ["X"]
            self.result_variables = []
            self.value_names = ["P1"]
            self.current_value_index = 0
            self.external_bindings = {}
            self.external_sources = {}
            self.value_references = None
            self.variable_values = {
                "X": {
                    "unit": "V",
                    "definition": "",
                    "type": "B",
                    "distribution": RECTANGULAR_DISTRIBUTION,
                    "divisor": "1.732050808",
                    "values": [
                        {
                            "central_value": "0E+27",
                            "half_width": "1",
                            "standard_uncertainty": "0E+9",
                            "degrees_of_freedom": "inf",
                            "divisor": "1.732050808",
                            "description": "",
                        }
                    ],
                }
            }

        def ensure_variable_initialized(self, name, is_result=False):
            pass

    parent = DummyParent()
    tab = VariablesTab(parent)
    tab.update_variable_list(parent.variables, parent.result_variables)
    item = tab.variable_list.item(0)
    tab.variable_list.setCurrentItem(item)

    assert tab.type_b_widgets["divisor"].text() == "√3"
    assert tab.type_b_widgets["central_value"].text() == "0"
    assert tab.type_b_widgets["standard_uncertainty"].text() == "0"
    assert parent.variable_values["X"]["divisor"] == "1.732050808"
    assert parent.variable_values["X"]["values"][0]["divisor"] == "1.732050808"


def test_uncertainty_calculation_and_report_tab_infinite_and_sqrt_divisor(qapp):
    class DummyEquationHandler:
        def __init__(self, parent):
            self.model_functions = {}

        def get_target_equation(self, result_var):
            return "Y = X"

        def get_variables_from_equation(self, expr):
            return ["X"]

        def calculate_sensitivity(self, expr, var, variables, handler):
            return 1.0

        def calculate_result_central_value(self, expr, variables, handler):
            return 0.0

    class DummyParent(QWidget):
        def __init__(self):
            super().__init__()
            self.last_equation = "Y = X"
            self.document_info = {}
            self.variables = ["Y", "X"]
            self.result_variables = ["Y"]
            self.value_names = ["P1"]
            self.current_value_index = 0
            self.correlation_coefficients = {}
            self.calculation_results = {}
            self.value_references = None
            self.point_attributes = {}
            self.model_functions = {}
            self.measurement_tables = {}
            self.regressions = {}
            self.variable_values = {
                "X": {
                    "unit": "V",
                    "type": "B",
                    "distribution": RECTANGULAR_DISTRIBUTION,
                    "divisor": "1.732050808",
                    "values": [
                        {
                            "central_value": "0E+27",
                            "half_width": "1",
                            "divisor": "1.732050808",
                            "standard_uncertainty": "0.577350269",
                            "degrees_of_freedom": "inf",
                            "description": "",
                        }
                    ],
                },
                "Y": {
                    "unit": "V",
                    "type": "result",
                    "values": [{}],
                },
            }

        def get_selected_result_variable(self):
            return "Y"

        def set_selected_result_variable(self, name):
            pass

        def ensure_variable_initialized(self, name, is_result=False):
            pass

    parent = DummyParent()
    calc_tab = UncertaintyCalculationTab(parent)
    calc_tab.equation_handler = DummyEquationHandler(parent)
    calc_tab.update_result_combo()
    calc_tab.update_value_combo()
    calc_tab.calculate_sensitivity_coefficients("Y = X")

    assert calc_tab.effective_degrees_of_freedom_label.text() == "Infinite"

    parent.uncertainty_calculation_tab = calc_tab
    report_tab = ReportTab(parent)
    report_tab.equation_handler = calc_tab.equation_handler
    report_tab.result_combo.addItem("Y")
    report_tab.result_combo.setCurrentIndex(0)
    html = report_tab.generate_report_html("Y = X")

    assert "<td>Infinite</td>" in html
    assert "<td>√3</td>" in html
    assert "0E+27" not in html


def test_budget_report_shows_infinite_df():
    project = {
        "last_equation": "Y = X",
        "variables": ["Y", "X"],
        "result_variables": ["Y"],
        "value_names": ["P1"],
        "variable_values": {
            "X": {
                "unit": "V",
                "type": "B",
                "distribution": RECTANGULAR_DISTRIBUTION,
                "divisor": "1.732050808",
                "values": [
                    {
                        "central_value": "1",
                        "half_width": "1",
                        "divisor": "1.732050808",
                        "standard_uncertainty": "0.577350269",
                        "degrees_of_freedom": "inf",
                    }
                ],
            },
            "Y": {"unit": "V", "type": "result", "values": [{}]},
        },
    }
    html = render_budget_report(project, "Y")
    assert "<td>Infinite</td>" in html
