from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QComboBox, QTableWidget, QTableWidgetItem, QHeaderView,
                             QGroupBox, QFormLayout, QDoubleSpinBox,
                             QAbstractItemView, QPushButton, QDialog)
from PySide6.QtCore import Qt, Signal, Slot
from pathlib import Path
import traceback

from src.utils.cmc import CertificateCMC, expanded_uncertainties, reported_coverage_factor
from src.utils.equation_handler import EquationHandler
from src.utils.config_loader import use_calculation_config
from src.utils.ui_translation import tr_ui
from src.utils.value_handler import ValueHandler
from src.utils.uncertainty_calculator import UncertaintyCalculator
from src.utils.number_formatter import (
    format_central_value_with_uncertainty,
    format_effective_degrees_of_freedom,
    format_standard_uncertainty,
    format_expanded_uncertainty,
    format_contribution_rate,
    format_coverage_factor,
    format_number_str,
    format_zero_safe_str,
)
from src.tabs.base_tab import BaseTab
from src.utils.translation_keys import *
from src.utils.variable_utils import get_distribution_translation_key
from src.utils.app_logger import log_error
from src.utils.budget_error_utils import (
    to_budget_float,
    summarize_budget_issues,
    detect_zero_denominator_terms,
    build_zero_denominator_hint,
)

class UncertaintyCalculationTab(BaseTab):
    UNIT_PLACEHOLDER = '-'

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self._updating_table = False  # Flag to prevent recursive updates
        self._last_budget_error_message = None

        if self.parent:
            pass

        # ユーティリティクラスの初期化
        self.equation_handler = EquationHandler(parent)
        self.value_handler = ValueHandler(parent)
        self.uncertainty_calculator = UncertaintyCalculator(parent)

        self.setup_ui()

    def _get_unit(self, var_name):
        """変数の単位を取得（校正点ごとの単位があればそれも参照）"""
        try:
            if not self.parent:
                return ''

            var_info = self.parent.variable_values.get(var_name, {})
            unit = var_info.get('unit', '').strip()
            if unit:
                return unit

            # 校正点ごとに単位が保存されている場合は現在の校正点の単位を使用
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
        """値に単位を付与して表示用文字列を返す（値や単位が空の場合はそのまま）"""
        if not value_text or value_text in ['--', '-']:
            return value_text

        unit = unit.strip()

        # すでに同じ単位やプレースホルダーが付いている場合は重ね付けしない
        if unit and value_text.rstrip().endswith(unit):
            return value_text
        if value_text.rstrip().endswith(UncertaintyCalculationTab.UNIT_PLACEHOLDER):
            return value_text

        display_unit = unit if unit else UncertaintyCalculationTab.UNIT_PLACEHOLDER
        return f"{value_text} {display_unit}"

    def _set_display_only_item(self, row, column, value_text, unit):
        """表示専用セルを設定する共通関数（単位付与を一元化）"""
        display_text = "--" if value_text in [None, ""] else str(value_text)
        display_text = self._format_with_unit(display_text, unit)
        item = QTableWidgetItem(display_text)
        item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
        self.calibration_table.setItem(row, column, item)

    def _clear_calculation_display(self):
        """Clear table/result labels to avoid showing stale values."""
        if hasattr(self, 'result_combo') and hasattr(self.parent, 'calculation_results'):
            index = self.value_handler.current_value_index
            if 0 <= index < len(self.parent.value_names):
                self.parent.calculation_results.get(self.result_combo.currentText(), {}).pop(
                    self.parent.value_names[index], None)
        if hasattr(self, 'evaluation_note_label'):
            self.evaluation_note_label.clear(); self.evaluation_note_label.hide()
        self.calibration_table.setRowCount(0)
        self.central_value_label.setText('--')
        self.standard_uncertainty_label.setText('--')
        self.effective_degrees_of_freedom_label.setText('--')
        self.coverage_factor_label.setText('--')
        self.expanded_uncertainty_label.setText('--')
        self.cmc_comparison_group.hide()
        self._last_budget_error_message = None
        self.warning_label.clear()
        self.warning_label.hide()
        if hasattr(self, 'approximation_label'):
            self.approximation_label.setText(tr_ui('一次近似：未点検'))
        if hasattr(self, 'coverage_method_label'):
            self.coverage_method_label.clear()

    def _show_budget_error_message(self, issues):
        message = summarize_budget_issues(issues)
        if not message:
            self._last_budget_error_message = None
            self.warning_label.clear()
            self.warning_label.hide()
            return
        if message == self._last_budget_error_message:
            return
        self._last_budget_error_message = message
        self.warning_label.setText(message)
        self.warning_label.show()

    def retranslate_ui(self):
        self.overview_button.setText(tr_ui('全校正点の結果一覧'))
        self.coverage_settings_button.setText(tr_ui('拡張不確かさの設定…'))
        self.coverage_method_caption.setText(tr_ui('包含方法'))
        self.cmc_comparison_group.setTitle(tr_ui('CMCとの比較'))
        self.cmc_caption.setText(tr_ui('適用CMC'))
        self.reported_uncertainty_caption.setText(tr_ui('採用した拡張不確かさ'))
        self.reported_coverage_caption.setText(tr_ui('採用した包含係数'))
        self.output_covariance_button.setText(tr_ui('結果どうしの相関…'))
        self.approximation_button.setText(tr_ui('一次近似を点検'))
        if self.approximation_label.text() in ('一次近似：未点検','First-order approximation: not checked'):
            self.approximation_label.setText(tr_ui('一次近似：未点検'))
        """UIのテキストを現在の言語で更新"""
        self.result_group.setTitle(self.tr(RESULT_SELECTION))
        self.result_variable_label.setText(self.tr(RESULT_VARIABLE) + ":")
        self.calibration_point_label.setText(self.tr(CALIBRATION_POINT) + ":")
        self.calibration_group.setTitle(self.tr(CALIBRATION_VALUE))
        self.headers = [
            self.tr(VARIABLE),
            self.tr(CENTRAL_VALUE),
            self.tr(STANDARD_UNCERTAINTY),
            self.tr(DEGREES_OF_FREEDOM),
            self.tr(DISTRIBUTION),
            self.tr(SENSITIVITY_COEFFICIENT),
            self.tr(CONTRIBUTION_UNCERTAINTY),
            self.tr(CONTRIBUTION_RATE)
        ]
        self.calibration_table.setHorizontalHeaderLabels(self.headers)
        self.result_display_group.setTitle(self.tr(CALCULATION_RESULT))
        self.central_value_text.setText(self.tr(CENTRAL_VALUE) + ":")
        self.combined_uncertainty_text.setText(self.tr(COMBINED_STANDARD_UNCERTAINTY) + ":")
        self.effective_dof_text.setText(self.tr(EFFECTIVE_DEGREES_OF_FREEDOM) + ":")
        self.coverage_factor_text.setText(self.tr(COVERAGE_FACTOR) + ":")
        self.expanded_uncertainty_text.setText(self.tr(EXPANDED_UNCERTAINTY) + ":")

        # 初期表示時にプルダウンを更新
        self.update_result_combo()
        self.update_value_combo()
        
    def on_table_item_changed(self, item):
        """Handle changes to table items"""
        # Skip if we're the ones updating the table
        if self._updating_table:
            return
            
        if item.column() in [1, 2, 3, 4]:  # Columns with editable values
            row = item.row()
            var_item = self.calibration_table.item(row, 0)
            if not var_item:
                return
                
            var = var_item.text()  # Get variable name
            
            # Get the value handler
            value_handler = self.value_handler
            
            try:
                # Block signals to prevent recursion
                self.calibration_table.blockSignals(True)

                # Prefer the EditRole (raw value) to avoid including display units
                edit_value = item.data(Qt.EditRole)
                value_to_save = str(edit_value) if edit_value is not None else item.text()

                if item.column() == 1:  # Central value
                    value_handler.update_variable_value(var, 'central_value', value_to_save)
                elif item.column() == 2:  # Standard uncertainty
                    value_handler.update_variable_value(var, 'standard_uncertainty', value_to_save)
                elif item.column() == 3:  # Degrees of freedom
                    value_handler.update_variable_value(var, 'degrees_of_freedom', value_to_save)
                elif item.column() == 4:  # Distribution
                    value_handler.update_variable_value(var, 'distribution', get_distribution_translation_key(value_to_save))
                
                # Recalculate to update everything
                result_var = self.result_combo.currentText()
                if result_var:
                    equation = self.equation_handler.get_target_equation(result_var)
                    if equation:
                        self._updating_table = True
                        self.calculate_sensitivity_coefficients(equation)
                        self._updating_table = False
                        
            except Exception as e:
                log_error(f"テーブル値更新エラー: {str(e)}", details=traceback.format_exc())
            finally:
                # Always unblock signals
                self.calibration_table.blockSignals(False)

    def setup_ui(self):
        """UIの設定"""
        main_layout = QHBoxLayout()
        
        # 左側のレイアウト（1/4）
        left_layout = QVBoxLayout()
        
        # 計算結果選択
        self.result_group = QGroupBox(self.tr(RESULT_SELECTION))
        self.result_group.setMaximumHeight(200)
        result_layout = QVBoxLayout()
                
        self.result_combo = QComboBox()
        self.result_combo.currentTextChanged.connect(self.on_result_changed)
        self.result_variable_label = QLabel(self.tr(RESULT_VARIABLE) + ":")
        result_layout.addWidget(self.result_variable_label)
        result_layout.addWidget(self.result_combo)
        
        # 値の選択
        self.value_combo = QComboBox()
        self.value_combo.currentIndexChanged.connect(self.on_point_selected)
        self.calibration_point_label = QLabel(self.tr(CALIBRATION_POINT) + ":")
        result_layout.addWidget(self.calibration_point_label)
        result_layout.addWidget(self.value_combo)
        
        self.result_group.setLayout(result_layout)
        left_layout.addWidget(self.result_group)
        
        self.overview_button = QPushButton(tr_ui('全校正点の結果一覧'))
        self.overview_button.clicked.connect(self.show_point_overview)
        left_layout.addWidget(self.overview_button)
        left_layout.addStretch(1)
        
        # 右側のレイアウト（3/4）
        right_layout = QVBoxLayout()
        
        # 校正値表示
        self.calibration_group = QGroupBox(self.tr(CALIBRATION_VALUE))
        calibration_layout = QVBoxLayout()
        
        self.calibration_table = QTableWidget()
        self.calibration_table.setColumnCount(8)
        self.headers = [
            self.tr(VARIABLE),
            self.tr(CENTRAL_VALUE),
            self.tr(STANDARD_UNCERTAINTY),
            self.tr(DEGREES_OF_FREEDOM),
            self.tr(DISTRIBUTION),
            self.tr(SENSITIVITY_COEFFICIENT),
            self.tr(CONTRIBUTION_UNCERTAINTY),
            self.tr(CONTRIBUTION_RATE)
        ]
        self.calibration_table.setHorizontalHeaderLabels(self.headers)
        # ユーザーが手動で調整できるように変更
        self.calibration_table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.calibration_table.verticalHeader().setVisible(False)
        self.calibration_table.setShowGrid(False)
        self.calibration_table.setStyleSheet("""
            QTableWidget {
                border: none;
                background-color: palette(base);
                color: palette(text);
                gridline-color: transparent;
            }
            QTableWidget::viewport {
                border-top: 1.5px solid palette(text);
                border-bottom: 1.5px solid palette(text);
                background-color: palette(base);
            }
            QHeaderView::section {
                border: none;
                border-bottom: 1px solid palette(mid);
                background-color: palette(base);
                color: palette(text);
                padding: 4px 6px;
            }
            QTableWidget::item {
                border: none;
                color: palette(text);
                padding: 4px 6px;
            }
        """)
        # 初期のカラム幅を設定
        self.calibration_table.setColumnWidth(0, 100)  # 量
        self.calibration_table.setColumnWidth(1, 100)  # 中央値
        self.calibration_table.setColumnWidth(2, 100)  # 標準不確かさ
        self.calibration_table.setColumnWidth(3, 80)   # 自由度
        self.calibration_table.setColumnWidth(4, 100)  # 分布
        self.calibration_table.setColumnWidth(5, 100)  # 感度係数
        self.calibration_table.setColumnWidth(6, 100)  # 寄与不確かさ
        self.calibration_table.setColumnWidth(7, 80)   # 寄与率
        calibration_layout.addWidget(self.calibration_table)
        
        self.calibration_group.setLayout(calibration_layout)
        right_layout.addWidget(self.calibration_group)
        
        # 計算結果表示
        self.result_display_group = QGroupBox(self.tr(CALCULATION_RESULT))
        result_display_layout = QFormLayout()
        
        # 中央値
        self.central_value_label = QLabel("")
        self.central_value_text = QLabel(self.tr(CENTRAL_VALUE) + ":")
        result_display_layout.addRow(self.central_value_text, self.central_value_label)
        
        # 合成標準不確かさ
        self.standard_uncertainty_label = QLabel("")
        self.combined_uncertainty_text = QLabel(self.tr(COMBINED_STANDARD_UNCERTAINTY) + ":")
        result_display_layout.addRow(self.combined_uncertainty_text, self.standard_uncertainty_label)
        
        # 有効自由度
        self.effective_degrees_of_freedom_label = QLabel("")
        self.effective_dof_text = QLabel(self.tr(EFFECTIVE_DEGREES_OF_FREEDOM) + ":")
        result_display_layout.addRow(self.effective_dof_text, self.effective_degrees_of_freedom_label)
        
        # 包含係数
        self.coverage_factor_label = QLabel("")
        self.coverage_factor_text = QLabel(self.tr(COVERAGE_FACTOR) + ":")
        result_display_layout.addRow(self.coverage_factor_text, self.coverage_factor_label)
        self.coverage_method_label = QLabel('')
        self.coverage_method_label.setWordWrap(True)
        self.coverage_settings_button = QPushButton(tr_ui('拡張不確かさの設定…'))
        self.coverage_settings_button.clicked.connect(self.edit_coverage_settings)
        self.coverage_method_caption = QLabel(tr_ui('包含方法'))
        result_display_layout.addRow(self.coverage_method_caption, self.coverage_method_label)
        result_display_layout.addRow(self.coverage_settings_button)
        
        # 拡張不確かさ
        self.expanded_uncertainty_label = QLabel("")
        self.expanded_uncertainty_text = QLabel(self.tr(EXPANDED_UNCERTAINTY) + ":")
        result_display_layout.addRow(self.expanded_uncertainty_text, self.expanded_uncertainty_label)
        self.cmc_comparison_group = QGroupBox(tr_ui('CMCとの比較'))
        cmc_layout = QFormLayout(self.cmc_comparison_group)
        self.cmc_caption = QLabel(tr_ui('適用CMC'))
        self.reported_uncertainty_caption = QLabel(tr_ui('採用した拡張不確かさ'))
        self.reported_coverage_caption = QLabel(tr_ui('採用した包含係数'))
        self.cmc_label = QLabel()
        self.reported_uncertainty_label = QLabel()
        self.reported_coverage_label = QLabel()
        self.cmc_status_label = QLabel()
        self.cmc_status_label.setWordWrap(True)
        cmc_layout.addRow(self.cmc_caption, self.cmc_label)
        cmc_layout.addRow(self.reported_uncertainty_caption, self.reported_uncertainty_label)
        cmc_layout.addRow(self.reported_coverage_caption, self.reported_coverage_label)
        cmc_layout.addRow(self.cmc_status_label)
        self.cmc_comparison_group.hide()
        result_display_layout.addRow(self.cmc_comparison_group)
        
        self.result_display_group.setLayout(result_display_layout)
        self.warning_label = QLabel("")
        self.warning_label.setWordWrap(True)
        self.warning_label.setStyleSheet("color: #c62828;")
        self.warning_label.hide()
        right_layout.addWidget(self.warning_label)
        right_layout.addWidget(self.result_display_group)
        self.evaluation_note_label = QLabel('')
        self.evaluation_note_label.setWordWrap(True)
        self.evaluation_note_label.hide()
        right_layout.addWidget(self.evaluation_note_label)
        self.output_covariance_button = QPushButton(tr_ui('結果どうしの相関…'))
        self.output_covariance_button.clicked.connect(self.show_output_covariance)
        self.output_covariance_button.hide()
        right_layout.addWidget(self.output_covariance_button)
        self.approximation_button = QPushButton(tr_ui('一次近似を点検'))
        self.approximation_button.clicked.connect(self.check_first_order_approximation)
        self.approximation_label = QLabel(tr_ui('一次近似：未点検'))
        self.approximation_label.setWordWrap(True)
        right_layout.addWidget(self.approximation_button)
        right_layout.addWidget(self.approximation_label)
        
        # メインレイアウトに左右のレイアウトを追加
        main_layout.addLayout(left_layout, 1)  # 左側のレイアウト（幅の比率1）
        main_layout.addLayout(right_layout, 3)  # 右側のレイアウト（幅の比率3）
        
        self.setLayout(main_layout)
        
        # テーブルを表示専用に設定
        self.calibration_table.setEditTriggers(QAbstractItemView.NoEditTriggers)

        
    def update_result_combo(self):
        """計算結果の選択肢を更新"""
        self.result_combo.blockSignals(True)
        try:
            current_text = self.result_combo.currentText()
            self.result_combo.clear()
            
            # 親ウィンドウから計算結果変数を取得
            if hasattr(self.parent, 'result_variables'):
                result_vars = self.parent.result_variables

                
                # 計算結果変数をmodel_equation_tab.pyの順序に合わせる
                for var in self.parent.variables:
                    if var in result_vars:
                        self.result_combo.addItem(var)
                if self.result_combo.count() == 0:
                    self._clear_calculation_display()
            else:
                self._clear_calculation_display()

            target_var = None
            if self.parent and hasattr(self.parent, 'get_selected_result_variable'):
                target_var = self.parent.get_selected_result_variable()
            if not target_var and current_text:
                target_var = current_text

            if target_var:
                index = self.result_combo.findText(target_var)
                if index >= 0:
                    self.result_combo.setCurrentIndex(index)
            if self.result_combo.currentIndex() < 0 and self.result_combo.count() > 0:
                self.result_combo.setCurrentIndex(0)
                
        except Exception as e:
            log_error(f"計算結果選択肢更新エラー: {str(e)}", details=traceback.format_exc())
        finally:
            self.result_combo.blockSignals(False)
        
    def point_indices(self, result):
        references = getattr(self.parent, 'value_references', None) or {}
        points = references.get('points', []) or []
        attributes = getattr(self.parent, 'point_attributes', None) or {}
        result_id = (references.get('variables', {}) or {}).get(result)
        indices = []
        for index, _ in enumerate(getattr(self.parent, 'value_names', [])):
            fields = attributes.get(points[index], {}) if index < len(points) else {}
            if not isinstance(fields, dict):
                fields = {}
            related_raw = fields.get('Related results') or ''
            related = [item.strip() for item in str(related_raw).split(',') if item.strip()]
            result_quantity = fields.get('Result quantity')
            if result_quantity in (None, '', result_id) or (result_id is not None and result_id in related):
                indices.append(index)
        return indices

    def update_value_combo(self):
        """校正点の選択肢を更新"""
        self.value_combo.blockSignals(True)
        try:
            self.value_combo.clear()
            
            value_names = getattr(self.parent, 'value_names', [])
            for index in self.point_indices(self.result_combo.currentText()):
                self.value_combo.addItem(value_names[index], index)

            current_index = getattr(self.parent, 'current_value_index', 0)
            row = self.value_combo.findData(current_index)
            self.value_combo.setCurrentIndex(row if row >= 0 else 0)
            # Rebuilding the selector suppresses currentIndexChanged; keep its
            # displayed selection and the calculation/edit target in sync.
            selected_index = self.value_combo.currentData()
            if selected_index is not None:
                self.value_handler.current_value_index = selected_index
                self.parent.current_value_index = selected_index
                
        except Exception as e:
            log_error(f"校正点選択肢更新エラー: {str(e)}", details=traceback.format_exc())
        finally:
            self.value_combo.blockSignals(False)
            
    def on_result_changed(self, result_var):
        """計算結果が変更されたときの処理"""
        if not result_var:
            return
            
        try:
            if self.parent and hasattr(self.parent, 'set_selected_result_variable'):
                self.parent.set_selected_result_variable(result_var)
            self.update_value_combo()
            # 選択された計算結果変数の式を取得
            equation = self.equation_handler.get_target_equation(result_var)
            if not equation:
                return
                
            # 偏微分と感度係数の計算
            self.calculate_sensitivity_coefficients(equation)
            
        except Exception as e:
            log_error(f"計算結果変更エラー: {str(e)}", details=traceback.format_exc())
            self._clear_calculation_display()
            self.warning_label.setText(str(e))
            self.warning_label.show()
            
    def on_point_selected(self, row):
        if row >= 0:
            index = self.value_combo.itemData(row)
            if index is not None:
                self.on_value_changed(index)

    def on_value_changed(self, index):
        """校正点が変更されたときの処理"""
        if index < 0:
            return
            
        try:
            # ValueHandlerの現在の校正点インデックスを更新
            self.value_handler.current_value_index = index
            if self.parent:
                self.parent.current_value_index = index
            
            # 現在選択されている計算結果変数を取得
            result_var = self.result_combo.currentText()
            if not result_var:
                return
                
            # 選択された計算結果変数の式を取得
            equation = self.equation_handler.get_target_equation(result_var)
            if not equation:
                return
                
            # 偏微分と感度係数の計算
            self.calculate_sensitivity_coefficients(equation)
            
        except Exception as e:
            log_error(f"校正点変更エラー: {str(e)}", details=traceback.format_exc())
            self._clear_calculation_display()
            self.warning_label.setText(str(e))
            self.warning_label.show()
            

    
    def current_coverage_settings(self, result=None):
        from src.utils.coverage import output_coverage_settings
        result = result or self.result_combo.currentText()
        return output_coverage_settings(self.parent.variable_values.get(result, {}))

    def show_output_covariance(self):
        from src.dialogs.output_covariance_dialog import OutputCovarianceDialog
        try:
            dialog = OutputCovarianceDialog(self.parent, self.value_handler.current_value_index, self)
            dialog.exec()
        except Exception as error:
            self.evaluation_note_label.setText('出力間の相関を評価できません：' + str(error))
            self.evaluation_note_label.show()

    def check_first_order_approximation(self):
        from src.utils.approximation_check import find_zero_sensitivity_products
        try:
            equation = self.equation_handler.get_target_equation(self.result_combo.currentText())
            if not equation:
                raise ValueError(tr_ui('モデル式を入力してください'))
            expression = equation.split('=', 1)[1]
            names = [name for name in self.equation_handler.get_variables_from_equation(expression)
                     if name in self.parent.variable_values]
            values = {name: self.value_handler.get_central_value(name) for name in names}
            uncertainties = {name: self.value_handler.get_standard_uncertainty(name) or 0 for name in names}
            pairs = find_zero_sensitivity_products(expression, values, uncertainties, self.equation_handler.model_functions)
            if pairs:
                terms = '、'.join(' × '.join(pair) for pair in pairs)
                self.approximation_label.setText(tr_ui('一次感度が0でも二次の寄与があり得る項：') + terms +
                    tr_ui('。必要に応じてMC等で確認してください。この点検ではuを補正していません。'))
            else:
                self.approximation_label.setText(tr_ui('該当する二次の項は検出されませんでした。一次近似全体の妥当性を保証する点検ではありません。'))
        except Exception as error:
            self.approximation_label.setText(tr_ui('一次近似を点検できません：') + str(error))

    def edit_coverage_settings(self):
        from src.dialogs.coverage_dialog import CoverageDialog
        result = self.result_combo.currentText()
        if not result:
            return
        from src.utils.coverage import output_coverage_settings
        info = self.parent.variable_values[result]
        dialog = CoverageDialog(output_coverage_settings(info), self)
        if dialog.exec():
            self.parent.ensure_variable_initialized(result, is_result=True)
            info = self.parent.variable_values[result]
            info['coverage'] = dialog.settings
            self.parent.calculation_results.pop(result, None)
            self.on_result_changed(result)
            # A coverage edit changes both calculation documents and
            # certificates, even when their previously generated view is hidden.
            if hasattr(self.parent, 'report_tab'):
                self.parent.report_tab.update_report()

    def calculate_sensitivity_coefficients(self, equation):
        """感度係数を計算して表示"""
        with use_calculation_config(), self.value_handler.read_calibration_point():
            self._calculate_sensitivity_coefficients(equation)

    def refresh_cmc_comparison(self):
        name = self.result_combo.currentText()
        index = self.value_handler.current_value_index
        self.cmc_comparison_group.hide()
        if not 0 <= index < len(self.parent.value_names):
            return
        point_name = self.parent.value_names[index]
        calculation = getattr(self.parent, 'calculation_results', {}).get(name, {}).get(point_name)
        if not calculation:
            return
        config = getattr(self.parent, 'certificate', None) or {'info': {}, 'sections': []}
        references = getattr(self.parent, 'value_references', None) or {}
        point_ids = references.get('points', [])
        point_id = point_ids[index] if index < len(point_ids) else None
        attributes = getattr(self.parent, 'point_attributes', None) or {}
        point_attrs = attributes.get(point_id)
        if not config.get('cmc') and (not isinstance(point_attrs, dict) or 'cmc' not in point_attrs):
            return
        project = dict(point_attributes=attributes, value_references=references,
                       result_variables=self.parent.result_variables)
        path = getattr(self.parent, 'current_file_path', None)
        policy = CertificateCMC(project, config, Path(path).resolve().parent if path else None)
        if not policy.enabled:
            return

        result = dict(
            U=calculation['expanded_uncertainty'], k=calculation['coverage_factor'],
            coverage_probability=calculation['coverage_probability'],
            unit=self.parent.variable_values[name].get('unit', ''), coverage_error='',
        )
        self.cmc_label.setText('--')
        self.cmc_label.setToolTip('')
        self.reported_uncertainty_label.setText('--')
        self.reported_coverage_label.setText('--')
        self.cmc_status_label.clear()
        try:
            if result['U'] is not None:
                cmc, audit = policy.resolve_result(name, point_id, result)
                _, reported = expanded_uncertainties(result, cmc)
                if cmc is not None:
                    self.cmc_label.setText(self._format_with_unit(str(cmc.normalize()), result['unit']))
                if audit:
                    self.cmc_label.setToolTip(f"{audit['rule_id']} ({audit['revision']})")
                reported_text = str(reported.normalize()) if cmc is not None else format_expanded_uncertainty(reported)
                self.reported_uncertainty_label.setText(self._format_with_unit(reported_text, result['unit']))
                self.reported_coverage_label.setText(format_coverage_factor(reported_coverage_factor(result, cmc), result.get('coverage')))
        except ValueError as error:
            self.cmc_status_label.setText(tr_ui('CMCを照合できません：{0}').format(error))
        self.cmc_status_label.setVisible(bool(self.cmc_status_label.text()))
        self.cmc_comparison_group.show()

    def _calculate_sensitivity_coefficients(self, equation):
        # If we're already updating, skip to prevent recursion
        if self._updating_table:
            return

        try:
            # Set updating flag
            self._updating_table = True
            self._clear_calculation_display()

            # 式を解析
            left_side, right_side = equation.split('=', 1)
            left_side = left_side.strip()
            right_side = right_side.strip()
            result_var = left_side
            self.output_covariance_button.setVisible(len(self.parent.result_variables)>1)
            result_unit = self._get_unit(result_var)
            
            # 変数を抽出
            variables = self.equation_handler.get_variables_from_equation(right_side)

            
            # 親ウィンドウの変数リストの順序に合わせる
            ordered_variables = []
            for var in self.parent.variables:
                if var in variables:
                    ordered_variables.append(var)
            
            # テーブルを更新
            self.calibration_table.setRowCount(len(ordered_variables))
            
            # 各変数について処理
            contributions = []  # 寄与不確かさを保存するリスト
            degrees_of_freedom_list = []
            budget_issues = []
            point_name = self.parent.value_names[self.value_handler.current_value_index]
            zero_denominator_terms = detect_zero_denominator_terms(
                right_side, variables, self.value_handler, self.equation_handler.model_functions
            )
            zero_denominator_hint = build_zero_denominator_hint(zero_denominator_terms)

            for i, var in enumerate(ordered_variables):

                unit = self._get_unit(var)
                var_info = self.parent.variable_values.get(var, {}) if self.parent else {}

                # 変数名
                self.calibration_table.setItem(i, 0, QTableWidgetItem(var))
                
                # 中央値
                central_value = self.value_handler.get_central_value(var)
                if (
                    central_value is None
                    or (isinstance(central_value, str) and central_value.strip() == "")
                ):
                    self._set_display_only_item(i, 1, "--", unit)
                    self._set_display_only_item(i, 2, "--", unit)  # 標準不確かさ
                    self.calibration_table.setItem(i, 3, QTableWidgetItem('--'))  # 自由度
                    self.calibration_table.setItem(i, 4, QTableWidgetItem('--'))  # 分布
                    self.calibration_table.setItem(i, 5, QTableWidgetItem('--'))  # 感度係数
                    self._set_display_only_item(i, 6, "--", result_unit)  # 寄与不確かさ
                    contributions.append(0)
                    degrees_of_freedom_list.append(0)
                    continue

                try:
                    central_value_float = float(central_value)
                except (TypeError, ValueError):
                    self._set_display_only_item(i, 1, "--", unit)
                    self._set_display_only_item(i, 2, "--", unit)  # 標準不確かさ
                    self.calibration_table.setItem(i, 3, QTableWidgetItem('--'))  # 自由度
                    self.calibration_table.setItem(i, 4, QTableWidgetItem('--'))  # 分布
                    self.calibration_table.setItem(i, 5, QTableWidgetItem('--'))  # 感度係数
                    self._set_display_only_item(i, 6, "--", result_unit)  # 寄与不確かさ
                    contributions.append(0)
                    degrees_of_freedom_list.append(0)
                    continue

                self._set_display_only_item(i, 1, format_zero_safe_str(central_value), unit)

                # 標準不確かさ
                standard_uncertainty = self.value_handler.get_standard_uncertainty(var)
                if standard_uncertainty is None or (isinstance(standard_uncertainty, str) and standard_uncertainty.strip() == ""):
                    self._set_display_only_item(i, 2, "--", unit)
                else:
                    standard_uncertainty_display = format_standard_uncertainty(standard_uncertainty)
                    self._set_display_only_item(i, 2, standard_uncertainty_display, unit)
                
                # 自由度
                degrees_of_freedom = self.value_handler.get_degrees_of_freedom(var)
                df_item = QTableWidgetItem(str(degrees_of_freedom))
                self.calibration_table.setItem(i, 3, df_item)
                degrees_of_freedom_list.append(degrees_of_freedom)
                
                # 分布
                distribution_key = get_distribution_translation_key(self.value_handler.get_distribution(var))
                distribution_label = self.tr(distribution_key) if distribution_key else '--'
                distribution_item = QTableWidgetItem(distribution_label)
                self.calibration_table.setItem(i, 4, distribution_item)
                
                # 感度係数
                sensitivity = self.equation_handler.calculate_sensitivity(right_side, var, variables, self.value_handler)
                sensitivity_float, sensitivity_issue = to_budget_float(
                    sensitivity,
                    field_name="Sensitivity",
                    variable_name=var,
                    point_name=point_name,
                )
                if sensitivity_issue:
                    if zero_denominator_hint and (
                        "0除算" in sensitivity_issue.reason
                        or "無限大" in sensitivity_issue.reason
                        or "複素無限大" in sensitivity_issue.reason
                    ):
                        sensitivity_issue.hint = zero_denominator_hint
                    budget_issues.append(sensitivity_issue)
                    self.calibration_table.setItem(i, 5, QTableWidgetItem('--'))
                    self._set_display_only_item(i, 6, "--", result_unit)
                    contributions.append(0)
                    continue
                self.calibration_table.setItem(i, 5, QTableWidgetItem(format_standard_uncertainty(sensitivity_float)))
                
                # 寄与不確かさ
                try:
                    if standard_uncertainty and sensitivity_float:
                        contribution = float(standard_uncertainty) * sensitivity_float
                        contribution_display = format_standard_uncertainty(contribution)
                        self._set_display_only_item(i, 6, contribution_display, result_unit)
                        contributions.append(contribution)
                    else:
                        self._set_display_only_item(i, 6, "--", result_unit)
                        contributions.append(0)
                except (ValueError, TypeError) as e:
                    self._set_display_only_item(i, 6, "--", result_unit)
                    contributions.append(0)
            
            from src.utils.input_sources import statistical_state, effective_df as source_effective_df
            import numpy as np
            covariance, source_groups, source_dfs = statistical_state(
                self.parent, ordered_variables, self.value_handler.current_value_index, self.value_handler)
            uncertainties = np.sqrt(np.maximum(0, np.diag(covariance)))
            gradient = np.divide(contributions, uncertainties, out=np.zeros(len(contributions)), where=uncertainties!=0)
            variance = max(0.,float(gradient @ covariance @ gradient))
            result_standard_uncertainty = variance**.5
            contribution_rates = list(100*gradient*(covariance@gradient)/variance) if variance>0 else [0.]*len(gradient)
            for i, rate in enumerate(contribution_rates):
                self.calibration_table.setItem(i, 7, QTableWidgetItem(format_contribution_rate(rate)))

            # 計算結果を表示
            try:
                # 中央値の計算
                result_central_value = self.equation_handler.calculate_result_central_value(
                    right_side, variables, self.value_handler
                )
                result_central_value, result_issue = to_budget_float(
                    result_central_value,
                    field_name="Result central value",
                    variable_name=result_var,
                    point_name=point_name,
                )
                if result_issue:
                    if zero_denominator_hint and (
                        "0除算" in result_issue.reason
                        or "無限大" in result_issue.reason
                        or "複素無限大" in result_issue.reason
                    ):
                        result_issue.hint = zero_denominator_hint
                    budget_issues.append(result_issue)
                    self._clear_calculation_display()
                    self._show_budget_error_message(budget_issues)
                    return

                result_unit = self._get_unit(result_var)

                # 合成標準不確かさの表示
                standard_uncertainty_display = format_standard_uncertainty(result_standard_uncertainty)
                self.standard_uncertainty_label.setText(self._format_with_unit(standard_uncertainty_display, result_unit))
                
                effective_df = source_effective_df(covariance, gradient, source_groups, source_dfs)
                self.effective_degrees_of_freedom_label.setText(
                    tr_ui('未評価') if effective_df is None else format_effective_degrees_of_freedom(effective_df))
                from src.utils.coverage import coverage_description, coverage_probability
                coverage_settings = self.current_coverage_settings(result_var)
                coverage_error = ''
                try:
                    coverage_factor = self.uncertainty_calculator.get_coverage_factor(effective_df, coverage_settings)
                except ValueError as error:
                    coverage_factor = None
                    coverage_error = str(error)
                self.coverage_method_label.setText(coverage_description(coverage_settings))
                expanded_uncertainty = coverage_factor*result_standard_uncertainty if coverage_factor is not None else None
                self.coverage_factor_label.setText('--' if coverage_factor is None else format_coverage_factor(coverage_factor, coverage_settings))
                self.expanded_uncertainty_label.setText('--' if expanded_uncertainty is None else self._format_with_unit(
                    format_expanded_uncertainty(expanded_uncertainty), result_unit))
                central_value_display = (format_number_str(result_central_value) if expanded_uncertainty is None else
                                         format_central_value_with_uncertainty(result_central_value, expanded_uncertainty))
                self.central_value_label.setText(self._format_with_unit(central_value_display, result_unit))
                notes = []
                if coverage_error:
                    notes.append(tr_ui('包含条件を評価できません：')+coverage_error)
                if effective_df is None:
                    notes.append(tr_ui('相関付き推定量の自由度を評価できません。')+
                        (tr_ui('指定したkを使用しています。') if coverage_settings.get('method')=='manual' else tr_ui('uは計算済みですが、自動方式のk・Uは未評価です。')))
                if np.any(np.abs(covariance-np.diag(np.diag(covariance)))>0):
                    notes.append(tr_ui('寄与率は相関項を両方の量へ半分ずつ割り当てています。負になる場合があります。'))
                self.evaluation_note_label.setText('\n'.join(notes))
                self.evaluation_note_label.setVisible(bool(notes))

                # --- ここで計算結果をMainWindowに保存 ---
                result_var = self.result_combo.currentText()
                point_name = self.parent.value_names[self.value_handler.current_value_index]
                # バジェット情報を作成
                budget = []
                for i, var in enumerate(ordered_variables):
                    budget.append({
                        'variable': var,
                        'central_value': self.calibration_table.item(i, 1).text() if self.calibration_table.item(i, 1) else '',
                        'standard_uncertainty': self.calibration_table.item(i, 2).text() if self.calibration_table.item(i, 2) else '',
                        'dof': self.calibration_table.item(i, 3).text() if self.calibration_table.item(i, 3) else '',
                        'distribution': (
                            get_distribution_translation_key(self.value_handler.get_distribution(var))
                            or ''
                        ),
                        'sensitivity': self.calibration_table.item(i, 5).text() if self.calibration_table.item(i, 5) else '',
                        'contribution': self.calibration_table.item(i, 6).text() if self.calibration_table.item(i, 6) else '',
                        'contribution_rate': contribution_rates[i],
                    })
                # MainWindowに保存
                if not hasattr(self.parent, 'calculation_results'):
                    self.parent.calculation_results = {}
                if result_var not in self.parent.calculation_results:
                    self.parent.calculation_results[result_var] = {}
                self.parent.calculation_results[result_var][point_name] = {
                    'budget': budget,
                    'result_central_value': result_central_value,
                    'result_standard_uncertainty': result_standard_uncertainty,
                    'effective_df': effective_df,
                    'coverage_factor': coverage_factor,
                    'expanded_uncertainty': expanded_uncertainty,
                    'coverage_settings': dict(coverage_settings),
                    'coverage_probability': coverage_probability(coverage_settings) if coverage_factor is not None else None,
                }
                self.refresh_cmc_comparison()
                # --- ここまで ---

                self._show_budget_error_message(budget_issues)
            except Exception as e:
                log_error(f"計算結果表示エラー: {str(e)}", details=traceback.format_exc())
                self._clear_calculation_display()
                self.warning_label.setText(str(e))
                self.warning_label.show()
                
        except Exception as e:
            log_error(f"感度係数計算エラー: {str(e)}", details=traceback.format_exc())
            self._clear_calculation_display()
            self.warning_label.setText(str(e))
            self.warning_label.show()
        finally:
            # Always reset the updating flag
            self._updating_table = False

    def collect_point_overview(self):
        result = self.result_combo.currentText()
        indices = self.point_indices(result)
        equation = self.equation_handler.get_target_equation(result)
        if not equation or "=" not in equation:
            return [[self.parent.value_names[index], "--", "--", "--", "--", tr_ui('モデル式を確認してください')]
                    for index in indices]
        original_index = self.value_handler.current_value_index
        rows = []
        try:
            inputs = self.equation_handler.get_variables_from_equation(equation.split("=", 1)[1])
            for index in indices:
                name = self.parent.value_names[index]
                try:
                    self.value_handler.current_value_index = index
                    self.calculate_sensitivity_coefficients(equation)
                    fields = [self.central_value_label.text(), self.standard_uncertainty_label.text(),
                              self.coverage_factor_label.text(), self.expanded_uncertainty_label.text()]
                    issues = self.warning_label.text()
                    if not issues:
                        missing = []
                        for var in inputs:
                            try:
                                if self.value_handler.get_central_value(var) in (None, ""):
                                    missing.append(var)
                            except Exception as error:
                                issues = str(error)
                                break
                        if not issues and missing:
                            issues = tr_ui('未入力: ') + ", ".join(missing)
                    rows.append([name] + fields + [issues or (tr_ui('計算できません') if fields[0] in ("", "--") else "OK")])
                except Exception as error:
                    rows.append([name, "--", "--", "--", "--", str(error)])
        finally:
            self.value_handler.current_value_index = original_index
            if equation:
                self.calculate_sensitivity_coefficients(equation)
        return rows

    def show_point_overview(self):
        if not self.result_combo.currentText():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr_ui('校正点の結果一覧')+' — ' + self.result_combo.currentText())
        dialog.resize(1050, 450)
        layout = QVBoxLayout(dialog)
        table = QTableWidget(0, 6, dialog)
        table.setHorizontalHeaderLabels([tr_ui(label) for label in ('校正点','結果値','合成標準不確かさ','包含係数','拡張不確かさ','状態')])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        rows = self.collect_point_overview()
        indices = self.point_indices(self.result_combo.currentText())
        points = (self.parent.value_references or {}).get('points', [])
        ranges = [self.parent.point_attributes.get(points[index], {}).get('DUT Range', '')
                  if index < len(points) else '' for index in indices]
        filters = QHBoxLayout()
        range_filter = QComboBox()
        range_filter.addItem(tr_ui('全レンジ'), '')
        for value in dict.fromkeys(filter(None, ranges)):
            range_filter.addItem(value, value)
        if range_filter.count() > 1:
            filters.addWidget(QLabel(tr_ui('DUTレンジ')))
            filters.addWidget(range_filter)
        status_filter = QComboBox()
        status_filter.addItem(tr_ui('すべての状態'), None)
        status_filter.addItem(tr_ui('計算済み'), True)
        status_filter.addItem(tr_ui('要確認'), False)
        filters.addWidget(status_filter)
        filters.addStretch()
        layout.addLayout(filters)

        def apply_filters():
            selected_range = range_filter.currentData()
            selected_status = status_filter.currentData()
            for index, (row, dut_range) in enumerate(zip(rows, ranges, strict=True)):
                matches_range = not selected_range or selected_range == dut_range
                matches_status = selected_status is None or selected_status == (row[-1] == 'OK')
                table.setRowHidden(index, not (matches_range and matches_status))

        range_filter.currentIndexChanged.connect(apply_filters)
        status_filter.currentIndexChanged.connect(apply_filters)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                table.setItem(i, j, QTableWidgetItem(text))
        table.resizeColumnsToContents()
        table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(QLabel(tr_ui('行をダブルクリックすると、その校正点の詳細を表示します。')))
        layout.addWidget(table)
        def select_point(row, column):
            self.value_combo.setCurrentIndex(row)
            dialog.accept()
        table.cellDoubleClicked.connect(select_point)
        dialog.exec()
