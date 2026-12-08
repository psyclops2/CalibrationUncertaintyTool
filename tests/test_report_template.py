import pytest

try:
    from PySide6.QtWidgets import QApplication
    from src.tabs.report_tab import ReportTab
    from src.utils.translation_keys import (
        DESCRIPTION_LABEL,
        REPORT_CALCULATION_RESULT,
        REPORT_CALIBRATION_POINT,
        REPORT_DOCUMENT_INFO,
        REPORT_MODEL_EQUATION,
        REPORT_REVISION_HISTORY,
        REPORT_UNCERTAINTY_BUDGET,
        REPORT_VARIABLE_DETAILS,
        REPORT_VARIABLE_LIST,
    )
except ImportError:
    pytest.skip("PySide6 is not available", allow_module_level=True)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class _FakeLabel:
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


class _FakeTableItem:
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


class _FakeCalibrationTable:
    def __init__(self):
        self._rows = [["X", "10", "0.5", "10", "", "1", "0.5", "100%"]]

    def rowCount(self):
        return len(self._rows)

    def item(self, row, col):
        return _FakeTableItem(self._rows[row][col])


class _FakeCalcTab:
    def __init__(self):
        self.calibration_table = _FakeCalibrationTable()
        self.central_value_label = _FakeLabel("10 V")
        self.standard_uncertainty_label = _FakeLabel("0.5 V")
        self.effective_degrees_of_freedom_label = _FakeLabel("10")
        self.coverage_factor_label = _FakeLabel("2")
        self.expanded_uncertainty_label = _FakeLabel("1.0 V")
        self.evaluation_note_label = _FakeLabel("")

    def calculate_sensitivity_coefficients(self, equation):
        return None


def _make_report_tab(qapp):
    class DummyParent:
        pass

    parent = DummyParent()
    parent.last_equation = "Y = X"
    parent.document_info = {
        "document_number": "DOC-001",
        "document_name": "Template Test",
        "version_info": "1.0",
        "description_html": "<p>Test description</p>",
        "revision_history": "1.0,Initial,Tester,Checker,Approver,2026-12-08",
    }
    parent.variables = ["Y", "X"]
    parent.result_variables = ["Y"]
    parent.variable_values = {
        "Y": {"type": "result", "unit": "V", "definition": "Output", "values": [{}]},
        "X": {
            "type": "B",
            "unit": "V",
            "definition": "Input",
            "distribution": "normal_distribution",
            "divisor": "1",
            "values": [{"central_value": "10", "half_width": "1", "degrees_of_freedom": "10"}],
        },
    }
    parent.value_names = ["Point1"]
    parent.correlation_coefficients = {}
    parent.uncertainty_calculation_tab = _FakeCalcTab()

    tab = ReportTab()
    tab.parent = parent
    tab.result_combo.addItem("Y")
    tab.result_combo.setCurrentIndex(0)
    return tab


def test_report_default_template_renders_sections_in_default_order(qapp):
    tab = _make_report_tab(qapp)
    html = tab.generate_report_html("Y = X")

    doc_pos = html.index(tab.tr(REPORT_DOCUMENT_INFO))
    eq_pos = html.index(tab.tr(REPORT_MODEL_EQUATION))
    var_pos = html.index(tab.tr(REPORT_VARIABLE_LIST))
    pt_pos = html.index(f"{tab.tr(REPORT_CALIBRATION_POINT)}: Point1")
    result_pos = html.index(tab.tr(REPORT_CALCULATION_RESULT))
    budget_pos = html.index(tab.tr(REPORT_UNCERTAINTY_BUDGET))
    details_pos = html.index(tab.tr(REPORT_VARIABLE_DETAILS))
    rev_pos = html.index(tab.tr(REPORT_REVISION_HISTORY))

    assert doc_pos < eq_pos < var_pos < pt_pos < result_pos < budget_pos < details_pos < rev_pos


def test_report_custom_templates_can_reorder_and_omit_sections(qapp, tmp_path, monkeypatch):
    tab = _make_report_tab(qapp)
    (tmp_path / "document_custom.html").write_text(
        "<html><body><style>$css</style>"
        "$revision_history\n$calibration_points\n$document_info\n$model_equation"
        "</body></html>",
        encoding="utf-8",
    )
    (tmp_path / "point_custom.html").write_text(
        "$point_title\n$calculation_result\n$uncertainty_budget\n$variable_details",
        encoding="utf-8",
    )
    monkeypatch.setattr(tab, "_get_template_dir", lambda: tmp_path)

    html = tab.generate_report_html("Y = X")

    assert tab.tr(REPORT_VARIABLE_LIST) not in html

    rev_pos = html.index(tab.tr(REPORT_REVISION_HISTORY))
    pt_pos = html.index(f"{tab.tr(REPORT_CALIBRATION_POINT)}: Point1")
    doc_pos = html.index(tab.tr(REPORT_DOCUMENT_INFO))
    eq_pos = html.index(tab.tr(REPORT_MODEL_EQUATION))
    assert rev_pos < pt_pos < doc_pos < eq_pos

    result_pos = html.index(tab.tr(REPORT_CALCULATION_RESULT))
    budget_pos = html.index(tab.tr(REPORT_UNCERTAINTY_BUDGET))
    assert pt_pos < result_pos < budget_pos


def test_report_custom_template_supports_split_document_table_and_description(qapp, tmp_path, monkeypatch):
    tab = _make_report_tab(qapp)
    (tmp_path / "document_custom.html").write_text(
        "<html><body>$description\n$model_equation\n$document_table</body></html>",
        encoding="utf-8",
    )
    monkeypatch.setattr(tab, "_get_template_dir", lambda: tmp_path)

    html = tab.generate_report_html("Y = X")

    desc_pos = html.index(tab.tr(DESCRIPTION_LABEL))
    eq_pos = html.index(tab.tr(REPORT_MODEL_EQUATION))
    doc_pos = html.index(tab.tr(REPORT_DOCUMENT_INFO))
    assert desc_pos < eq_pos < doc_pos


def test_report_falls_back_when_template_dir_missing_or_empty(qapp, tmp_path, monkeypatch):
    tab = _make_report_tab(qapp)
    monkeypatch.setattr(tab, "_get_template_dir", lambda: tmp_path / "missing")
    html_missing = tab.generate_report_html("Y = X")
    assert tab.tr(REPORT_DOCUMENT_INFO) in html_missing
    assert tab.tr(REPORT_REVISION_HISTORY) in html_missing

    (tmp_path / "document.html").write_text("   \n", encoding="utf-8")
    monkeypatch.setattr(tab, "_get_template_dir", lambda: tmp_path)
    html_empty = tab.generate_report_html("Y = X")
    assert tab.tr(REPORT_DOCUMENT_INFO) in html_empty
    assert tab.tr(REPORT_REVISION_HISTORY) in html_empty


def test_report_display_uses_html_report_preview_matching_exported_html(qapp):
    from src.widgets.html_report_preview import HtmlReportPreview

    tab = _make_report_tab(qapp)
    assert isinstance(tab.report_display, HtmlReportPreview)

    class _EqHandler:
        def get_target_equation(self, result_var):
            return "Y = X"

    tab.equation_handler = _EqHandler()
    tab.generate_report(show_errors=False)

    assert tab._last_generated_html
    assert tab.report_display.toHtml() == tab._last_generated_html
    assert tab.report_display.web_view is not None
    assert "Point1" in tab.report_display.toPlainText()

    tab.report_display.setPlainText("Plain error message")
    assert tab.report_display.toPlainText() == "Plain error message"
    assert "Plain error message" in tab.report_display.toHtml()

    tab.report_display.clear()
    assert tab.report_display.toHtml() == ""
    assert tab.report_display.toPlainText() == ""
