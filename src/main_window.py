import traceback
import copy
import os
import uuid
from pathlib import Path
from PySide6.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QTabWidget, QMessageBox, QFileDialog, QMenuBar, QMenu
from PySide6.QtGui import QAction
from PySide6.QtCore import Qt, QEvent, Slot, QLocale, QTimer, QLockFile
import json
import decimal

from src.utils.project_io import read_project, write_project, validate_project
from src.utils.ui_translation import tr_ui

from src.utils.app_logger import log_error as write_error_log

from src.tabs.document_info_tab import DocumentInfoTab
from src.tabs.model_equation_tab import ModelEquationTab
from src.tabs.variables_tab import VariablesTab
from src.tabs.correlation_tab import CorrelationTab
from src.tabs.regression_tab import RegressionTab
from src.tabs.uncertainty_calculation_tab import UncertaintyCalculationTab
from src.tabs.monte_carlo_tab import MonteCarloTab
from src.tabs.report_tab import ReportTab
from src.tabs.partial_derivative_tab import PartialDerivativeTab
from src.tabs.point_settings_tab import PointSettingsTab
from src.tabs.unit_validation_tab import UnitValidationTab
from src.dialogs.about_dialog import AboutDialog
from src.dialogs.settings_dialog import SettingsDialog
from src.dialogs.bulk_input_dialog import BulkInputDialog
from src.utils.language_manager import LanguageManager
from src.utils.config_loader import ConfigLoader

from src.utils.translation_keys import *
from src.utils.variable_utils import (
    create_empty_value_dict, evaluate_type_a_value, find_variable_item, get_distribution_translation_key,
)

class MainWindow(QMainWindow):
    _SAVE_ALLOWED_VAR_KEYS = {
        'A': ('unit', 'definition', 'type', 'values'),
        'B': ('unit', 'definition', 'type', 'distribution', 'divisor', 'values'),
        'fixed': ('unit', 'definition', 'type', 'values'),
    }
    _SAVE_ALLOWED_VALUE_KEYS = {
        'A': ('measurements', 'degrees_of_freedom', 'central_value', 'standard_uncertainty', 'description',
              'evaluation_mode', 'pooled_standard_deviation', 'pooled_degrees_of_freedom', 'evaluation_note',
              'input_source', 'direct_input'),
        'B': (
            'central_value',
            'half_width',
            'standard_uncertainty',
            'degrees_of_freedom',
            'description',
            'calculation_formula',
            'divisor',
        ),
        'fixed': ('central_value', 'description'),
    }

    def __init__(self, language_manager=None):
        super().__init__()
        
        # 言語管理の初期化
        self.language_manager = language_manager or LanguageManager()

        
        # ファイル状態
        self.value_references = None
        self.certificate = {}
        self.external_sources = {}
        self.external_bindings = {}
        self.point_attributes = {}
        self.image_assets = {}
        self.model_notation = 'workbench'
        self.reference_errors = {}
        self._reference_signature = None
        self._last_raw_reference_signature = None
        self.current_file_path = None

        # ウィンドウの設定
        self.update_window_title()
        self.setGeometry(100, 100, 1200, 800)
        
        # アプリケーションの状態管理
        self.variables = []
        self.result_variables = []
        self.correlation_coefficients = {}
        self.variable_values = {}
        self.last_equation = ""
        self.model_functions = {}
        self.value_count = 1
        self.current_value_index = 0
        self.selected_result_variable = None
        self.value_names = [f"{self.tr(CALIBRATION_POINT_NAME)} {i+1}" for i in range(self.value_count)]
        self.regressions = {}
        self.document_info = {
            'document_number': '',
            'document_name': '',
            'version_info': '',
            'description_markdown': '',
            'description_html': '',
            'revision_history': ''
        }
        
        # UIの初期化
        self.setup_ui()
        self.create_menu_bar()
        self._saved_snapshot = self._project_snapshot()
        self._dirty = False
        self._recovery_path = Path(__file__).resolve().parent.parent / "logs" / ("recovery-" + uuid.uuid4().hex + ".cutp")
        self._change_timer = QTimer(self)
        self._change_timer.timeout.connect(self._check_modified)
        self._change_timer.start(1000)
        self._recovery_timer = QTimer(self)
        self._recovery_timer.timeout.connect(self._autosave_recovery)
        self._recovery_timer.start(30000)
        QTimer.singleShot(0, self._offer_recovery)

    def set_current_file_path(self, file_path):
        """現在開いているファイルパスを設定して、タイトルを更新する"""
        self.current_file_path = file_path
        self.update_window_title()
        if hasattr(self, 'uncertainty_calculation_tab'):
            self.uncertainty_calculation_tab.refresh_cmc_comparison()
        if hasattr(self, 'report_tab') and self.report_tab.document_type.currentData() == 'certificate':
            self.report_tab.update_report_if_current(show_errors=False)

    def update_window_title(self):
        """アプリ名の後に現在のファイル名を表示する"""
        base_title = self.tr(APP_TITLE)
        if getattr(self, "_dirty", False):
            base_title += " *"
        if self.current_file_path:
            self.setWindowTitle(f"{base_title} - {os.path.basename(self.current_file_path)}")
        else:
            self.setWindowTitle(base_title)
        
    def setup_ui(self):
        """UIの設定"""
        # メインウィジェットとレイアウトの設定
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        layout = QVBoxLayout(main_widget)
        
        # タブウィジェットの作成
        self.tab_widget = QTabWidget()
        
        # 各タブの作成
        self.document_info_tab = DocumentInfoTab(self)
        self.model_equation_tab = ModelEquationTab(self)
        self.regression_tab = RegressionTab(self)
        self.point_settings_tab = PointSettingsTab(self)
        self.variables_tab = VariablesTab(self)
        self.correlation_tab = CorrelationTab(self)
        self.uncertainty_calculation_tab = UncertaintyCalculationTab(self)
        self.monte_carlo_tab = MonteCarloTab(self)
        self.partial_derivative_tab = PartialDerivativeTab(self)
        self.report_tab = ReportTab(self)
        self.unit_validation_tab = UnitValidationTab(self)

        # タブの追加
        self.tab_widget.addTab(self.document_info_tab, self.tr(DOCUMENT_INFO_TAB))
        self.tab_widget.addTab(self.model_equation_tab, self.tr(TAB_EQUATION))
        self.tab_widget.addTab(self.regression_tab, self.tr(TAB_REGRESSION))
        self.tab_widget.addTab(self.point_settings_tab, self.tr(POINT_SETTINGS_TAB))
        self.tab_widget.addTab(self.variables_tab, self.tr(TAB_VARIABLES))
        self.tab_widget.addTab(self.uncertainty_calculation_tab, self.tr(TAB_CALCULATION))
        self.tab_widget.addTab(self.monte_carlo_tab, self.tr(TAB_MONTE_CARLO))
        self.tab_widget.addTab(self.report_tab, self.tr(TAB_REPORT))
        self.tab_widget.addTab(self.partial_derivative_tab, self.tr(PARTIAL_DERIVATIVE))
        self.tab_widget.addTab(self.correlation_tab, self.tr(TAB_CORRELATION))
        self.tab_widget.addTab(self.unit_validation_tab, self._unit_validation_tab_text())
        
        # タブ切り替え時のシグナル接続
        self.tab_widget.currentChanged.connect(self.on_tab_changed)
        
        # Connect signals
        self.point_settings_tab.points_changed.connect(self.on_points_changed)

        layout.addWidget(self.tab_widget)

    @Slot()
    def on_points_changed(self):
        """
        Handles changes from PointSettingsTab (e.g., name edited, points added/removed).
        The `value_names` list in MainWindow is updated by the tab.
        This method propagates the changes to other tabs.
        """
        self.value_count = max(1, len(self.value_names))
        if self.current_value_index >= self.value_count:
            self.current_value_index = self.value_count - 1
        self.sync_variable_values_with_points()
        self.variables_tab.update_value_combo()
        self.uncertainty_calculation_tab.update_value_combo()
        if hasattr(self, 'monte_carlo_tab'):
            self.monte_carlo_tab.refresh_controls()
        self.report_tab.update_report_if_current()

    def update_menu_bar_text(self):
        """メニューバーのテキストを現在の言語で更新"""
        self.file_menu.setTitle(self.tr(MENU_FILE))
        self.tools_menu.setTitle(self.tr(MENU_TOOLS))
        self.new_action.setText(self.tr(FILE_NEW))
        self.save_action.setText(self.tr(FILE_SAVE))
        self.save_as_action.setText(self.tr(FILE_SAVE_AS))
        self.open_action.setText(self.tr(FILE_OPEN))
        self.bulk_input_action.setText(self._bulk_input_action_text())
        self.references_action.setText(tr_ui('参照値'))
        self.external_sources_action.setText(self._external_sources_action_text())
        self.model_functions_action.setText(tr_ui('関数を定義…'))
        self.settings_action.setText(self._settings_action_text())
        self.exit_action.setText(self.tr(FILE_EXIT))
        self.help_menu.setTitle(self.tr(MENU_HELP))
        self.about_action.setText(self.tr(ABOUT_APP))
        self.tab_widget.setTabText(0, self.tr(DOCUMENT_INFO_TAB))
        
    def create_menu_bar(self):
        """メニューバーの作成"""
        menubar = self.menuBar()
        self.file_menu = menubar.addMenu(self.tr(MENU_FILE))
        self.tools_menu = menubar.addMenu(self.tr(MENU_TOOLS))
        self.help_menu = menubar.addMenu(self.tr(MENU_HELP))
        
        # ファイルメニュー
        self.new_action = QAction(self.tr(FILE_NEW), self)
        self.new_action.triggered.connect(self.new_file)
        self.new_action.setShortcut("Ctrl+N")
        self.file_menu.addAction(self.new_action)

        self.save_action = QAction(self.tr(FILE_SAVE), self)
        self.save_action.triggered.connect(self.save_file)
        self.save_action.setShortcut("Ctrl+S")
        self.file_menu.addAction(self.save_action)

        self.save_as_action = QAction(self.tr(FILE_SAVE_AS), self)
        self.save_as_action.triggered.connect(self.save_file_as)
        self.save_as_action.setShortcut("Ctrl+Shift+S")
        self.file_menu.addAction(self.save_as_action)
        
        self.open_action = QAction(self.tr(FILE_OPEN), self)
        self.open_action.triggered.connect(self.open_file)
        self.open_action.setShortcut("Ctrl+O")
        self.file_menu.addAction(self.open_action)

        self.bulk_input_action = QAction(self._bulk_input_action_text(), self)
        self.bulk_input_action.triggered.connect(self.open_bulk_input_dialog)
        self.tools_menu.addAction(self.bulk_input_action)

        self.references_action = QAction(tr_ui('参照値'), self)
        self.references_action.triggered.connect(self.open_value_references)
        self.tools_menu.addAction(self.references_action)
        self.external_sources_action = QAction(self._external_sources_action_text(), self)
        self.external_sources_action.triggered.connect(lambda: self.open_external_sources())
        self.tools_menu.addAction(self.external_sources_action)
        self.model_functions_action = QAction(tr_ui('関数を定義…'), self)
        self.model_functions_action.triggered.connect(self.model_equation_tab.edit_model_functions)
        self.tools_menu.addAction(self.model_functions_action)
        self.file_menu.addSeparator()
        self.settings_action = QAction(self._settings_action_text(), self)
        self.settings_action.triggered.connect(self.open_settings_dialog)
        self.file_menu.addAction(self.settings_action)
        
        self.exit_action = QAction(self.tr(FILE_EXIT), self)
        self.exit_action.triggered.connect(self.close)
        self.file_menu.addAction(self.exit_action)
        
        # ヘルプメニュー
        self.about_action = QAction(self.tr(ABOUT_APP), self)
        self.about_action.triggered.connect(self.show_about_dialog)
        self.help_menu.addAction(self.about_action)

    def _settings_action_text(self):
        return self.tr(SETTINGS_ACTION_TEXT)

    def _bulk_input_action_text(self):
        return self.tr(BULK_INPUT_ACTION_TEXT)

    def _new_file_confirm_title(self):
        return self.tr(NEW_FILE_CONFIRM_TITLE)

    def _new_file_confirm_text(self):
        return self.tr(NEW_FILE_CONFIRM_TEXT)

    def _unit_validation_tab_text(self):
        return self.tr(UNIT_VALIDATION_TAB_TEXT)

    def open_bulk_input_dialog(self):
        """一括入力モードダイアログを表示"""
        dialog = BulkInputDialog(self, self)
        if dialog.exec_() != BulkInputDialog.Accepted:
            return

        # 値反映後に関連タブを更新
        self.sync_variable_values_with_points()
        if hasattr(self, 'variables_tab'):
            self.variables_tab.restore_selection_state()
        if hasattr(self, 'uncertainty_calculation_tab'):
            self.uncertainty_calculation_tab.update_value_combo()
        if hasattr(self, 'report_tab'):
            self.report_tab.update_report_if_current()

    def get_selected_result_variable(self):
        """共有する計算対象変数を返す。未設定なら先頭の結果変数を採用する。"""
        if self.selected_result_variable in self.result_variables:
            return self.selected_result_variable
        if self.result_variables:
            self.selected_result_variable = self.result_variables[0]
        else:
            self.selected_result_variable = None
        return self.selected_result_variable

    def set_selected_result_variable(self, var_name):
        """不確かさ計算タブとレポートタブで共有する計算対象変数を更新する。"""
        if var_name in self.result_variables:
            self.selected_result_variable = var_name
        elif not self.result_variables:
            self.selected_result_variable = None
        
    def _variable_values_for_save(self):
        save_variable_values = {}
        ordered_variables = list(dict.fromkeys(self.result_variables + self.variables))
        for var_name in ordered_variables:
            var_info = self.variable_values.get(var_name)
            if not isinstance(var_info, dict):
                continue
            cleaned_info = self._normalize_variable_for_save(var_info)

            # 保存時の可読性と差分安定化のため、主要キーの順序を固定する。
            preferred_key_order = ('unit', 'definition', 'type', 'distribution', 'divisor', 'values')
            ordered_info = {}
            for key in preferred_key_order:
                if key in cleaned_info:
                    ordered_info[key] = cleaned_info[key]
            for key, value in cleaned_info.items():
                if key not in ordered_info:
                    ordered_info[key] = value

            save_variable_values[var_name] = ordered_info

        return save_variable_values

    def get_save_data(self):
        """保存するデータを辞書にまとめる"""
        save_variable_values = self._variable_values_for_save()

        # JSON出力の順序は「データを使用するタブの並び順」に合わせる。
        # ※ JSON仕様上、objectの順序は保証されないが、保存ファイルの可読性/差分を安定させる目的で整列する。
        save_data = {
            # DocumentInfoTab
            'document_info': self.document_info_tab.get_document_info()
            if hasattr(self, 'document_info_tab')
            else self.document_info,

            # ModelEquationTab
            'last_equation': self.last_equation,
            'model_notation': self.model_notation,

            # PointSettingsTab / calibration points
            'value_count': self.value_count,
            'current_value_index': self.current_value_index,
            'value_names': self.value_names,

            # VariablesTab
            'variables': self.variables,
            'result_variables': self.result_variables,
            'correlation_coefficients': self.correlation_coefficients,
            'variable_values': save_variable_values,
        }
        if hasattr(self, 'regression_tab') and hasattr(self.regression_tab, 'add_to_save_data'):
            self.regression_tab.add_to_save_data(save_data)
        if self.value_references is not None:
            save_data['value_references'] = copy.deepcopy(self.value_references)
            from src.utils.parameter_formula import prune_parameter_values
            prune_parameter_values(save_data['value_references'],
                [save_variable_values, self.regressions, self.measurement_tables])
        if getattr(self, 'measurement_tables', {}):
            save_data['measurement_tables'] = copy.deepcopy(self.measurement_tables)
        if self.model_functions:
            save_data['model_functions'] = copy.deepcopy(self.model_functions)
        if self.image_assets:
            save_data['image_assets'] = copy.deepcopy(self.image_assets)
        if self.certificate:
            from src.utils.certificate import normalize_certificate
            save_data['certificate'] = normalize_certificate(self.certificate)
        point_ids = set((self.value_references or {}).get('points', []))
        external_data = {
            'external_sources': self.external_sources,
            'external_bindings': {name: binding for name, binding in self.external_bindings.items()
                                  if name in save_variable_values and name not in self.result_variables},
            'point_attributes': {point: attrs for point, attrs in self.point_attributes.items()
                                 if point in point_ids},
        }
        save_data.update({key: copy.deepcopy(value) for key, value in external_data.items() if value})
        return save_data

    def _normalize_value_entry_for_save(self, value_info, allowed_keys):
        """保存時に校正点データを type に応じて正規化する"""
        normalized_value = create_empty_value_dict()
        if isinstance(value_info, dict):
            for key in allowed_keys:
                if key in ('evaluation_mode', 'pooled_standard_deviation', 'pooled_degrees_of_freedom', 'evaluation_note', 'input_source', 'direct_input') and key not in value_info:
                    continue
                normalized_value[key] = value_info.get(key, normalized_value.get(key, ""))
        for key in list(normalized_value.keys()):
            if key not in allowed_keys:
                normalized_value.pop(key, None)
        if not normalized_value.get('calculation_formula'):
            normalized_value.pop('calculation_formula', None)
        if normalized_value.get('input_source'):
            # Persist the source and original direct input, not display caches.
            for key in ('central_value','standard_uncertainty','degrees_of_freedom','measurements',
                        'evaluation_mode','pooled_standard_deviation','pooled_degrees_of_freedom','evaluation_note'):
                normalized_value.pop(key,None)
        return normalized_value

    def _normalize_variable_for_save(self, var_info):
        """保存時に type ごとの不要データを除去したコピーを返す"""
        cleaned_info = copy.deepcopy(var_info)
        var_type = cleaned_info.get('type', 'A')

        values = cleaned_info.get('values', [])
        if not isinstance(values, list):
            values = []
        if len(values) < self.value_count:
            values.extend(create_empty_value_dict() for _ in range(self.value_count - len(values)))
        else:
            values = values[:self.value_count]

        if var_type in self._SAVE_ALLOWED_VAR_KEYS:
            allowed_value_keys = self._SAVE_ALLOWED_VALUE_KEYS[var_type]
            normalized_info = {}
            for key in self._SAVE_ALLOWED_VAR_KEYS[var_type]:
                if key == 'values':
                    normalized_info['values'] = [
                        self._normalize_value_entry_for_save(value_info, allowed_value_keys)
                        for value_info in values
                    ]
                else:
                    normalized_info[key] = cleaned_info.get(key, '')
            return normalized_info

        for value_info in values:
            if isinstance(value_info, dict):
                value_info.pop('source', None)
        cleaned_info['values'] = values
        return cleaned_info
        
    def load_data(self, data, show_message=True, *, file_path=None):
        previous = copy.deepcopy(self.get_save_data())
        selected_result = self.selected_result_variable
        selected_variable = self.variables_tab.handlers.last_selected_variable
        cached_results = copy.deepcopy(getattr(self, "calculation_results", {}))
        applying = False
        try:
            validate_project(data)
            applying = True
            self._apply_data(copy.deepcopy(data))
        except Exception as error:
            try:
                if applying:
                    self._apply_data(previous)
                    self.set_selected_result_variable(selected_result)
                    self.variables_tab.handlers.last_selected_variable = selected_variable
                    self.variables_tab.restore_selection_state()
                    self.calculation_results = cached_results
            except Exception:
                write_error_log("Project rollback failed", details=traceback.format_exc())
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), f"読み込みに失敗しました。作業内容を保持します。\n{error}")
            return False
        if file_path is not None:
            self.current_file_path = file_path
        self.report_tab.update_report_if_current(show_errors=False)
        self._saved_snapshot = self._project_snapshot()
        self._dirty = False
        self.update_window_title()
        if show_message:
            QMessageBox.information(self, self.tr(MESSAGE_SUCCESS), self.tr(FILE_LOADED))
        return True

    def _apply_data(self, data, show_message=False):
        """読み込んだデータでアプリケーションの状態を更新"""
        try:
            self.value_references = copy.deepcopy(data.get('value_references'))
            self.external_sources = data.get('external_sources', {})
            self.external_bindings = data.get('external_bindings', {})
            self.point_attributes = data.get('point_attributes', {})
            from src.utils.certificate import normalize_certificate
            self.certificate = normalize_certificate(data['certificate']) if data.get('certificate') else {}
            self.image_assets = copy.deepcopy(data.get('image_assets', {}))
            self.model_notation = 'workbench'
            self.measurement_tables = copy.deepcopy(data.get('measurement_tables', {}))
            self.reference_errors = {}
            self._reference_signature = None
            self.calculation_results = {}
            self.variables = data.get('variables', [])
            self.result_variables = data.get('result_variables', [])
            self.model_functions = copy.deepcopy(data.get('model_functions', {}))
            self.correlation_coefficients = data.get('correlation_coefficients', {})
            self.variable_values = data.get('variable_values', {})
            self.last_equation = data.get('last_equation', "")
            self.value_count = data.get('value_count', 1)
            self.current_value_index = data.get('current_value_index', 0)
            self.value_names = data.get('value_names', [f"{self.tr(CALIBRATION_POINT_NAME)} {i+1}" for i in range(self.value_count)])
            self.value_count = max(1, len(self.value_names))
            if self.current_value_index >= self.value_count:
                self.current_value_index = self.value_count - 1
            self.selected_result_variable = None
            self.document_info = data.get('document_info', self.document_info)
            if hasattr(self, 'document_info_tab'):
                self.document_info_tab.set_document_info(self.document_info)
            self.prune_variable_values()
            self.sync_variable_values_with_points()
            if hasattr(self, 'variables_tab') and hasattr(self.variables_tab, 'handlers'):
                self.variables_tab.handlers.last_selected_variable = None
                self.variables_tab.handlers.last_selected_value_index = self.current_value_index
            # UIの更新
            if hasattr(self, 'variables_tab'):
                self.variables_tab.update_variable_list(self.variables, self.result_variables)
                self.variables_tab.restore_selection_state()  # 選択状態と詳細表示をリフレッシュ
            if hasattr(self, 'model_equation_tab'):
                self.model_equation_tab.set_equation(self.last_equation)
            if hasattr(self, 'regression_tab'):
                if hasattr(self.regression_tab, 'load_from_data'):
                    self.regression_tab.load_from_data(data)
                self.regression_tab.refresh_model_list()

            # 結果変数を含め、すべての変数に必須フィールドを補完
            for var in self.result_variables:
                self.ensure_variable_initialized(var, is_result=True)
            for var in self.variables:
                if var not in self.result_variables:
                    self.ensure_variable_initialized(var)
            for var_data in self.variable_values.values():
                if not isinstance(var_data, dict):
                    continue
                distribution = var_data.get('distribution')
                if distribution:
                    normalized = get_distribution_translation_key(distribution)
                    if normalized:
                        var_data['distribution'] = normalized
                if var_data.get('type') == 'A':
                    # Initialize derived fields before establishing the saved state.
                    for value in var_data.get('values', []):
                        if 'evaluation_mode' in value and not value.get('input_source'):
                            try:
                                value.update(evaluate_type_a_value(value))
                            except (ValueError, decimal.DecimalException):
                                # Keep invalid input available for the calculation UI to diagnose.
                                continue

            if hasattr(self, 'correlation_tab'):
                self.correlation_tab.refresh_matrix()
            # 不確かさ計算タブの計算・テーブル再構築
            if hasattr(self, 'uncertainty_calculation_tab'):
                self.uncertainty_calculation_tab.update_result_combo()
                result_var = self.uncertainty_calculation_tab.result_combo.currentText()
                if result_var:
                    self.uncertainty_calculation_tab.on_result_changed(result_var)
                else:
                    self.uncertainty_calculation_tab.update_value_combo()
            if hasattr(self, 'monte_carlo_tab'):
                self.monte_carlo_tab.refresh_controls()
            # レポートの選択肢を更新
            if hasattr(self, 'report_tab'):
                self.report_tab.update_variable_list(self.variables, self.result_variables)
            if show_message:
                QMessageBox.information(self, self.tr(MESSAGE_SUCCESS), self.tr(FILE_LOADED))
             
        except Exception:
            raise

    def new_file(self):
        """新規ドキュメントを作成して初期状態に戻す"""
        if not self._confirm_unsaved():
            return
        self._remove_recovery()

        empty_data = {
            'document_info': {
                'document_number': '',
                'document_name': '',
                'version_info': '',
                'description_markdown': '',
                'description_html': '',
                'revision_history': '',
            },
            'last_equation': '',
            'model_notation': 'workbench',
            'value_count': 1,
            'current_value_index': 0,
            'value_names': [f"{self.tr(CALIBRATION_POINT_NAME)} 1"],
            'variables': [],
            'result_variables': [],
            'correlation_coefficients': {},
            'variable_values': {},
            'regressions': {},
        }
        self.load_data(empty_data, show_message=False)
        self.set_current_file_path(None)

    def _write_save_data_to_path(self, file_path):
        from src.utils.image_assets import prune_unreferenced_image_assets

        self.refresh_references()
        data = self.get_save_data()
        prune_unreferenced_image_assets(data)
        old_dir = Path(os.path.abspath(os.fspath(self.current_file_path))).parent if self.current_file_path else Path.cwd()
        new_dir = Path(os.path.abspath(os.fspath(file_path))).parent
        if old_dir != new_dir:
            cmc = data.get('certificate', {}).get('cmc')
            if cmc:
                cmc['path'] = str((old_dir / cmc['path']).resolve())
            for source in data.get('external_sources', {}).values():
                source['path'] = str((old_dir / source['path']).resolve())
                if 'image_dir' in source:
                    source['image_dir'] = str((old_dir / source['image_dir']).resolve())
        write_project(file_path, data)
        if data.get('certificate', {}).get('cmc'):
            self.certificate['cmc'] = data['certificate']['cmc']
        self.external_sources = data.get('external_sources', {})
        self.image_assets = copy.deepcopy(data.get('image_assets', {}))
        self._saved_snapshot = self._project_snapshot()
        self._dirty = False
        self._remove_recovery()
        self.update_window_title()

    def save_file(self):
        """上書き保存（保存先が未設定の場合は「名前を付けて保存」）"""
        if not self.current_file_path:
            return self.save_file_as()

        try:
            self._write_save_data_to_path(self.current_file_path)
            QMessageBox.information(self, self.tr(MESSAGE_SUCCESS), self.tr(FILE_SAVED))
            return True
        except Exception as e:
            self.log_error(f"ファイル保存エラー: {str(e)}", "ファイル保存エラー", details=traceback.format_exc())
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), self.tr(FILE_SAVE_ERROR) + f"\n{str(e)}")

    def save_file_as(self):
        """名前を付けて保存"""
        try:
            options = QFileDialog.Options()
            file_path, selected_filter = QFileDialog.getSaveFileName(
                self,
                self.tr(SAVE_DIALOG_TITLE),
                "",
                "Calibration Project (*.cutp);;ZIP Files (*.zip);;JSON Files (*.json)",
                options=options
            )

            if not file_path:
                return False

            if not Path(file_path).suffix:
                extension = '.json' if '*.json' in selected_filter else '.zip' if '*.zip' in selected_filter else '.cutp'
                file_path += extension

            self._write_save_data_to_path(file_path)
            self.set_current_file_path(file_path)
            QMessageBox.information(self, self.tr(MESSAGE_SUCCESS), self.tr(FILE_SAVED))
            return True

        except Exception as e:
            self.log_error(f"ファイル保存エラー: {str(e)}", "ファイル保存エラー", details=traceback.format_exc())
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), self.tr(FILE_SAVE_ERROR) + f"\n{str(e)}")
            
    def open_file(self):
        """ファイルを開く"""
        try:
            options = QFileDialog.Options()
            file_path, _ = QFileDialog.getOpenFileName(
                self,
                self.tr(OPEN_DIALOG_TITLE),
                "",
                "Calibration Projects (*.cutp *.zip *.json);;All Files (*)",
                options=options
            )
            
            if file_path:
                if not self._confirm_unsaved():
                    return
                loaded_data = read_project(file_path)
                if self.load_data(loaded_data, file_path=file_path):
                    self._remove_recovery()
                
        except FileNotFoundError:
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), self.tr(FILE_NOT_FOUND))
        except json.JSONDecodeError:
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), self.tr(INVALID_FILE_FORMAT))
        except Exception as e:
            self.log_error(f"ファイル読み込みエラー: {str(e)}", "ファイル読み込みエラー", details=traceback.format_exc())
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), self.tr(FILE_LOAD_ERROR) + f"\n{str(e)}")
            
    def on_tab_changed(self, index):
        """タブが切り替えられたときの処理"""
        if index == 5:  # 不確かさ計算タブ
            self.uncertainty_calculation_tab.update_result_combo()
            self.uncertainty_calculation_tab.update_value_combo()
            result_var = self.uncertainty_calculation_tab.result_combo.currentText()
            if result_var:
                try:
                    equation = self.uncertainty_calculation_tab.equation_handler.get_target_equation(result_var)
                    if equation:
                        self.uncertainty_calculation_tab.calculate_sensitivity_coefficients(equation)
                except Exception as e:
                    self.log_error(f"計算タブ切替エラー: {str(e)}", details=traceback.format_exc())
                    self.uncertainty_calculation_tab._clear_calculation_display()
                    self.uncertainty_calculation_tab.warning_label.setText(str(e))
                    self.uncertainty_calculation_tab.warning_label.show()
        elif index == 6:
            if hasattr(self, 'monte_carlo_tab'):
                self.monte_carlo_tab.refresh_controls()
        elif index == 7:
            if hasattr(self, 'report_tab'):
                self.report_tab.update_variable_list(self.variables, self.result_variables)
                self.report_tab.update_report()
        elif index == 8:
            self.partial_derivative_tab.update_equation_display()
        elif index == 4:  # 変数タブ（indexはタブ順に応じて調整）
            if hasattr(self, 'variables_tab'):
                self.variables_tab.restore_selection_state()
        elif index == 10:
            if hasattr(self, 'unit_validation_tab'):
                self.unit_validation_tab.refresh()
            
    def add_variable(self, var_name):
        """変数を追加"""
        if var_name not in self.variables:
            self.variables.append(var_name)
            self.ensure_variable_initialized(var_name)
            self.variables_tab.update_variable_list(self.variables, [])
            
    def remove_variable(self, var_name):
        """変数を削除"""
        if var_name in self.variables:
            self.variables.remove(var_name)
            if var_name in self.variable_values:
                del self.variable_values[var_name]
            self.variables_tab.update_variable_list(self.variables, [])

    def ensure_variable_initialized(self, var_name, is_result=False):
        """変数用の辞書を初期化（単位を含む）"""
        if var_name not in self.variable_values or not isinstance(self.variable_values[var_name], dict):
            self.variable_values[var_name] = {}

        var_info = self.variable_values[var_name]

        # 基本フィールドの初期化
        var_info.setdefault('unit', '')
        var_info.setdefault('definition', '')

        # 既存のタイプを尊重しつつ、結果変数であれば'result'を設定
        if is_result:
            var_info['type'] = 'result'
        else:
            var_info.setdefault('type', 'A')

        # values リストを校正点数に合わせて初期化
        values = var_info.get('values', [])
        if not isinstance(values, list):
            values = []
        required_values = max(1, getattr(self, 'value_count', 1))
        if len(values) < required_values:
            values.extend(create_empty_value_dict() for _ in range(required_values - len(values)))
        var_info['values'] = values

        self.variable_values[var_name] = var_info
        return var_info

    def sync_variable_values_with_points(self):
        """校正点数に合わせて変数の値リストを整合させる"""
        required_values = max(1, getattr(self, 'value_count', 1))
        for var_name, var_info in self.variable_values.items():
            if not isinstance(var_info, dict):
                continue
            values = var_info.get('values', [])
            if not isinstance(values, list):
                values = []
            if len(values) < required_values:
                values.extend(create_empty_value_dict() for _ in range(required_values - len(values)))
            elif len(values) > required_values:
                values = values[:required_values]
            var_info['values'] = values

    def prune_variable_values(self):
        """現在の変数リストにない値データを削除する"""
        active_variables = set(self.variables) | set(self.result_variables)
        stale_keys = [key for key in self.variable_values.keys() if key not in active_variables]
        for key in stale_keys:
            if self.value_references is not None:
                ident = self.value_references["variables"].pop(key, None)
                self.value_references['rules'].pop(ident, None)
            self.external_bindings.pop(key, None)
            del self.variable_values[key]
        if self.value_references is not None:
            from src.utils.parameter_formula import prune_parameter_values
            prune_parameter_values(self.value_references, [self.variable_values, self.regressions, self.measurement_tables])
            
    def detect_variables(self):
        """変数の検出と変数タブの更新"""
        try:
            self.prune_variable_values()
            self.get_selected_result_variable()
            if hasattr(self, 'variables_tab'):
                self.variables_tab.update_variable_list(
                    self.variables,
                    self.result_variables
                )
            if hasattr(self, 'correlation_tab'):
                self.correlation_tab.refresh_matrix()
            if hasattr(self, 'uncertainty_calculation_tab'):
                self.uncertainty_calculation_tab.update_result_combo()
            if hasattr(self, 'monte_carlo_tab'):
                self.monte_carlo_tab.refresh_controls()
            if hasattr(self, 'report_tab'):
                self.report_tab.update_variable_list(
                    self.variables,
                    self.result_variables
                )
        except Exception as e:
            self.log_error(f"変数の検出エラー: {str(e)}", "変数検出エラー", details=traceback.format_exc())
             
    def show_about_dialog(self):
        """Aboutダイアログを表示"""
        dialog = AboutDialog(self)
        dialog.exec_()

    def open_settings_dialog(self):
        """アプリ設定ダイアログを表示して保存する"""
        config_loader = ConfigLoader()
        dialog = SettingsDialog(config_loader, self)
        if dialog.exec_() != SettingsDialog.Accepted:
            return

        values = dialog.get_values()

        if not config_loader.config.has_section("Calculation"):
            config_loader.config.add_section("Calculation")
        if not config_loader.config.has_section("UncertaintyRounding"):
            config_loader.config.add_section("UncertaintyRounding")
        if not config_loader.config.has_section("Language"):
            config_loader.config.add_section("Language")
        if not config_loader.config.has_section("CalibrationPoints"):
            config_loader.config.add_section("CalibrationPoints")

        config_loader.config.set("Calculation", "precision", values["calculation_precision"])
        config_loader.config.set("Calculation", "apply_cmc", values["apply_cmc"])
        config_loader.config.set("UncertaintyRounding", "significant_digits", values["rounding_significant_digits"])
        config_loader.config.set("UncertaintyRounding", "rounding_mode", values["rounding_mode"])
        config_loader.config.set("Language", "current", values["language_current"])
        config_loader.config.set("Language", "use_system_locale", values["language_use_system_locale"])
        config_loader.config.set("CalibrationPoints", "min_count", values["calibration_min_count"])
        config_loader.config.set("CalibrationPoints", "max_count", values["calibration_max_count"])

        if not config_loader.save_config():
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), self.tr(FILE_SAVE_ERROR))
            return

        self.language_manager.config = config_loader
        use_system = values["language_use_system_locale"] == "true"
        if use_system:
            system_language = QLocale.system().name()[:2]
            self.language_manager.current_language = (
                system_language if system_language in ['ja', 'en'] else 'en'
            )
        else:
            self.language_manager.current_language = values["language_current"]
        self.language_manager.load_language()
        self.retranslate_ui()
        self.uncertainty_calculation_tab.refresh_cmc_comparison()
        self.report_tab.update_report_if_current(show_errors=False)
        QMessageBox.information(self, self.tr(MESSAGE_SUCCESS), self.tr(FILE_SAVED))
        
    def log_error(self, message, error_type="エラー", details=None):
        """エラーログの記録"""
        write_error_log(message, error_type, details=details)
        
    def change_language(self, language_code):
        """言語を動的に変更する"""
        # システムロケールの使用をオフにする
        self.language_manager.toggle_system_locale(False)
        if hasattr(self, 'system_locale_action'):
            self.system_locale_action.setChecked(False)
        
        if self.language_manager.change_language(language_code):
            # 新しい言語をロード
            self.language_manager.load_language()
            # UIを再翻訳
            self.retranslate_ui()
    
    def toggle_system_locale(self, checked):
        """システムロケール使用の切り替え"""
        self.language_manager.toggle_system_locale(checked)
        # 新しい設定で言語をロード
        self.language_manager.load_language()
        # UIを再翻訳
        self.retranslate_ui()
    

    
    def changeEvent(self, event):
        """イベント処理（言語変更イベントを検知）"""
        if event.type() == QEvent.LanguageChange:
            self.retranslate_ui()
        super().changeEvent(event)
    
    def retranslate_ui(self):
        """UIのテキストを現在の言語で更新"""
        # ウィンドウタイトル
        self.update_window_title()
        
        # タブのタイトル
        self.tab_widget.setTabText(0, self.tr(DOCUMENT_INFO_TAB))
        self.tab_widget.setTabText(1, self.tr(TAB_EQUATION))
        self.tab_widget.setTabText(2, self.tr(TAB_REGRESSION))
        self.tab_widget.setTabText(3, self.tr(POINT_SETTINGS_TAB))
        self.tab_widget.setTabText(4, self.tr(TAB_VARIABLES))
        self.tab_widget.setTabText(5, self.tr(TAB_CALCULATION))
        self.tab_widget.setTabText(6, self.tr(TAB_MONTE_CARLO))
        self.tab_widget.setTabText(7, self.tr(TAB_REPORT))
        self.tab_widget.setTabText(8, self.tr(PARTIAL_DERIVATIVE))
        self.tab_widget.setTabText(9, self.tr(TAB_CORRELATION))
        self.tab_widget.setTabText(10, self._unit_validation_tab_text())

        # 各タブのUIテキストを更新
        if hasattr(self, 'document_info_tab') and hasattr(self.document_info_tab, 'retranslate_ui'):
            self.document_info_tab.retranslate_ui()

        if hasattr(self, 'model_equation_tab') and hasattr(self.model_equation_tab, 'retranslate_ui'):
            self.model_equation_tab.retranslate_ui()
            
        if hasattr(self, 'variables_tab') and hasattr(self.variables_tab, 'retranslate_ui'):
            self.variables_tab.retranslate_ui()

        if hasattr(self, 'correlation_tab') and hasattr(self.correlation_tab, 'retranslate_ui'):
            self.correlation_tab.retranslate_ui()

        if hasattr(self, 'regression_tab') and hasattr(self.regression_tab, 'retranslate_ui'):
            self.regression_tab.retranslate_ui()
            
        if hasattr(self, 'uncertainty_calculation_tab') and hasattr(self.uncertainty_calculation_tab, 'retranslate_ui'):
            self.uncertainty_calculation_tab.retranslate_ui()

        if hasattr(self, 'monte_carlo_tab') and hasattr(self.monte_carlo_tab, 'retranslate_ui'):
            self.monte_carlo_tab.retranslate_ui()
            
        if hasattr(self, 'partial_derivative_tab') and hasattr(self.partial_derivative_tab, 'retranslate_ui'):
            self.partial_derivative_tab.retranslate_ui()
            
        if hasattr(self, 'report_tab') and hasattr(self.report_tab, 'retranslate_ui'):
            self.report_tab.retranslate_ui()

        if hasattr(self, 'point_settings_tab') and hasattr(self.point_settings_tab, 'retranslate_ui'):
            self.point_settings_tab.retranslate_ui()

        if hasattr(self, 'unit_validation_tab') and hasattr(self.unit_validation_tab, 'retranslate_ui'):
            self.unit_validation_tab.retranslate_ui()
        
        # メニューバーの更新
        self.update_menu_bar_text()

    def select_model_equation_tab(self):
        """モデル式タブを選択"""

        self.tab_widget.setCurrentIndex(1)
        
    def select_variables_tab(self):
        """変数管理タブを選択"""
        self.tab_widget.setCurrentIndex(4)
        
    def select_report_tab(self):
        """レポートタブを選択"""
        self.tab_widget.setCurrentIndex(7)

    # ... existing code ... 

    def _project_snapshot(self):
        data = self.get_save_data()
        data.pop("current_value_index", None)
        return json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)

    def calculation_input_signature(self):
        return json.dumps([self.last_equation,self.model_functions,self._variable_values_for_save(),self.correlation_coefficients,
            self.regressions,getattr(self,'measurement_tables',{}),self.value_references],sort_keys=True,default=str)

    def _check_modified(self):
        previous_reference_signature = self._reference_signature
        self.refresh_references()
        if previous_reference_signature != self._reference_signature:
            tab = self.uncertainty_calculation_tab
            tab.on_result_changed(tab.result_combo.currentText())
        inputs = self.calculation_input_signature
        if inputs() != getattr(self,'_calculation_input_signature',None):
            self.calculation_results = {}
            self.monte_carlo_tab._invalidate_results(clear_display=True)
            tab = self.uncertainty_calculation_tab
            tab.on_result_changed(tab.result_combo.currentText())
            self._calculation_input_signature = inputs()
        self._dirty = self._project_snapshot() != self._saved_snapshot
        self.update_window_title()
        return self._dirty

    def _confirm_unsaved(self):
        if not self._check_modified():
            return True
        reply = QMessageBox.question(self, "未保存の変更", "変更内容を保存しますか？",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                                     QMessageBox.Save)
        if reply == QMessageBox.Save:
            return bool(self.save_file())
        return reply == QMessageBox.Discard

    def _remove_recovery(self):
        self._recovery_snapshot = None
        path = getattr(self, "_recovery_path", None)
        if path:
            path.unlink(missing_ok=True)
        lock = getattr(self, "_recovery_lock", None)
        if lock:
            lock.unlock()
            self._recovery_lock = None

    def _autosave_recovery(self):
        if not self._check_modified():
            self._remove_recovery()
            return
        snapshot = self._project_snapshot()
        if snapshot == getattr(self, "_recovery_snapshot", None) and self._recovery_path.exists():
            return
        if self._dirty:
            try:
                self._recovery_path.parent.mkdir(parents=True, exist_ok=True)
                if not getattr(self, "_recovery_lock", None):
                    lock = QLockFile(str(self._recovery_path) + ".lock")
                    if not lock.tryLock(0):
                        return
                    self._recovery_lock = lock
                write_project(self._recovery_path, self.get_save_data())
                self._recovery_snapshot = snapshot
            except Exception:
                write_error_log("Recovery save failed", details=traceback.format_exc())

    def _offer_recovery(self):
        if not self.isVisible():
            return
        candidates = sorted(list(self._recovery_path.parent.glob("recovery-*.json")) +
                            list(self._recovery_path.parent.glob("recovery-*.cutp")),
                            key=lambda path: path.stat().st_mtime, reverse=True)
        if not candidates:
            return
        recovery_lock = None
        for candidate in candidates:
            lock = QLockFile(str(candidate) + ".lock")
            if lock.tryLock(0):
                path = candidate
                recovery_lock = lock
                break
        if recovery_lock is None:
            return
        reply = QMessageBox.question(self, "作業内容の復旧", "前回の未保存データを復旧しますか？",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if reply == QMessageBox.Yes:
            try:
                data = read_project(path)
                baseline = self._saved_snapshot
                if self.load_data(data, show_message=False):
                    self.set_current_file_path(None)
                    self._saved_snapshot = baseline
                    self._check_modified()
                    self._autosave_recovery()
                    path.unlink(missing_ok=True)
            except Exception as error:
                QMessageBox.warning(self, "復旧エラー", str(error))
        else:
            path.unlink(missing_ok=True)
        recovery_lock.unlock()

    def closeEvent(self, event):
        if self.isVisible() and not self._confirm_unsaved():
            event.ignore()
            return
        self._remove_recovery()
        self._change_timer.stop()
        self._recovery_timer.stop()
        event.accept()

    def _external_sources_action_text(self):
        if self.language_manager.current_language == 'ja':
            return '外部データ参照...'
        return 'External Data Sources...'

    def open_external_sources(self, *, variable=None):
        from src.dialogs.external_sources_dialog import ExternalSourcesDialog
        ExternalSourcesDialog(self, variable=variable).exec()

    def apply_external_data(self, data):
        saved_snapshot = self._saved_snapshot
        tab = self.variables_tab
        selected_variable = tab.handlers.current_variable
        if not self.load_data(data, show_message=False):
            return False
        item = find_variable_item(tab.variable_list, selected_variable)
        if item is not None:
            tab.variable_list.setCurrentItem(item)
        self._saved_snapshot = saved_snapshot
        self._dirty = self._project_snapshot() != saved_snapshot
        self.update_window_title()
        return True

    def open_value_references(self, variable=None):
        if isinstance(variable, str):
            from src.dialogs.parameter_formula_dialog import ParameterFormulaDialog
            ParameterFormulaDialog(self, variable).exec()
            return
        from src.dialogs.value_references_dialog import ValueReferencesDialog
        ValueReferencesDialog(self).exec()

    def _reference_inputs(self, variable_values, precision):
        return [self.value_references, variable_values, getattr(self, 'regressions', {}),
                getattr(self, 'measurement_tables', {}), precision]

    def _raw_reference_signature(self, precision):
        return json.dumps(
            [self.variables, self.result_variables, self.value_count,
             self._reference_inputs(self.variable_values, precision)], default=str
        )

    def refresh_references(self):
        if self.value_references is None or getattr(self, '_refreshing_references', False):
            return
        from src.utils.value_references import evaluate_half_widths
        precision = ConfigLoader.read_cached().get_precision()
        raw_signature = self._raw_reference_signature(precision)
        if self._reference_signature is not None and raw_signature == self._last_raw_reference_signature:
            return
        signature = json.dumps(
            self._reference_inputs(self._variable_values_for_save(), precision), sort_keys=True, default=str
        )
        if signature == self._reference_signature:
            self._last_raw_reference_signature = raw_signature
            return
        self._refreshing_references = True
        try:
            results = evaluate_half_widths(self.value_references, self.variable_values, self)
            self.reference_errors = {}
            for (name, index), result in results.items():
                if result['error']:
                    self.reference_errors[(name,index)] = result['error']
                info = self.variable_values.get(name, {})
                values = info.get('values', [])
                if info.get('type') == 'B' and index < len(values):
                    values[index]['half_width'] = str(result['value']) if not result['error'] else ''
                    values[index]['standard_uncertainty'] = str(result['uncertainty']) if not result['error'] else ''
            self.calculation_results = {}
            calc = getattr(self, 'uncertainty_calculation_tab', None)
            if calc and not calc._updating_table:
                calc._clear_calculation_display()
            if hasattr(self, 'monte_carlo_tab'):
                self.monte_carlo_tab._invalidate_results(clear_display=True)
            self._reference_signature = json.dumps(
                self._reference_inputs(self._variable_values_for_save(), precision), sort_keys=True, default=str
            )
            self._last_raw_reference_signature = self._raw_reference_signature(precision)
            tab = self.variables_tab
            name = tab.handlers.current_variable
            index = tab.value_combo.currentIndex()
            ident = self.value_references['variables'].get(name)
            if ident in self.value_references['rules'] and self.variable_values.get(name,{}).get('type') == 'B' and index >= 0:
                values = self.variable_values[name]['values'][index]
                for field in ('half_width','standard_uncertainty'):
                    widget = tab.type_b_widgets[field]
                    widget.blockSignals(True)
                    widget.setText(str(values.get(field,'')))
                    widget.setToolTip(self.reference_errors.get((name,index),''))
                    widget.blockSignals(False)
        finally:
            self._refreshing_references = False
