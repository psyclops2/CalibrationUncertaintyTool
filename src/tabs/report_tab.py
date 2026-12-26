import csv
import datetime
import io
import os
import traceback
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sympy as sp
import numpy as np
import html as html_lib
import textwrap
import re
from string import Template
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QComboBox,
                             QPushButton, QFileDialog, QLabel, QMessageBox, QStackedWidget)
from PySide6.QtCore import Qt, Signal, Slot
from src.utils.equation_handler import EquationHandler
from src.utils.config_loader import use_calculation_config
from src.utils.value_handler import ValueHandler
from src.utils.uncertainty_calculator import UncertaintyCalculator
from src.tabs.base_tab import BaseTab
from src.utils.translation_keys import *
from src.utils.number_formatter import format_zero_safe_str
from src.utils.variable_utils import format_divisor_display, get_distribution_translation_key
from src.utils.equation_formatter import EquationFormatter
from src.utils.app_logger import log_error
from src.utils.markdown_renderer import render_markdown_to_html
from src.utils.image_assets import embed_report_images
from src.utils.quantity_notation import format_quantity_name
from src.utils.ui_translation import tr_ui
from src.widgets.html_report_preview import HtmlReportPreview
from src.widgets.print_preview import PrintPreview

class ReportTab(BaseTab):
    UNIT_PLACEHOLDER = '-'
    _FALLBACK_REPORT_CSS = textwrap.dedent("""\
        body { font-family: sans-serif; margin: 20px; background-color: #ffffff; color: #222222; }
        .container { max-width: 800px; margin: auto; }
        .title { font-size: 20px; font-weight: bold; margin-top: 28px; margin-bottom: 12px; border-bottom: 1.5px solid #999; padding-bottom: 5px; }
        .subtitle { font-size: 16px; font-weight: bold; margin-top: 16px; margin-bottom: 8px; color: #333; }
        h4 { font-size: 15px; font-weight: bold; margin-top: 18px; margin-bottom: 8px; padding-left: 8px; border-left: 3px solid #666; color: #222; }
        .calibration-point { margin-top: 24px; }
        .variable-detail { margin-bottom: 16px; padding-top: 4px; break-inside: avoid; page-break-inside: avoid; }
        .variable-heading { font-size: 14px; margin-bottom: 6px; }
        .variable-definition { font-weight: normal; color: #444; margin-left: 6px; }
        .variable-type-badge { display: inline-block; font-size: 11px; font-weight: normal; color: #444; background: #f0f0f0; border: 1px solid #d0d0d0; border-radius: 3px; padding: 1px 6px; margin-left: 8px; }
        table { width: 100%; border-collapse: collapse; margin-bottom: 20px; }
        .three-line, .three-line thead, .three-line tbody, .three-line tr, .three-line th, .three-line td { border: none !important; }
        .three-line th, .three-line td { padding: 8px; text-align: left; }
        .three-line .tl-first th, .three-line .tl-first td { border-top: 1.5px solid #222 !important; }
        .three-line .tl-header th, .three-line .tl-header td { border-bottom: 1px solid #666 !important; }
        .three-line .tl-last th, .three-line .tl-last td { border-bottom: 1.5px solid #222 !important; }
        .budget-table th:nth-child(3), .budget-table td:nth-child(3), .budget-table th:nth-child(4), .budget-table td:nth-child(4), .budget-table th:nth-child(5), .budget-table td:nth-child(5), .budget-table th:nth-child(7), .budget-table td:nth-child(7), .budget-table th:nth-child(8), .budget-table td:nth-child(8), .budget-table th:nth-child(9), .budget-table td:nth-child(9) { text-align: right; }
        .budget-summary-row td { font-weight: bold; border-top: 1px solid #666 !important; }
        .summary-table th:nth-child(n+2), .summary-table td:nth-child(n+2) { text-align: right; }
        .equation-cell { overflow-wrap: anywhere; word-break: break-word; }
        .not-calculated { color: #666; font-style: italic; margin: 6px 0 16px; }
        .document-end { text-align: center; margin-top: 28px; font-weight: bold; }
        .document-footer { margin-top: 16px; padding-top: 8px; border-top: 1px solid #ccc; font-size: 11px; color: #555; }
        .measurements-table th, .measurements-table td, .matrix-table td { text-align: right; }
        .equation { font-family: 'Times New Roman', serif; font-size: 16px; padding: 10px; border: 1px solid #ccc; margin-bottom: 20px; }
        .doc-table th { width: 180px; }
        .description-body { border: 1px solid #ddd; background: #fafafa; padding: 8px 10px; margin-bottom: 8px; }
        .revision-table { width: 100%; border-collapse: collapse; margin-top: 10px; }
        .revision-table th, .revision-table td { border: none; padding: 8px; text-align: left; }
        @page {
            @bottom-right {
                content: "Page " counter(page) " / " counter(pages);
                font-size: 9pt;
                color: #555;
            }
        }
        @media print {
            table, .variable-detail { break-inside: avoid; page-break-inside: avoid; }
            .title, h4 { break-after: avoid; page-break-after: avoid; }
        }
    """).strip()
    _FALLBACK_DOCUMENT_TEMPLATE = textwrap.dedent("""\
        <html>
        <head>
            <meta charset="utf-8">
            <title>$title</title>
            <style>
        $css
            </style>
        </head>
        <body>
        <div class="container">
        $document_info
        $model_equation
        $correlation_matrix
        $variable_list
        $calibration_summary
        $calibration_points
        $revision_history
        $document_footer
        </div>
        </body>
        </html>
    """)
    _FALLBACK_POINT_TEMPLATE = textwrap.dedent("""\
        <div class="calibration-point">
        $point_title
        $uncertainty_budget
        $calculation_result
        $output_covariance
        $variable_details
        </div>
    """)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self._last_generated_html = None

        
        # 繝ｦ繝ｼ繝・ぅ繝ｪ繝・ぅ繧ｯ繝ｩ繧ｹ縺ｮ蛻晄悄蛹・
        self.equation_handler = EquationHandler(parent)
        self.value_handler = ValueHandler(parent)
        self.uncertainty_calculator = UncertaintyCalculator(parent)
        self.equation_formatter = EquationFormatter(parent)

        self.setup_ui()

    def _get_unit(self, var_name):
        """Get unit for a variable."""
        try:
            if not self.parent:
                return ''

            var_info = self.parent.variable_values.get(var_name, {})
            unit = var_info.get('unit', '').strip()
            if unit:
                return unit

            value_index = getattr(self.value_handler, 'current_value_index', None)
            if isinstance(value_index, int):
                values = var_info.get('values', [])
                if 0 <= value_index < len(values):
                    return values[value_index].get('unit', '').strip()

            return ''
        except Exception:
            return ''

    @staticmethod
    def _format_with_unit(value_text, unit):
        """Append a unit to value text for display."""
        if not value_text or value_text in ['--', '-']:
            return value_text

        unit = unit.strip()
        if unit and value_text.rstrip().endswith(unit):
            return value_text

        display_unit = unit if unit else ReportTab.UNIT_PLACEHOLDER
        if value_text.rstrip().endswith(ReportTab.UNIT_PLACEHOLDER):
            return value_text

        return f"{value_text} {display_unit}"

    @staticmethod
    def _format_multiline_cell(text, placeholder='-'):
        """Escape multiline text for HTML table cells."""
        if text is None:
            return placeholder
        raw_text = str(text)
        if not raw_text.strip():
            return placeholder
        normalized = raw_text.replace('\r\n', '\n').replace('\r', '\n')
        escaped = html_lib.escape(normalized)
        return escaped.replace('\n', '<br>')

    @staticmethod
    def _to_display_text(value, placeholder='-'):
        if value is None:
            return placeholder
        text = str(value).strip()
        return text if text else placeholder

    @staticmethod
    def _build_cell_html(text, tag="td"):
        return f"<{tag}>{html_lib.escape(str(text))}</{tag}>"

    @staticmethod
    def _build_coverage_factor_cell_html(text, tag="td"):
        escaped = html_lib.escape(str(text))
        if escaped.endswith(" k"):
            escaped = f"{escaped[:-1]}<i>k</i>"
        return f"<{tag}>{escaped}</{tag}>"

    def _format_variable_name_html(self, name):
        """Format variable name like V_ref_stability to V<sub>ref_stability</sub>."""
        return format_quantity_name(str(name),getattr(self.parent,'model_notation','legacy'))

    def _build_variable_cell_html(self, name, tag="td"):
        return f"<{tag}>{self._format_variable_name_html(name)}</{tag}>"

    @staticmethod
    def _render_three_line_table(rows, header_row_indexes=None, table_classes="three-line"):
        if not rows:
            return f"<table class=\"{table_classes}\"><tbody></tbody></table>"

        header_set = set(header_row_indexes or [])
        last_index = len(rows) - 1
        rendered_rows = []
        for idx, row_cells in enumerate(rows):
            classes = []
            if idx == 0:
                classes.append("tl-first")
            elif idx == last_index:
                classes.append("tl-last")
            else:
                classes.append("tl-middle")
            if idx in header_set:
                classes.append("tl-header")
            rendered_rows.append(f"<tr class=\"{' '.join(classes)}\">{''.join(row_cells)}</tr>")

        return f"<table class=\"{table_classes}\"><tbody>{''.join(rendered_rows)}</tbody></table>"

    def _format_variable_heading_html(self, var_name, var_data):
        """Format heading with variable name, optional plain definition, and type badge."""
        parts = [f"<strong>{self._format_variable_name_html(var_name)}</strong>"]
        raw_def = str((var_data or {}).get('definition', '') or '')
        plain_def = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', raw_def)
        plain_def = re.sub(r'\s+', ' ', plain_def).strip()
        if plain_def:
            parts.append(f'<span class="variable-definition">— {html_lib.escape(plain_def)}</span>')
        var_type = (var_data or {}).get('type', '')
        if var_type:
            type_label = self.get_uncertainty_type_display(var_type, var_name)
            parts.append(f'<span class="variable-type-badge">{html_lib.escape(type_label)}</span>')
        return f'<div class="variable-heading">{"".join(parts)}</div>'

    def _format_measurements_table(self, measurements):
        raw = self._to_display_text(measurements, '')
        if not raw:
            return "<div>-</div>"
        normalized = raw.replace('，', ',').replace('\r', '\n')
        items = [part for part in re.split(r'[\s,\n]+', normalized) if part.strip()]
        if not items:
            return "<div>-</div>"
        table_rows = [[
            self._build_cell_html(self.tr(REPORT_MEASUREMENT_NUMBER), "th"),
            self._build_cell_html(self.tr(REPORT_VALUE), "th"),
        ]]
        table_rows.extend(
            [
                self._build_cell_html(idx + 1),
                self._build_cell_html(item),
            ]
            for idx, item in enumerate(items)
        )
        return self._render_three_line_table(
            table_rows,
            header_row_indexes={0},
            table_classes="three-line measurements-table",
        )

    def _format_two_row_table(self, headers, values):
        if not headers or not values or len(headers) != len(values):
            return "<div>-</div>"
        rows = [
            [self._build_cell_html(h, "th") for h in headers],
            [self._build_cell_html(v) for v in values],
        ]
        return self._render_three_line_table(rows, header_row_indexes={0})

    @staticmethod
    def _format_description_block(text, *, omit_empty=False):
        markdown_html = render_markdown_to_html(text or "")
        if omit_empty and not (markdown_html and markdown_html.strip()):
            return ""
        body = markdown_html if markdown_html else "-"
        return f'<div class="description-body">{body}</div>'

    @staticmethod
    def _format_markdown_inline_or_placeholder(text, placeholder='-'):
        markdown_html = render_markdown_to_html(text or "")
        return markdown_html if markdown_html else placeholder

    def retranslate_ui(self):
        """Retranslate UI text."""
        self.document_label.setText(tr_ui('文書の種類'))
        self.document_type.setItemText(0, tr_ui('不確かさ計算手順書'))
        self.document_type.setItemText(1, tr_ui('校正証明書'))
        for button, label in zip(self.certificate_buttons, (tr_ui('証明書情報…'), tr_ui('結果表の設定…'))):
            button.setText(label)
        self.browser_button.setText(tr_ui('ブラウザーで確認'))
        self.print_preview.retranslate_ui()
        self.result_label.setText(self.tr(RESULT_VARIABLE) + ":")
        self.generate_button.setText(self.tr(GENERATE_REPORT))
        self.save_button.setText(tr_ui('HTMLを保存') if self.document_type.currentData() == 'certificate' else self.tr(SAVE_REPORT))
        # 繝ｬ繝昴・繝医ｒ蜀咲函謌舌＠縺ｦ陦ｨ遉ｺ繧呈峩譁ｰ
        self.update_report_if_current(show_errors=False)
        
    def setup_ui(self):
        """Set up UI widgets."""

        main_layout = QVBoxLayout()
        document_row = QHBoxLayout()
        self.document_label = QLabel(tr_ui('文書の種類')); document_row.addWidget(self.document_label)
        self.document_type = QComboBox()
        self.document_type.addItem(tr_ui('不確かさ計算手順書'), 'procedure')
        self.document_type.addItem(tr_ui('校正証明書'), 'certificate'); document_row.addWidget(self.document_type)
        self.certificate_buttons = []
        for index, title in enumerate((tr_ui('証明書情報…'), tr_ui('結果表の設定…'))):
            button = QPushButton(title); button.clicked.connect(lambda _=False, page=index: self.edit_certificate(page))
            document_row.addWidget(button); self.certificate_buttons.append(button); button.hide()
        document_row.addStretch(); main_layout.addLayout(document_row)
        
        # 驕ｸ謚樣Κ蛻・・繝ｬ繧､繧｢繧ｦ繝・
        selection_layout = QHBoxLayout()
        
        # 險育ｮ礼ｵ先棡驕ｸ謚・
        self.result_combo = QComboBox()
        self.result_combo.currentTextChanged.connect(self.on_result_changed)
        self.result_label = QLabel(self.tr(RESULT_VARIABLE) + ":")
        selection_layout.addWidget(self.result_label)
        selection_layout.addWidget(self.result_combo)
        
        # 繝ｬ繝昴・繝育函謌舌・繧ｿ繝ｳ
        self.generate_button = QPushButton(self.tr(GENERATE_REPORT))
        self.generate_button.clicked.connect(self.generate_report)
        selection_layout.addWidget(self.generate_button)
        
        # 繝ｬ繝昴・繝井ｿ晏ｭ倥・繧ｿ繝ｳ
        self.save_button = QPushButton(self.tr(SAVE_REPORT))
        self.save_button.clicked.connect(self.save_report)
        selection_layout.addWidget(self.save_button)
        self.browser_button = QPushButton(tr_ui('ブラウザーで確認'))
        self.browser_button.clicked.connect(self.open_certificate_browser); self.browser_button.hide()
        selection_layout.addWidget(self.browser_button)
        
        selection_layout.addStretch()
        main_layout.addLayout(selection_layout)
        # 繝ｬ繝昴・繝郁｡ｨ遉ｺ驛ｨ蛻・
        self.report_display = HtmlReportPreview(self)
        self.print_preview = PrintPreview(self)
        self.preview_stack = QStackedWidget()
        self.preview_stack.addWidget(self.report_display)
        self.preview_stack.addWidget(self.print_preview)
        main_layout.addWidget(self.preview_stack)
        
        self.setLayout(main_layout)
        self.document_type.currentIndexChanged.connect(self.change_document_type)

    def change_document_type(self, *_):
        certificate = self.document_type.currentData() == 'certificate'
        self.result_label.setVisible(not certificate); self.result_combo.setVisible(not certificate)
        for button in self.certificate_buttons: button.setVisible(certificate)
        self.browser_button.setVisible(certificate)
        if not certificate:
            self.print_preview.clear()
            self.preview_stack.setCurrentWidget(self.report_display)
        self.save_button.setText(tr_ui('HTMLを保存') if certificate else self.tr(SAVE_REPORT))
        self._last_generated_html = None
        self.generate_report(show_errors=False)

    def edit_certificate(self, page=0):
        from src.dialogs.certificate_dialog import CertificateDialog
        dialog = CertificateDialog(self.parent, page)
        if dialog.exec():
            self.parent.uncertainty_calculation_tab.refresh_cmc_comparison()
            self.generate_report(show_errors=False)

    def certificate_html(self, *, require_identity=True):
        from src.utils.certificate import render_certificate
        if not self.parent.certificate:
            raise ValueError(tr_ui('証明書情報と結果表を設定してください。'))
        with use_calculation_config():
            project_path = self.parent.current_file_path
            base_dir = Path(project_path).resolve().parent if project_path else None
            return render_certificate(self.parent.get_save_data(), require_identity=require_identity, base_dir=base_dir)

    def show_certificate_error(self, error):
        self._last_generated_html = None
        self.print_preview.clear()
        self.preview_stack.setCurrentWidget(self.report_display)
        self.report_display.setPlainText(tr_ui('証明書を生成できません：{0}').format(str(error)))

    def open_certificate_browser(self):
        import tempfile
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        try:
            markup = self.certificate_html(require_identity=False)
            if not hasattr(self, '_certificate_browser_path'):
                handle, path = tempfile.mkstemp(suffix='.html', prefix='calibration-certificate-')
                os.close(handle); self._certificate_browser_path = path
            Path(self._certificate_browser_path).write_text(markup, encoding='utf-8')
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._certificate_browser_path))
        except Exception as error: self.show_certificate_error(error)

        
    def update_variable_list(self, variables=None, result_variables=None):
        """Refresh result variable list."""
        try:
            current_text = self.result_combo.currentText()
            target_result = None
            if hasattr(self.parent, 'get_selected_result_variable'):
                target_result = self.parent.get_selected_result_variable()
            if not target_result and current_text:
                target_result = current_text

            self.result_combo.blockSignals(True)
            self.result_combo.clear()
            
            # 蠑墓焚縺ｧ貂｡縺輔ｌ縺溷ｴ蜷医・縺昴ｌ繧剃ｽｿ逕ｨ
            if result_variables:

                self.result_combo.addItems(result_variables)
            # 隕ｪ繧ｦ繧｣繝ｳ繝峨え縺九ｉ險育ｮ礼ｵ先棡螟画焚繧貞叙蠕・
            elif hasattr(self.parent, 'result_variables'):
                result_vars = self.parent.result_variables

                self.result_combo.addItems(result_vars)
            else:
                pass

            if target_result:
                index = self.result_combo.findText(target_result)
                if index >= 0:
                    self.result_combo.setCurrentIndex(index)
            if self.result_combo.currentIndex() < 0 and self.result_combo.count() > 0:
                self.result_combo.setCurrentIndex(0)
            self.result_combo.blockSignals(False)

        except Exception as e:
            self.result_combo.blockSignals(False)
            log_error(f"螟画焚繝ｪ繧ｹ繝域峩譁ｰ繧ｨ繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            
    def on_result_changed(self, result_var):
        """Handle result variable change."""
        if not result_var:
            return
            
        try:
            combo_index = self.result_combo.findText(result_var)
            if combo_index >= 0:
                current_index = self.result_combo.currentIndex()
                if current_index != combo_index:
                    self.result_combo.blockSignals(True)
                    self.result_combo.setCurrentIndex(combo_index)
                    self.result_combo.blockSignals(False)
            if hasattr(self.parent, 'set_selected_result_variable'):
                self.parent.set_selected_result_variable(result_var)
            calc_tab = getattr(self.parent, 'uncertainty_calculation_tab', None)
            if calc_tab and hasattr(calc_tab, 'result_combo'):
                result_index = calc_tab.result_combo.findText(result_var)
                current_index = (
                    calc_tab.result_combo.currentIndex()
                    if hasattr(calc_tab.result_combo, 'currentIndex')
                    else None
                )
                if result_index >= 0 and current_index != result_index:
                    if hasattr(calc_tab.result_combo, 'blockSignals'):
                        calc_tab.result_combo.blockSignals(True)
                    calc_tab.result_combo.setCurrentIndex(result_index)
                    if hasattr(calc_tab.result_combo, 'blockSignals'):
                        calc_tab.result_combo.blockSignals(False)
                    if hasattr(calc_tab, 'on_result_changed'):
                        calc_tab.on_result_changed(result_var)
            self.update_report()
        except Exception as e:
            log_error(f"險育ｮ礼ｵ先棡螟画峩繧ｨ繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            
    def generate_report(self, *, show_errors=True):
        """Generate and display report HTML."""
        if self.document_type.currentData() == 'certificate':
            try:
                markup = self.certificate_html(require_identity=False)
                self._last_generated_html = markup
                self.preview_stack.setCurrentWidget(self.print_preview)
                self.print_preview.set_html(markup)
            except Exception as error: self.show_certificate_error(error)
            return
        try:

            
            # 驕ｸ謚槭＆繧後◆險育ｮ礼ｵ先棡螟画焚繧貞叙蠕・
            result_var = self.result_combo.currentText()
            if not result_var:
                self._last_generated_html = ""
                self.report_display.clear()
                return
                
            # 驕ｸ謚槭＆繧後◆險育ｮ礼ｵ先棡螟画焚縺ｮ蠑上ｒ蜿門ｾ・
            equation = self.equation_handler.get_target_equation(result_var)
            if not equation:
                self._last_generated_html = ""
                self.report_display.clear()
                return
                
            # 繝ｬ繝昴・繝医・HTML繧堤函謌・
            with use_calculation_config():
                html = self.generate_report_html(equation)
            self._last_generated_html = html
            
            # 繝ｬ繝昴・繝医ｒ陦ｨ遉ｺ
            self.report_display.setHtml(html)

            
        except Exception as e:
            log_error(f"繝ｬ繝昴・繝育函謌舌お繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            if show_errors:
                QMessageBox.warning(self, self.tr(SAVE_ERROR), self.tr(REPORT_SAVE_ERROR))
            


    def _get_template_dir(self):
        """Return the `templates/report/` directory under the project root."""
        try:
            return Path(__file__).resolve().parents[2] / "templates" / "report"
        except Exception:
            return None

    def _load_report_template(self, name, fallback):
        """Load `<name>_custom.html` if present, otherwise `<name>.html`, or fallback."""
        template_dir = self._get_template_dir()
        if template_dir:
            for filename in (f"{name}_custom.html", f"{name}.html"):
                path = Path(template_dir) / filename
                try:
                    if path.is_file():
                        content = path.read_text(encoding="utf-8-sig")
                        if content.strip():
                            return content
                except Exception as e:
                    log_error(f"Template read error ({path}): {str(e)}", details=traceback.format_exc())
        return fallback

    def _get_css_dir(self):
        """
        Return the `css/` directory under the project root.
        `report_tab.py` is under `src/tabs/`, so the project root is `.../src/..`.
        """
        try:
            return Path(__file__).resolve().parents[2] / "css"
        except Exception:
            return None

    @staticmethod
    def _read_text_file(path):
        try:
            return Path(path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""
        except Exception as e:
            log_error(f"CSS隱ｭ霎ｼ繧ｨ繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            return ""

    def _get_report_css(self):
        css_dir = self._get_css_dir()
        if not css_dir:
            return self._FALLBACK_REPORT_CSS

        default_css = self._read_text_file(css_dir / "default.css").strip()
        custom_css = self._read_text_file(css_dir / "custom.css").strip()

        combined = "\n\n".join([part for part in [default_css, custom_css] if part]).strip()
        return combined if combined else self._FALLBACK_REPORT_CSS

    def _get_model_equation_text(self):
        """Return the model equation text before dependency resolution."""
        equation_text = getattr(self.parent, 'last_equation', '') if self.parent else ''
        if not equation_text and self.parent and hasattr(self.parent, 'model_equation_tab'):
            equation_text = self.parent.model_equation_tab.equation_input.toPlainText().strip()
        return equation_text

    def _get_input_variable_names(self):
        variables = getattr(self.parent, 'variables', [])
        result_variables = getattr(self.parent, 'result_variables', [])
        if isinstance(variables, dict):
            variable_names = list(variables.keys())
        elif isinstance(variables, (list, tuple)):
            variable_names = list(variables)
        else:
            variable_names = []
        return [name for name in variable_names if name not in result_variables]

    @staticmethod
    def _read_correlation_value(matrix, row_var, col_var):
        if not isinstance(matrix, dict):
            return 0.0
        row_data = matrix.get(row_var, {})
        if not isinstance(row_data, dict):
            row_data = {}
        raw = row_data.get(col_var, None)
        if raw is None:
            reverse_row = matrix.get(col_var, {})
            if isinstance(reverse_row, dict):
                raw = reverse_row.get(row_var, 0.0)
            else:
                raw = 0.0
        try:
            return float(raw)
        except Exception:
            return 0.0

    @staticmethod
    def _format_matrix_number(value):
        return format(float(value), ".12g")

    def _build_correlation_matrix_html(self):
        input_variables = self._get_input_variable_names()
        if len(input_variables) < 2:
            return ""

        matrix = getattr(self.parent, 'correlation_coefficients', {})
        has_non_default_off_diagonal = False

        for row_index, row_var in enumerate(input_variables):
            for col_index, col_var in enumerate(input_variables):
                if row_index == col_index:
                    continue
                value = self._read_correlation_value(matrix, row_var, col_var)
                if not np.isclose(value, 0.0):
                    has_non_default_off_diagonal = True
                    break
            if has_non_default_off_diagonal:
                break

        if not has_non_default_off_diagonal:
            return ""

        table_rows = [[self._build_cell_html("", "th")] + [self._build_variable_cell_html(var, "th") for var in input_variables]]
        for row_index, row_var in enumerate(input_variables):
            row_cells = [self._build_variable_cell_html(row_var, "th")]
            for col_index, col_var in enumerate(input_variables):
                if row_index == col_index:
                    value = 1.0
                else:
                    value = self._read_correlation_value(matrix, row_var, col_var)
                row_cells.append(self._build_cell_html(self._format_matrix_number(value)))
            table_rows.append(row_cells)

        return (
            f'<div class="subtitle">{self.tr(CORRELATION_MATRIX_INPUT)}</div>'
            f"{self._render_three_line_table(table_rows, header_row_indexes={0}, table_classes='three-line matrix-table')}"
        )

    def generate_report_html(self, equation):
        """Build report HTML content."""
        try:
            result_var = self.result_combo.currentText()
            if not result_var or not equation:
                return ""

            document_info = getattr(self.parent, 'document_info', {}) or {}
            if hasattr(self.parent, 'document_info_tab'):
                document_info = self.parent.document_info_tab.get_document_info()

            doc_number = html_lib.escape(document_info.get('document_number', ''))
            doc_name = html_lib.escape(document_info.get('document_name', ''))
            version_info = html_lib.escape(document_info.get('version_info', ''))
            description_html = document_info.get('description_html', '') or ""
            description_display = description_html if description_html.strip() else "-"
            revision_rows = self.get_revision_rows(document_info)
            report_css = self._get_report_css()
            model_equation = self._get_model_equation_text() or equation
            doc_table_html = self._render_three_line_table(
                [
                    [self._build_cell_html(self.tr(DOCUMENT_NUMBER), "th"), self._build_cell_html(doc_number or "-")],
                    [self._build_cell_html(self.tr(DOCUMENT_NAME), "th"), self._build_cell_html(doc_name or "-")],
                    [self._build_cell_html(self.tr(VERSION_INFO), "th"), self._build_cell_html(version_info or "-")],
                ],
                table_classes="three-line doc-table",
            )

            document_table_section_html = (
                f'<div class="title">{self.tr(REPORT_DOCUMENT_INFO)}</div>\n{doc_table_html}'
            )
            description_section_html = (
                f'<div class="subtitle">{self.tr(DESCRIPTION_LABEL)}</div>\n'
                f'<div class="description-body">{description_display}</div>'
            )
            document_info_html = f"{document_table_section_html}\n{description_section_html}"
            model_equation_html = (
                f'<div class="title">{self.tr(REPORT_MODEL_EQUATION)}</div>\n'
                f'<div class="equation">{self.equation_formatter.format_equation(model_equation)}</div>'
            )
            correlation_matrix_html = self._build_correlation_matrix_html()

            # 螟画焚荳隕ｧ繝・・繝悶Ν
            variable_table_rows = [[
                self._build_cell_html(self.tr(REPORT_QUANTITY), "th"),
                self._build_cell_html(self.tr(REPORT_UNIT), "th"),
                self._build_cell_html(self.tr(REPORT_DEFINITION), "th"),
                self._build_cell_html(self.tr(REPORT_UNCERTAINTY_TYPE), "th"),
            ]]
            variables = getattr(self.parent, 'variables', [])
            # variables 縺ｯ繝ｪ繧ｹ繝医∪縺溘・霎樊嶌繧呈Φ螳壹☆繧九′縲√←縺｡繧峨〒繧ょｮ牙・縺ｫ謇ｱ縺医ｋ繧医≧豁｣隕丞喧
            if isinstance(variables, dict):
                variable_names = list(variables.keys())
            elif isinstance(variables, (list, tuple)):
                variable_names = list(variables)
            else:
                variable_names = []

            variable_values = getattr(self.parent, 'variable_values', {})
            if not isinstance(variable_values, dict):
                variable_values = {}

            def get_variable_data(name):
                data = variable_values.get(name, {})
                return data if isinstance(data, dict) else {}

            definition_images = []
            for var_name in variable_names:
                var_data = get_variable_data(var_name)
                unit = var_data.get('unit', '') or self.UNIT_PLACEHOLDER
                definition = self._format_markdown_inline_or_placeholder(var_data.get('definition', ''))
                images = re.findall(r'<img\b[^>]*src="asset:[0-9a-f]{64}"[^>]*>', definition)
                if images:
                    definition_images.append((var_name, images))
                    for image in images:
                        definition = definition.replace(image, html_lib.escape(tr_ui('（添付図は表の下）')))
                uncertainty_type = self.get_uncertainty_type_display(var_data.get('type', ''), var_name)
                safe_unit = html_lib.escape(str(unit))
                variable_table_rows.append([
                    self._build_variable_cell_html(var_name),
                    f"<td>{safe_unit}</td>",
                    f"<td>{definition}</td>",
                    f"<td>{uncertainty_type}</td>",
                ])
            variable_list_parts = [
                f'<div class="title">{self.tr(REPORT_VARIABLE_LIST)}</div>',
                self._render_three_line_table(variable_table_rows, header_row_indexes={0}),
            ]
            if definition_images:
                variable_list_parts.append(f'<div class="subtitle">{html_lib.escape(tr_ui("変数の添付図"))}</div>')
            for name, images in definition_images:
                variable_list_parts.append(
                    '<div class="variable-detail">'
                    f'<div class="variable-heading"><strong>{self._format_variable_name_html(name)}</strong></div>'
                    f'<div class="description-body">{"<br/>".join(images)}</div>'
                    '</div>'
                )
            variable_list_html = "\n".join(variable_list_parts)

            # 蝗槫ｸｰ繝｢繝・Ν荳隕ｧ繧ｻ繧ｯ繧ｷ繝ｧ繝ｳ
            point_names = getattr(self.parent, 'value_names', [])
            calc_tab = getattr(self.parent, 'uncertainty_calculation_tab', None)
            if calc_tab and hasattr(calc_tab, 'result_combo'):
                result_index = calc_tab.result_combo.findText(result_var)
                if result_index >= 0:
                    if hasattr(calc_tab.result_combo, 'blockSignals'):
                        calc_tab.result_combo.blockSignals(True)
                    try:
                        calc_tab.result_combo.setCurrentIndex(result_index)
                    finally:
                        if hasattr(calc_tab.result_combo, 'blockSignals'):
                            calc_tab.result_combo.blockSignals(False)
                if hasattr(calc_tab, 'on_result_changed'):
                    calc_tab.on_result_changed(result_var)

            formatted_equation = None
            original_point_index = getattr(self.parent, 'current_value_index', 0)
            original_calc_point_index = None
            original_calc_combo_index = None
            if calc_tab and hasattr(calc_tab, 'value_handler'):
                original_calc_point_index = calc_tab.value_handler.current_value_index
            if calc_tab and hasattr(calc_tab, 'value_combo') and hasattr(calc_tab.value_combo, 'currentIndex'):
                original_calc_combo_index = calc_tab.value_combo.currentIndex()

            point_template = self._load_report_template("point", self._FALLBACK_POINT_TEMPLATE)
            point_blocks = []
            summary_rows = []

            for idx, point_name in enumerate(point_names):
                self.value_handler.current_value_index = idx
                point_title_html = f'<div class="title">{self.tr(REPORT_CALIBRATION_POINT)}: {point_name}</div>'
                variable_detail_blocks = []

                # Per-variable details
                for var_name in variable_names:
                    if var_name in self.parent.result_variables:
                        continue
                    item_parts = []
                    try:
                        var_data = get_variable_data(var_name)
                        item_parts.append(self._format_variable_heading_html(var_name, var_data))
                        uncertainty_type = var_data.get('type', '')
                        values_list = var_data.get('values', [])
                        if not isinstance(values_list, list):
                            values_list = []
                        value_item = values_list[idx] if idx < len(values_list) else None
                        if not isinstance(value_item, dict):
                            value_item = {}
                        if value_item.get('input_source'):
                            try:
                                from src.utils.input_sources import source_packet
                                packet = source_packet(self.parent,var_name,idx)
                                value_item.update(central_value=str(packet['mean']),standard_uncertainty=str(packet['u']),degrees_of_freedom=str(packet['df']))
                                item_parts.append(self._format_description_block(tr_ui('入力元：')+packet['label']+'\n'+packet['note']))
                            except Exception as error:
                                item_parts.append(self._format_description_block(tr_ui('入力元を評価できません：')+str(error)))
                                variable_detail_blocks.append('<div class="variable-detail">\n' + '\n'.join(item_parts) + '\n</div>')
                                continue

                        unit = self._to_display_text(var_data.get('unit', ''), self.UNIT_PLACEHOLDER)
                        central_value = self._to_display_text(format_zero_safe_str(value_item.get('central_value', '-')))
                        central_with_unit = f"{html_lib.escape(central_value)} {html_lib.escape(unit)}"

                        if uncertainty_type == 'A':
                            standard_uncertainty = self._to_display_text(self._format_detail_number(value_item.get('standard_uncertainty', '-')))
                            degrees_of_freedom = self._to_display_text(value_item.get('degrees_of_freedom', '-'))
                            desc_html = self._format_description_block(value_item.get('description', ''), omit_empty=True)
                            if desc_html:
                                item_parts.append(desc_html)
                            item_parts.append(self._format_two_row_table(
                                [self.tr(REPORT_CENTRAL_VALUE), self.tr(REPORT_UNIT), self.tr(REPORT_STANDARD_UNCERTAINTY), self.tr(REPORT_DOF)],
                                [central_value, unit, standard_uncertainty, degrees_of_freedom],
                            ))
                            if not value_item.get('input_source'):
                                item_parts.append(self._format_measurements_table(value_item.get('measurements', '')))
                            if 'evaluation_mode' in value_item and not value_item.get('input_source'):
                                from src.utils.variable_utils import TYPE_A_MODES
                                method = tr_ui(TYPE_A_MODES[value_item['evaluation_mode']])
                                if value_item['evaluation_mode'] == 'pooled':
                                    method += (' / s=' + str(value_item.get('pooled_standard_deviation', '')) +
                                               ' / ν=' + str(value_item.get('pooled_degrees_of_freedom', '')))
                                item_parts.append(self._format_description_block(tr_ui('Type A評価：') + method + '\n' +
                                                                       value_item.get('evaluation_note', '')))
                        elif uncertainty_type == 'B':
                            half_width = self._to_display_text(format_zero_safe_str(value_item.get('half_width', '-')))
                            distribution = var_data.get('distribution', '')
                            distribution_key = get_distribution_translation_key(distribution)
                            distribution_label = self.tr(distribution_key) if distribution_key else self._to_display_text(distribution, '-')
                            raw_divisor = value_item.get('divisor', var_data.get('divisor', ''))
                            divisor = self._to_display_text(format_divisor_display(raw_divisor, distribution))
                            degrees_of_freedom = self._to_display_text(value_item.get('degrees_of_freedom', '-'))
                            desc_html = self._format_description_block(value_item.get('description', ''), omit_empty=True)
                            if desc_html:
                                item_parts.append(desc_html)
                            item_parts.append(self._format_two_row_table(
                                [self.tr(REPORT_CENTRAL_VALUE), self.tr(REPORT_UNIT), self.tr(HALF_WIDTH), self.tr(REPORT_DISTRIBUTION), self.tr(DIVISOR), self.tr(REPORT_DOF)],
                                [central_value, unit, half_width, distribution_label, divisor, degrees_of_freedom],
                            ))
                        elif uncertainty_type == 'fixed':
                            desc_html = self._format_description_block(value_item.get('description', ''), omit_empty=True)
                            if desc_html:
                                item_parts.append(desc_html)
                            item_parts.append(self._format_two_row_table(
                                [self.tr(REPORT_CENTRAL_VALUE), self.tr(REPORT_UNIT)],
                                [central_value, unit],
                            ))
                        else:
                            item_parts.append("<div>-</div>")
                    except Exception:
                        item_parts.append("<div>-</div>")
                    variable_detail_blocks.append('<div class="variable-detail">\n' + '\n'.join(item_parts) + '\n</div>')
                variable_details_html = (
                    f"<h4>{self.tr(REPORT_VARIABLE_DETAILS)}</h4>\n" + "\n".join(variable_detail_blocks)
                    if variable_detail_blocks
                    else ""
                )

                # 荳咲｢ｺ縺九＆縺ｮ繝舌ず繧ｧ繝・ヨ・郁ｨ育ｮ励ち繝悶°繧牙叙蠕暦ｼ・
                budget_parts = [f'<h4>{self.tr(REPORT_UNCERTAINTY_BUDGET)}</h4>']
                result_parts = []
                covariance_parts = []
                if calc_tab:
                    if hasattr(calc_tab, 'value_handler'):
                        calc_tab.value_handler.current_value_index = idx
                    if hasattr(calc_tab, 'calculate_sensitivity_coefficients'):
                        calc_tab.calculate_sensitivity_coefficients(equation)
                    elif hasattr(calc_tab, 'value_combo'):
                        if hasattr(calc_tab.value_combo, 'setCurrentIndex'):
                            calc_tab.value_combo.setCurrentIndex(idx)
                        if hasattr(calc_tab, 'on_value_changed'):
                            calc_tab.on_value_changed(idx)
                    budget = []
                    for i in range(calc_tab.calibration_table.rowCount()):
                        variable_name = calc_tab.calibration_table.item(i, 0).text() if calc_tab.calibration_table.item(i, 0) else '-'
                        unit = self._get_unit(variable_name)
                        var_type_raw = self.parent.variable_values.get(variable_name, {}).get('type', '') if variable_name else ''
                        var_type_display = self.get_uncertainty_type_display(var_type_raw, variable_name) or '-'
                        dist_raw = self.value_handler.get_distribution(variable_name) if variable_name else ''
                        dist_key = get_distribution_translation_key(dist_raw)
                        dist_display = (self.tr(dist_key) if dist_key else self._to_display_text(dist_raw, '-')) or '-'
                        budget.append({
                            'variable': variable_name,
                            'type': var_type_display,
                            'central_value': self._format_with_unit(
                                calc_tab.calibration_table.item(i, 1).text() if calc_tab.calibration_table.item(i, 1) else '-',
                                unit,
                            ),
                            'standard_uncertainty': self._format_with_unit(
                                calc_tab.calibration_table.item(i, 2).text() if calc_tab.calibration_table.item(i, 2) else '-',
                                unit,
                            ),
                            'dof': calc_tab.calibration_table.item(i, 3).text() if calc_tab.calibration_table.item(i, 3) else '-',
                            'distribution': dist_display,
                            'sensitivity': calc_tab.calibration_table.item(i, 5).text() if calc_tab.calibration_table.item(i, 5) else '-',
                            'contribution': calc_tab.calibration_table.item(i, 6).text() if calc_tab.calibration_table.item(i, 6) else '-',
                            'contribution_rate': calc_tab.calibration_table.item(i, 7).text() if calc_tab.calibration_table.item(i, 7) else '-'
                        })
                    central_label_text = calc_tab.central_value_label.text()
                    combined_label_text = calc_tab.standard_uncertainty_label.text()
                    eff_dof_label_text = calc_tab.effective_degrees_of_freedom_label.text()
                    coverage_label_text = calc_tab.coverage_factor_label.text()
                    expanded_label_text = calc_tab.expanded_uncertainty_label.text()

                    summary_rows.append([
                        self._build_cell_html(point_name),
                        self._build_cell_html(central_label_text),
                        self._build_cell_html(combined_label_text),
                        self._build_cell_html(coverage_label_text),
                        self._build_cell_html(expanded_label_text),
                    ])

                    if budget:
                        budget_rows = [[
                            self._build_cell_html(self.tr(REPORT_FACTOR), "th"),
                            self._build_cell_html(self.tr(REPORT_UNCERTAINTY_TYPE), "th"),
                            self._build_cell_html(self.tr(REPORT_CENTRAL_VALUE), "th"),
                            self._build_cell_html(self.tr(REPORT_STANDARD_UNCERTAINTY), "th"),
                            self._build_cell_html(self.tr(REPORT_DOF), "th"),
                            self._build_cell_html(self.tr(REPORT_DISTRIBUTION), "th"),
                            self._build_cell_html(self.tr(REPORT_SENSITIVITY), "th"),
                            self._build_cell_html(self.tr(REPORT_CONTRIBUTION), "th"),
                            self._build_cell_html(self.tr(REPORT_CONTRIBUTION_RATE), "th"),
                        ]]
                        for item in budget:
                            budget_rows.append([
                                self._build_variable_cell_html(item['variable']),
                                self._build_cell_html(item['type']),
                                self._build_cell_html(item['central_value']),
                                self._build_cell_html(item['standard_uncertainty']),
                                self._build_cell_html(item['dof']),
                                self._build_cell_html(item['distribution']),
                                self._build_cell_html(item['sensitivity']),
                                self._build_cell_html(item['contribution']),
                                self._build_cell_html(item['contribution_rate']),
                            ])
                        budget_parts.append(self._render_three_line_table(
                            budget_rows,
                            header_row_indexes={0},
                            table_classes="three-line budget-table",
                        ))
                    else:
                        budget_parts.append(
                            f'<p class="not-calculated">{html_lib.escape(tr_ui("未計算（入力データ未了）"))}</p>'
                        )

                    # Calculation result
                    result_parts.append(f"<h4>{self.tr(REPORT_CALCULATION_RESULT)}</h4>")
                    if formatted_equation is None:
                        formatted_equation = self.equation_formatter.format_equation(equation)
                    coverage_prob_note = self._format_coverage_probability_note(result_var)
                    result_rows = [
                        [self._build_cell_html(self.tr(REPORT_ITEM), "th"), self._build_cell_html(self.tr(REPORT_VALUE), "th")],
                        [self._build_cell_html(self.tr(REPORT_EQUATION)), f'<td class="equation-cell">{formatted_equation}</td>'],
                        [self._build_cell_html(self.tr(REPORT_CENTRAL_VALUE)), self._build_cell_html(central_label_text)],
                        [self._build_cell_html(self.tr(REPORT_COMBINED_UNCERTAINTY)), self._build_cell_html(combined_label_text)],
                        [self._build_cell_html(self.tr(REPORT_EFFECTIVE_DOF)), self._build_cell_html(eff_dof_label_text)],
                        [self._build_coverage_factor_cell_html(self.tr(REPORT_COVERAGE_FACTOR)), self._build_cell_html(f"{coverage_label_text}{coverage_prob_note}")],
                        [self._build_cell_html(self.tr(REPORT_EXPANDED_UNCERTAINTY)), self._build_cell_html(expanded_label_text)],
                    ]
                    result_parts.append(self._render_three_line_table(result_rows, header_row_indexes={0}))
                    if hasattr(calc_tab,'evaluation_note_label') and calc_tab.evaluation_note_label.text():
                        result_parts.append(self._format_description_block(calc_tab.evaluation_note_label.text()))
                    point_value = self.parent.variable_values.get(result_var,{}).get('values',[])
                    if idx < len(point_value) and point_value[idx].get('include_output_covariance',False):
                        try:
                            from src.utils.output_covariance import evaluate_outputs
                            import math
                            names,covariance,correlation = evaluate_outputs(self.parent,idx)
                            for title,matrix in ((tr_ui('出力間の共分散（行の単位 × 列の単位）'),covariance),(tr_ui('出力間の相関係数'),correlation)):
                                covariance_parts.append('<h4>'+html_lib.escape(title)+'</h4>')
                                rows = [[self._build_cell_html('','th')]+[self._build_cell_html(name+' ['+self.parent.variable_values[name].get('unit','')+']','th') for name in names]]
                                for i,name in enumerate(names):
                                    rows.append([self._build_cell_html(name)]+[self._build_cell_html(f'{float(matrix[i,j]):.8g}' if math.isfinite(float(matrix[i,j])) else tr_ui('未定義（u=0）')) for j in range(len(names))])
                                covariance_parts.append(self._render_three_line_table(rows,header_row_indexes={0},table_classes="three-line matrix-table"))
                        except Exception as error:
                            covariance_parts.append(self._format_description_block(tr_ui('出力間の共分散を評価できません：')+str(error)))

                point_blocks.append(Template(point_template).safe_substitute(
                    point_title=point_title_html,
                    variable_details=variable_details_html,
                    uncertainty_budget="\n".join(budget_parts),
                    calculation_result="\n".join(result_parts),
                    output_covariance="\n".join(covariance_parts),
                ))

            self.value_handler.current_value_index = original_point_index
            if calc_tab and hasattr(calc_tab, 'value_handler') and original_calc_point_index is not None:
                calc_tab.value_handler.current_value_index = original_calc_point_index
            if hasattr(self.parent, 'current_value_index'):
                self.parent.current_value_index = original_point_index
            if calc_tab and hasattr(calc_tab, 'value_combo') and original_calc_combo_index is not None:
                if hasattr(calc_tab.value_combo, 'blockSignals'):
                    calc_tab.value_combo.blockSignals(True)
                try:
                    calc_tab.value_combo.setCurrentIndex(original_calc_combo_index)
                finally:
                    if hasattr(calc_tab.value_combo, 'blockSignals'):
                        calc_tab.value_combo.blockSignals(False)
            if calc_tab and hasattr(calc_tab, 'calculate_sensitivity_coefficients'):
                calc_tab.calculate_sensitivity_coefficients(equation)

            revision_parts = [f'<div class="title">{self.tr(REPORT_REVISION_HISTORY)}</div>']
            revision_table_rows = [[
                self._build_cell_html(self.tr(REVISION_VERSION), "th"),
                self._build_cell_html(self.tr(REVISION_DESCRIPTION), "th"),
                self._build_cell_html(self.tr(REVISION_AUTHOR), "th"),
                self._build_cell_html(self.tr(REVISION_CHECKER), "th"),
                self._build_cell_html(self.tr(REVISION_APPROVER), "th"),
                self._build_cell_html(self.tr(REVISION_DATE), "th"),
            ]]
            if revision_rows:
                for row in revision_rows:
                    revision_table_rows.append([
                        self._build_cell_html(row.get('version', '') or '-'),
                        self._build_cell_html(row.get('description', '') or '-'),
                        self._build_cell_html(row.get('author', '') or '-'),
                        self._build_cell_html(row.get('checker', '') or '-'),
                        self._build_cell_html(row.get('approver', '') or '-'),
                        self._build_cell_html(row.get('date', '') or '-'),
                    ])
            else:
                revision_table_rows.append([f"<td colspan=\"6\">-</td>"])
            revision_parts.append(self._render_three_line_table(
                revision_table_rows,
                header_row_indexes={0},
                table_classes="three-line revision-table",
            ))
            revision_history_html = "\n".join(revision_parts)

            calibration_summary_html = ""
            if summary_rows:
                summary_prob_note = self._format_coverage_probability_note(result_var)
                summary_header = [
                    self._build_cell_html(tr_ui('校正点'), "th"),
                    self._build_cell_html(self.tr(REPORT_CENTRAL_VALUE), "th"),
                    self._build_cell_html(self.tr(REPORT_COMBINED_UNCERTAINTY), "th"),
                    self._build_coverage_factor_cell_html(self.tr(REPORT_COVERAGE_FACTOR), "th"),
                    self._build_cell_html(f"{self.tr(REPORT_EXPANDED_UNCERTAINTY)}{summary_prob_note}", "th"),
                ]
                calibration_summary_html = (
                    f'<div class="title">{html_lib.escape(tr_ui("校正点サマリー"))}</div>\n'
                    + self._render_three_line_table(
                        [summary_header, *summary_rows],
                        header_row_indexes={0},
                        table_classes="three-line summary-table",
                    )
                )

            document_footer_html = self._build_document_footer_html()

            document_template = self._load_report_template("document", self._FALLBACK_DOCUMENT_TEMPLATE)
            rendered_html = Template(document_template).safe_substitute(
                title=self.tr(REPORT_TITLE_HTML),
                css=report_css,
                document_info=document_info_html,
                document_table=document_table_section_html,
                description=description_section_html,
                model_equation=model_equation_html,
                correlation_matrix=correlation_matrix_html,
                variable_list=variable_list_html,
                calibration_summary=calibration_summary_html,
                calibration_points="\n".join(point_blocks),
                revision_history=revision_history_html,
                document_footer=document_footer_html,
            )
            return embed_report_images(rendered_html, getattr(self.parent, 'image_assets', {}))

        except Exception as e:
            log_error(f"HTML逕滓・繧ｨ繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            return self.tr(HTML_GENERATION_ERROR)

    @staticmethod
    def _format_detail_number(value, placeholder='-'):
        text = format_zero_safe_str(value)
        if text is None:
            return placeholder
        text = str(text).strip()
        if not text or text == placeholder:
            return placeholder
        try:
            decimal_value = Decimal(text)
        except (InvalidOperation, ValueError):
            return text
        if not decimal_value.is_finite():
            return text
        # Trim overly long unrounded decimals (e.g. 28-digit Decimal strings) to 6 significant digits.
        digits_only = ''.join(ch for ch in text.split('e')[0].split('E')[0] if ch.isdigit()).lstrip('0')
        if len(digits_only) > 6:
            return format_zero_safe_str(f"{float(decimal_value):.6g}")
        return text

    def _format_coverage_probability_note(self, result_var):
        try:
            from src.utils.coverage import coverage_probability, output_coverage_settings
            var_info = getattr(self.parent, 'variable_values', {}).get(result_var, {})
            settings = output_coverage_settings(var_info if isinstance(var_info, dict) else {})
            prob = coverage_probability(settings)
            if prob is None:
                return ""
            pct = f"{prob * 100:g}%"
            return f"（{tr_ui('信頼の水準 約')}{pct}）"
        except Exception:
            return ""

    def _build_document_footer_html(self):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        current_path = getattr(self.parent, "current_file_path", None)
        source_name = Path(current_path).name if current_path else tr_ui("未保存")
        end_label = html_lib.escape(tr_ui("以上"))
        footer_text = html_lib.escape(
            f"Calibration Uncertainty Tool v1.00.01 | {tr_ui('生成日時')}: {timestamp} | {tr_ui('元ファイル')}: {source_name}"
        )
        return (
            f'<div class="document-end">{end_label}</div>\n'
            f'<div class="document-footer">{footer_text}</div>'
        )

    def get_revision_rows(self, document_info):
        """Get parsed revision rows."""
        if hasattr(self.parent, 'document_info_tab'):
            return self.parent.document_info_tab.parse_revision_history()
        if isinstance(document_info, dict):
            return self.parse_revision_history_text(document_info.get('revision_history', ''))
        return []

    def parse_revision_history_text(self, text):
        rows = []
        reader = csv.reader(io.StringIO(text or ""))
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            version, description, author, checker, approver, date = (
                row + ["", "", "", "", "", ""]
            )[:6]
            rows.append({
                'version': version.strip(),
                'description': description.strip(),
                'author': author.strip(),
                'checker': checker.strip(),
                'approver': approver.strip(),
                'date': date.strip()
            })
        return rows

    def update_report_if_current(self, *, show_errors=True):
        """Refresh the preview when the report tab is selected."""
        if self.parent.tab_widget.currentWidget() is self:
            self.update_report(show_errors=show_errors)

    def update_report(self, *, show_errors=True):
        """Regenerate the report from the current project."""
        self.generate_report(show_errors=show_errors)

    def save_html_to_file(self, html, file_name):
        """Save report HTML to file."""
        try:
            with open(file_name, 'w', encoding='utf-8') as f:
                f.write(html)

            QMessageBox.information(self, self.tr(SAVE_SUCCESS), self.tr(REPORT_SAVED))
        except Exception as e:
            log_error(f"繝輔ぃ繧､繝ｫ菫晏ｭ倥お繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            QMessageBox.warning(self, self.tr(SAVE_ERROR), self.tr(FILE_SAVE_ERROR))

    def get_uncertainty_type_display(self, type_code, var_name=None):
        """Convert uncertainty type code to display text."""
        # 險育ｮ礼ｵ先棡螟画焚縺ｮ蝣ｴ蜷医・縲瑚ｨ育ｮ礼ｵ先棡縲阪→陦ｨ遉ｺ
        if var_name and hasattr(self.parent, 'result_variables') and var_name in self.parent.result_variables:
            return self.tr(CALCULATION_RESULT_DISPLAY)
            
        type_map = {
            'A': self.tr(TYPE_A_DISPLAY),
            'B': self.tr(TYPE_B_DISPLAY),
            'fixed': self.tr(FIXED_VALUE_DISPLAY),
        }
        return type_map.get(type_code, self.tr(UNKNOWN_TYPE))

    def save_report(self):
        """Save current report HTML."""
        if self.document_type.currentData() == 'certificate':
            try: html = self.certificate_html(require_identity=True)
            except Exception as error:
                self.show_certificate_error(error); return
            file_name, _ = QFileDialog.getSaveFileName(self, self.tr(SAVE_REPORT_DIALOG_TITLE), '', 'HTML File (*.html)')
            if file_name: self.save_html_to_file(html, file_name)
            return
        html = self._last_generated_html or self.report_display.toHtml()
        file_name, _ = QFileDialog.getSaveFileName(self, self.tr(SAVE_REPORT_DIALOG_TITLE), "", "HTML File (*.html);;All Files (*)")
        if file_name:
            self.save_html_to_file(html, file_name)
