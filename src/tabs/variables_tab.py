from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QComboBox, QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox,
    QGroupBox, QFormLayout, QSpinBox, QDoubleSpinBox, QCheckBox, QRadioButton,
    QButtonGroup, QSplitter, QFrame, QScrollArea, QGridLayout, QSizePolicy,
    QListWidget, QListWidgetItem, QTextEdit, QWidget
)
from PySide6.QtCore import Qt, Signal, Slot
from ..utils.config_loader import ConfigLoader
import traceback
from ..utils.app_logger import log_debug, log_error
from decimal import Decimal, InvalidOperation
from ..utils.number_formatter import format_zero_safe_str
from ..utils.variable_utils import (
    calculate_type_a_uncertainty,
    calculate_type_b_uncertainty,
    format_divisor_display,
    get_distribution_divisor,
    get_distribution_translation_key,
    create_empty_value_dict,
    find_variable_item
)
from ..utils.calculation_utils import evaluate_formula
from .variables_tab_handlers import VariablesTabHandlers
from .base_tab import BaseTab
from ..utils.translation_keys import *
from ..widgets.image_description_edit import ImageDescriptionEdit
from ..utils.ui_translation import tr_ui

class VariablesTab(BaseTab):
    """量管理/量の値管理タブ"""
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.handlers = VariablesTabHandlers(self)
        self._syncing_measurements = False
        self.setup_ui()

    def retranslate_ui(self):
        """UIのテキストを現在の言語で更新"""
        # グループボックスのタイトル
        self.value_select_group.setTitle(self.tr(CALIBRATION_POINT_SELECTION))
        self.variable_list_group.setTitle(self.tr(VARIABLE_LIST_AND_VALUES))
        self.settings_group.setTitle(self.tr(VARIABLE_DETAIL_SETTINGS))
        
        # ラベル
        self.var_label.setText(self.tr(VARIABLE_MODE) + ":")
        self.update_mode_display()
            
        self.unit_label.setText(self.tr(LABEL_UNIT) + ":")
        self.definition_label.setText(self.tr(LABEL_DEFINITION) + ":")
        self.uncertainty_type_label.setText(self.tr(UNCERTAINTY_TYPE) + ":")
        
        # ラジオボタン
        self.type_a_radio.setText(self.tr(TYPE_A))
        self.type_b_radio.setText(self.tr(TYPE_B))
        self.type_fixed_radio.setText(self.tr(FIXED_VALUE))
        
        # TypeA用ウィジェット
        self.type_a_widgets['measurements'].setPlaceholderText(self.tr(MEASUREMENT_VALUES_PLACEHOLDER))
        self.type_a_measurement_mode_label.setText(self.tr(TYPE_A_INPUT_MODE) + ":")
        self.type_a_measurement_mode_combo.setItemText(0, self.tr(TYPE_A_INPUT_MODE_CSV))
        self.type_a_measurement_mode_combo.setItemText(1, self.tr(TYPE_A_INPUT_MODE_TABLE))
        self.type_a_add_measurement_row_button.setToolTip(self.tr(TYPE_A_ADD_MEASUREMENT))
        self.type_a_remove_measurement_row_button.setToolTip(self.tr(TYPE_A_REMOVE_MEASUREMENT))
        self.type_a_measurements_table.setHorizontalHeaderLabels([self.tr(MEASUREMENT_VALUES)])
        self.measurement_values_label.setText(self.tr(MEASUREMENT_VALUES) + ":")
        self.degrees_of_freedom_label_a.setText(self.tr(DEGREES_OF_FREEDOM) + ":")
        self.central_value_label_a.setText(self.tr(CENTRAL_VALUE) + ":")
        self.standard_uncertainty_label_a.setText(self.tr(STANDARD_UNCERTAINTY) + ":")
        self.detail_description_label_a.setText(self.tr(DETAIL_DESCRIPTION) + ":")

        # 回帰モデル用ウィジェット
        
        # TypeB用ウィジェット
        # 分布コンボボックスの項目を更新
        distribution_signals_blocked = self.type_b_widgets['distribution'].blockSignals(True)
        current_distribution = self.type_b_widgets['distribution'].currentData()
        self.type_b_widgets['distribution'].clear()
        for code, label in self.get_distribution_options():
            self.type_b_widgets['distribution'].addItem(label, code)
        if current_distribution:
            index = self.type_b_widgets['distribution'].findData(current_distribution)
            if index >= 0:
                self.type_b_widgets['distribution'].setCurrentIndex(index)
        if self.type_b_widgets['distribution'].currentIndex() < 0:
            self.type_b_widgets['distribution'].setCurrentIndex(0)
        self.type_b_widgets['distribution'].blockSignals(distribution_signals_blocked)
        
        self.distribution_label.setText(self.tr(DISTRIBUTION) + ":")
        self.divisor_label.setText(self.tr(DIVISOR) + ":")
        self.degrees_of_freedom_label_b.setText(self.tr(DEGREES_OF_FREEDOM) + ":")
        self.central_value_label_b.setText(self.tr(CENTRAL_VALUE) + ":")
        self.half_width_label.setText(self.tr(HALF_WIDTH) + ":")
        self.type_b_widgets['reference_button'].setText(tr_ui('参照式を設定'))
        self.standard_uncertainty_label_b.setText(self.tr(STANDARD_UNCERTAINTY) + ":")
        self.detail_description_label_b.setText(self.tr(DETAIL_DESCRIPTION) + ":")
        
        # 固定値用ウィジェット
        self.central_value_label_fixed.setText(self.tr(CENTRAL_VALUE) + ":")
        self.detail_description_label_fixed.setText(self.tr(DETAIL_DESCRIPTION) + ":")
        self.input_source_caption.setText(tr_ui('評価値の入力元'))
        self.type_a_caption.setText(tr_ui('Type A評価'))
        self._retranslate_evaluation_controls()
        
        # 変数リストを更新
        self.update_variable_list(self.parent.variables, self.parent.result_variables)

    def update_mode_display(self):
        name = self.handlers.current_variable
        if name is None or name not in self.parent.variable_values:
            self.mode_display.setText(self.tr(NOT_SELECTED))
        else:
            self.mode_display.setText(tr_ui('計算結果') if name in self.parent.result_variables else tr_ui('入力量'))
        self.update_external_data_control()

    def update_external_data_control(self):
        name = self.handlers.current_variable
        available = name in self.parent.variables and name not in self.parent.result_variables
        binding = self.parent.external_bindings.get(name)
        self.external_data_label.setText(tr_ui('外部データ'))
        self.external_data_button.setText(tr_ui('読み取り設定を編集…') if binding else tr_ui('CSV・JSONから取り込む…'))
        hint = tr_ui('この量の全校正点に対する外部データの読み取りを設定します。')
        if binding:
            source_id = binding['source_id']
            source = self.parent.external_sources.get(source_id, {})
            hint += '\n' + source.get('path', source_id)
        self.external_data_button.setToolTip(hint)
        self.settings_group.layout().setRowVisible(self.external_data_button, available)

    def edit_external_data(self):
        name = self.handlers.current_variable
        if name in self.parent.variables and name not in self.parent.result_variables:
            self.parent.open_external_sources(variable=name)

    def _retranslate_evaluation_controls(self):
        from ..utils.variable_utils import TYPE_A_MODES
        name = getattr(self.handlers,'current_variable',None)
        info = self.parent.variable_values.get(name,{})
        index = self.value_combo.currentIndex()
        values = info.get('values',[])
        value = values[index] if 0 <= index < len(values) else {}
        self.update_type_a_input_source_label(value)
        mode = value.get('evaluation_mode','sample')
        self.type_a_evaluation_button.setText(tr_ui('評価方法：')+tr_ui(TYPE_A_MODES.get(mode,mode))+'…')

    def update_type_a_input_source_label(self, value):
        source = value.get('input_source')
        if source:
            kind = tr_ui('回帰…') if source.get('kind') == 'regression' else tr_ui('測定表…')
            caption = tr_ui('入力元：') + kind
        elif self.handlers.current_variable in self.parent.external_bindings:
            caption = tr_ui('入力元：保存済みの値…')
        else:
            caption = tr_ui('入力元：直接入力…')
        self.input_source_button.setText(caption)

    @staticmethod
    def _set_signals_blocked(widgets, blocked):
        for widget in widgets:
            widget.blockSignals(blocked)

    @staticmethod
    def _format_value_for_input(value):
        if value is None:
            return ""
        text = str(value).strip()
        if not text:
            return ""
        try:
            dec = Decimal(text)
            if dec.is_finite() and dec == 0:
                return format_zero_safe_str(value)
        except (InvalidOperation, ValueError):
            pass
        if isinstance(value, (int, float, Decimal)) or (isinstance(value, str) and value.replace('.', '', 1).isdigit()):
            return f"{float(value):.15g}"
        return str(value)

    def setup_ui(self):
        main_layout = QHBoxLayout()  # メインレイアウトを水平方向に変更
        
        # 左側のレイアウト（値の設定関連と量一覧）
        left_layout = QVBoxLayout()
        
        # 1. 値の選択（校正点設定タブで管理された校正点から選択）
        self.value_select_group = QGroupBox(self.tr(CALIBRATION_POINT_SELECTION))
        value_select_layout = QVBoxLayout()
        self.value_combo = QComboBox()
        self.value_combo.currentIndexChanged.connect(self.handlers.on_value_selected)
        value_select_layout.addWidget(self.value_combo)
        self.value_select_group.setLayout(value_select_layout)
        left_layout.addWidget(self.value_select_group)
        
        # 2. 量一覧
        self.variable_list_group = QGroupBox(self.tr(VARIABLE_LIST_AND_VALUES))
        var_list_layout = QVBoxLayout()
        variable_info_layout = QHBoxLayout()
        self.var_label = QLabel(self.tr(VARIABLE_MODE) + ":")
        self.mode_display = QLabel(self.tr(NOT_SELECTED))
        variable_info_layout.addWidget(self.var_label)
        variable_info_layout.addWidget(self.mode_display)
        var_list_layout.addLayout(variable_info_layout)
        self.variable_list = QListWidget()
        self.variable_list.setMinimumHeight(260)
        self.variable_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.variable_list.currentItemChanged.connect(self.handlers.on_variable_selected)
        var_list_layout.addWidget(self.variable_list)
        self.variable_list_group.setLayout(var_list_layout)
        left_layout.addWidget(self.variable_list_group, 1)
        
        left_layout.addStretch()  # 下部に余白を追加
        
        # 右側のレイアウト（量詳細設定のみ）
        right_layout = QVBoxLayout()
        
        # 4. 量詳細設定
        self.settings_group = QGroupBox(self.tr(VARIABLE_DETAIL_SETTINGS))
        settings_layout = QFormLayout()
        
        # 単位
        self.unit_input = QLineEdit()
        self.unit_input.textChanged.connect(self.handlers.on_unit_changed)
        self.unit_label = QLabel(self.tr(LABEL_UNIT) + ":")
        settings_layout.addRow(self.unit_label, self.unit_input)
        
        # 定義フィールドを追加
        self.definition_input = ImageDescriptionEdit(self.parent)
        self.definition_input.setAcceptRichText(False)
        self.definition_input.setMaximumHeight(100)
        self.definition_input.textChanged.connect(self.handlers.on_definition_changed)
        self.definition_label = QLabel(self.tr(DEFINITION) + ":")
        settings_layout.addRow(self.definition_label, self.definition_input)
        
        # 2段落目：不確かさ種類
        uncertainty_type_layout = QHBoxLayout()
        self.type_a_radio = QRadioButton(self.tr(TYPE_A))
        self.type_b_radio = QRadioButton(self.tr(TYPE_B))
        self.type_fixed_radio = QRadioButton(self.tr(FIXED_VALUE))
        self.type_a_radio.toggled.connect(self.handlers.on_type_changed)
        self.type_b_radio.toggled.connect(self.handlers.on_type_changed)
        self.type_fixed_radio.toggled.connect(self.handlers.on_type_changed)
        uncertainty_type_layout.addWidget(self.type_a_radio)
        uncertainty_type_layout.addWidget(self.type_b_radio)
        uncertainty_type_layout.addWidget(self.type_fixed_radio)
        self.uncertainty_type_label = QLabel(self.tr(UNCERTAINTY_TYPE) + ":")
        settings_layout.addRow(self.uncertainty_type_label, uncertainty_type_layout)

        # 区切り線を追加
        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setFrameShadow(QFrame.Plain)
        separator.setFixedHeight(1)
        separator.setStyleSheet("QFrame { border: none; background-color: gray; }")
        settings_layout.addRow("", separator)

        self.external_data_label = QLabel(tr_ui('外部データ'))
        self.external_data_button = QPushButton(tr_ui('CSV・JSONから取り込む…'))
        self.external_data_button.clicked.connect(self.edit_external_data)
        settings_layout.addRow(self.external_data_label, self.external_data_button)
        settings_layout.setRowVisible(self.external_data_button, False)
        
        # TypeA用のウィジェット
        self.type_a_widgets = {}
        self.input_source_button = QPushButton(tr_ui('入力元：直接入力…'))
        self.input_source_button.clicked.connect(self.edit_input_source)
        self.type_a_widgets['input_source_button'] = self.input_source_button
        self.input_source_caption = QLabel(tr_ui('評価値の入力元'))
        settings_layout.addRow(self.input_source_caption,self.input_source_button)
        self.input_source_label = QLabel('')
        self.input_source_label.setWordWrap(True)
        self.input_source_label.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
        self.type_a_widgets['input_source_label'] = self.input_source_label
        settings_layout.addRow('',self.input_source_label)
        self.type_a_evaluation_button = QPushButton(tr_ui('評価方法：')+tr_ui('観測列から評価')+'…')
        self.type_a_evaluation_button.clicked.connect(self.edit_type_a_evaluation)
        self.type_a_widgets['evaluation_button'] = self.type_a_evaluation_button
        self.type_a_caption = QLabel(tr_ui('Type A評価'))
        settings_layout.addRow(self.type_a_caption, self.type_a_evaluation_button)

        self.type_a_measurements_container = QWidget()
        type_a_measurements_container_layout = QVBoxLayout(self.type_a_measurements_container)
        type_a_measurements_container_layout.setContentsMargins(0, 0, 0, 0)
        type_a_measurements_container_layout.setSpacing(6)

        type_a_measurement_mode_layout = QHBoxLayout()
        self.type_a_measurement_mode_label = QLabel(self.tr(TYPE_A_INPUT_MODE) + ":")
        self.type_a_measurement_mode_combo = QComboBox()
        self.type_a_measurement_mode_combo.addItem(self.tr(TYPE_A_INPUT_MODE_CSV), "csv")
        self.type_a_measurement_mode_combo.addItem(self.tr(TYPE_A_INPUT_MODE_TABLE), "table")
        self.type_a_measurement_mode_combo.currentIndexChanged.connect(self.on_type_a_measurement_mode_changed)
        self.type_a_add_measurement_row_button = QPushButton("+")
        self.type_a_add_measurement_row_button.setToolTip(self.tr(TYPE_A_ADD_MEASUREMENT))
        self.type_a_add_measurement_row_button.clicked.connect(self.on_type_a_add_measurement_row)
        self.type_a_add_measurement_row_button.setVisible(False)
        self.type_a_remove_measurement_row_button = QPushButton("-")
        self.type_a_remove_measurement_row_button.setToolTip(self.tr(TYPE_A_REMOVE_MEASUREMENT))
        self.type_a_remove_measurement_row_button.clicked.connect(self.on_type_a_remove_measurement_row)
        self.type_a_remove_measurement_row_button.setVisible(False)
        type_a_measurement_mode_layout.addWidget(self.type_a_measurement_mode_label)
        type_a_measurement_mode_layout.addWidget(self.type_a_measurement_mode_combo)
        type_a_measurement_mode_layout.addWidget(self.type_a_add_measurement_row_button)
        type_a_measurement_mode_layout.addWidget(self.type_a_remove_measurement_row_button)
        type_a_measurement_mode_layout.addStretch()
        type_a_measurements_container_layout.addLayout(type_a_measurement_mode_layout)

        self.type_a_widgets['measurements'] = QLineEdit()
        self.type_a_widgets['measurements'].setPlaceholderText(self.tr(MEASUREMENT_VALUES_PLACEHOLDER))
        self.type_a_widgets['measurements'].focusOutEvent = lambda e: self.handlers.on_measurements_focus_lost(e)
        self.type_a_widgets['measurements'].textChanged.connect(self.on_type_a_measurements_text_changed)
        type_a_measurements_container_layout.addWidget(self.type_a_widgets['measurements'])

        self.type_a_measurements_table = QTableWidget()
        self.type_a_measurements_table.setColumnCount(1)
        self.type_a_measurements_table.setHorizontalHeaderLabels([self.tr(MEASUREMENT_VALUES)])
        self.type_a_measurements_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.type_a_measurements_table.verticalHeader().setVisible(False)
        self.type_a_measurements_table.setVisible(False)
        self.type_a_measurements_table.itemChanged.connect(self.on_type_a_measurements_table_changed)
        type_a_measurements_container_layout.addWidget(self.type_a_measurements_table)

        self.type_a_widgets['measurements_container'] = self.type_a_measurements_container
        self.type_a_widgets['measurement_mode_label'] = self.type_a_measurement_mode_label
        self.type_a_widgets['measurement_mode'] = self.type_a_measurement_mode_combo
        self.type_a_widgets['measurements_table'] = self.type_a_measurements_table
        self.type_a_widgets['measurement_add'] = self.type_a_add_measurement_row_button
        self.type_a_widgets['measurement_remove'] = self.type_a_remove_measurement_row_button
        self.measurement_values_label = QLabel(self.tr(MEASUREMENT_VALUES) + ":")
        settings_layout.addRow(self.measurement_values_label, self.type_a_measurements_container)
        
        self.type_a_widgets['degrees_of_freedom'] = QLineEdit()
        self.type_a_widgets['degrees_of_freedom'].setReadOnly(True)
        self.type_a_widgets['degrees_of_freedom'].textChanged.connect(self.handlers.on_type_a_degrees_of_freedom_changed)
        self.degrees_of_freedom_label_a = QLabel(self.tr(DEGREES_OF_FREEDOM) + ":")
        settings_layout.addRow(self.degrees_of_freedom_label_a, self.type_a_widgets['degrees_of_freedom'])
        
        self.type_a_widgets['central_value'] = QLineEdit()
        self.type_a_widgets['central_value'].setReadOnly(True)
        self.type_a_widgets['central_value'].textChanged.connect(self.handlers.on_type_a_central_value_changed)
        self.central_value_label_a = QLabel(self.tr(CENTRAL_VALUE) + ":")
        settings_layout.addRow(self.central_value_label_a, self.type_a_widgets['central_value'])
        
        self.type_a_widgets['standard_uncertainty'] = QLineEdit()
        self.type_a_widgets['standard_uncertainty'].setReadOnly(True)
        self.type_a_widgets['standard_uncertainty'].textChanged.connect(self.handlers.on_type_a_standard_uncertainty_changed)
        self.standard_uncertainty_label_a = QLabel(self.tr(STANDARD_UNCERTAINTY) + ":")
        settings_layout.addRow(self.standard_uncertainty_label_a, self.type_a_widgets['standard_uncertainty'])
        
        # 詳細説明フィールドを追加
        self.type_a_widgets['description'] = ImageDescriptionEdit(self.parent)
        self.type_a_widgets['description'].setAcceptRichText(False)
        self.type_a_widgets['description'].setMaximumHeight(100)
        self.type_a_widgets['description'].textChanged.connect(self.handlers.on_type_a_description_changed)
        self.detail_description_label_a = QLabel(self.tr(DETAIL_DESCRIPTION) + ":")
        settings_layout.addRow(self.detail_description_label_a, self.type_a_widgets['description'])

        # TypeB用のウィジェット
        self.type_b_widgets = {}
        
        self.type_b_widgets['distribution'] = QComboBox()
        for code, label in self.get_distribution_options():
            self.type_b_widgets['distribution'].addItem(label, code)
        self.type_b_widgets['distribution'].currentIndexChanged.connect(self.handlers.on_distribution_changed)
        self.distribution_label = QLabel(self.tr(DISTRIBUTION) + ":")
        settings_layout.addRow(self.distribution_label, self.type_b_widgets['distribution'])
        
        self.type_b_widgets['divisor'] = QLineEdit()
        self.type_b_widgets['divisor'].textChanged.connect(self.handlers.on_divisor_changed)
        self.divisor_label = QLabel(self.tr(DIVISOR) + ":")
        settings_layout.addRow(self.divisor_label, self.type_b_widgets['divisor'])
        
        self.type_b_widgets['degrees_of_freedom'] = QLineEdit()
        self.type_b_widgets['degrees_of_freedom'].textChanged.connect(self.handlers.on_type_b_degrees_of_freedom_changed)
        self.degrees_of_freedom_label_b = QLabel(self.tr(DEGREES_OF_FREEDOM) + ":")
        settings_layout.addRow(self.degrees_of_freedom_label_b, self.type_b_widgets['degrees_of_freedom'])
        
        self.type_b_widgets['central_value'] = QLineEdit()
        self.type_b_widgets['central_value'].textChanged.connect(self.handlers.on_type_b_central_value_changed)
        self.central_value_label_b = QLabel(self.tr(CENTRAL_VALUE) + ":")
        settings_layout.addRow(self.central_value_label_b, self.type_b_widgets['central_value'])
        
        # 半値幅の入力欄とその他のウィジェットを含むレイアウト
        half_width_layout = QHBoxLayout()
        self.type_b_widgets['half_width'] = QLineEdit()
        self.type_b_widgets['half_width'].focusOutEvent = lambda e: self.handlers.on_half_width_focus_lost(e)
        self.type_b_widgets['half_width'].textChanged.connect(self.handlers.on_type_b_half_width_changed)
        half_width_layout.addWidget(self.type_b_widgets['half_width'])
        
        self.type_b_widgets['reference_button'] = QPushButton(tr_ui('参照式を設定'))
        self.type_b_widgets['reference_button'].clicked.connect(
            lambda: self.parent.open_value_references(self.handlers.current_variable))
        half_width_layout.addWidget(self.type_b_widgets['reference_button'])
        half_width_layout.addStretch()
        self.half_width_label = QLabel(self.tr(HALF_WIDTH) + ":")
        settings_layout.addRow(self.half_width_label, half_width_layout)
        
        self.type_b_widgets['standard_uncertainty'] = QLineEdit()
        self.type_b_widgets['standard_uncertainty'].setReadOnly(True)
        self.type_b_widgets['standard_uncertainty'].textChanged.connect(self.handlers.on_type_b_standard_uncertainty_changed)
        self.standard_uncertainty_label_b = QLabel(self.tr(STANDARD_UNCERTAINTY) + ":")
        settings_layout.addRow(self.standard_uncertainty_label_b, self.type_b_widgets['standard_uncertainty'])
        
        # 詳細説明フィールドを追加
        self.type_b_widgets['description'] = ImageDescriptionEdit(self.parent)
        self.type_b_widgets['description'].setAcceptRichText(False)
        self.type_b_widgets['description'].setMaximumHeight(100)
        self.type_b_widgets['description'].textChanged.connect(self.handlers.on_type_b_description_changed)
        self.detail_description_label_b = QLabel(self.tr(DETAIL_DESCRIPTION) + ":")
        settings_layout.addRow(self.detail_description_label_b, self.type_b_widgets['description'])
        
        # 固定値用のウィジェット
        self.fixed_value_widgets = {}
        
        self.fixed_value_widgets['central_value'] = QLineEdit()
        self.fixed_value_widgets['central_value'].textChanged.connect(self.handlers.on_fixed_value_central_value_changed)
        self.central_value_label_fixed = QLabel(self.tr(CENTRAL_VALUE) + ":")
        settings_layout.addRow(self.central_value_label_fixed, self.fixed_value_widgets['central_value'])
        
        # 詳細説明フィールドを追加
        self.fixed_value_widgets['description'] = ImageDescriptionEdit(self.parent)
        self.fixed_value_widgets['description'].setAcceptRichText(False)
        self.fixed_value_widgets['description'].setMaximumHeight(100)
        self.fixed_value_widgets['description'].textChanged.connect(self.handlers.on_fixed_value_description_changed)
        self.detail_description_label_fixed = QLabel(self.tr(DETAIL_DESCRIPTION) + ":")
        settings_layout.addRow(self.detail_description_label_fixed, self.fixed_value_widgets['description'])
        
        self.settings_group.setLayout(settings_layout)
        self.settings_group.setEnabled(False)
        right_layout.addWidget(self.settings_group)
        
        # 右側のレイアウトを上詰めにする
        right_layout.addStretch()
        
        # メインレイアウトに左右のレイアウトを追加
        main_layout.addLayout(left_layout, 1)  # 左側のレイアウト（幅の比率1）
        main_layout.addLayout(right_layout, 3)  # 右側のレイアウト（幅の比率3）
        
        self.setLayout(main_layout)
        
        # 初期状態ではTypeAを選択し、ウィジェットの表示/非表示を設定
        self.type_a_radio.setChecked(True)
        # 初期状態のウィジェット表示/非表示を設定（クリア処理なし）
        is_result = False  # 初期状態では入力量として扱う
        editable = True
        for widget in self.type_a_widgets.values():
            widget.setVisible(True)
            widget.setEnabled(editable)
        for widget in self.type_b_widgets.values():
            widget.setVisible(False)
            widget.setEnabled(False)
        for widget in self.fixed_value_widgets.values():
            widget.setVisible(False)
            widget.setEnabled(False)
        self.apply_type_a_measurement_mode_visibility()
        self._sync_type_a_measurements_table_from_text(self.type_a_widgets['measurements'].text())

    def on_type_a_measurement_mode_changed(self, *_args):
        self.apply_type_a_measurement_mode_visibility()

    def apply_type_a_measurement_mode_visibility(self):
        mode = self.type_a_measurement_mode_combo.currentData()
        show_table = mode == "table"
        self.type_a_widgets['measurements'].setVisible(not show_table)
        self.type_a_measurements_table.setVisible(show_table)
        self.type_a_add_measurement_row_button.setVisible(show_table)
        self.type_a_remove_measurement_row_button.setVisible(show_table)

    def _sync_type_a_measurements_table_from_text(self, measurements_text):
        measurements = []
        if measurements_text:
            measurements = [value.strip() for value in str(measurements_text).split(",") if value.strip()]

        self.type_a_measurements_table.blockSignals(True)
        try:
            self.type_a_measurements_table.setRowCount(len(measurements))
            for row, value in enumerate(measurements):
                self.type_a_measurements_table.setItem(row, 0, QTableWidgetItem(value))
        finally:
            self.type_a_measurements_table.blockSignals(False)

    def _update_type_a_measurements_text_from_table(self, trigger_calculation=False):
        values = []
        for row in range(self.type_a_measurements_table.rowCount()):
            item = self.type_a_measurements_table.item(row, 0)
            text = item.text().strip() if item else ""
            if text:
                values.append(text)

        measurements_text = ",".join(values)
        self._syncing_measurements = True
        try:
            self.type_a_widgets['measurements'].setText(measurements_text)
        finally:
            self._syncing_measurements = False

        if trigger_calculation and measurements_text:
            self.handlers.on_measurements_focus_lost(None)

    def on_type_a_measurements_text_changed(self):
        self.handlers.on_measurements_changed()
        if self._syncing_measurements:
            return
        self._sync_type_a_measurements_table_from_text(self.type_a_widgets['measurements'].text())

    def on_type_a_measurements_table_changed(self, _item):
        self._update_type_a_measurements_text_from_table(trigger_calculation=True)

    def on_type_a_add_measurement_row(self):
        next_row = self.type_a_measurements_table.rowCount()
        self.type_a_measurements_table.insertRow(next_row)
        self.type_a_measurements_table.setCurrentCell(next_row, 0)

    def on_type_a_remove_measurement_row(self):
        row = self.type_a_measurements_table.currentRow()
        if row >= 0:
            self.type_a_measurements_table.removeRow(row)
        elif self.type_a_measurements_table.rowCount() > 0:
            self.type_a_measurements_table.removeRow(self.type_a_measurements_table.rowCount() - 1)
        self._update_type_a_measurements_text_from_table(trigger_calculation=True)
        
    def update_variable_list(self, variables, result_variables):
        """変数リストを更新"""
        try:
            current_variable = self.handlers.last_selected_variable
            if not current_variable:
                current_item = self.variable_list.currentItem()
                if current_item:
                    current_variable = current_item.data(Qt.UserRole)

            self.variable_list.blockSignals(True)
            self.variable_list.clear()
            
            # 量を計算結果量と入力量に分類
            input_vars = [var for var in variables if var not in result_variables]
            result_vars = [var for var in variables if var in result_variables]
            
            # 計算結果量を先に、入力量を後に表示
            for var in result_vars:
                item = QListWidgetItem(f"{var} ["+tr_ui('計算結果')+']')
                item.setData(Qt.UserRole, var)
                self.variable_list.addItem(item)
            
            for var in input_vars:
                item = QListWidgetItem(f"{var} ["+tr_ui('入力')+']')
                item.setData(Qt.UserRole, var)
                self.variable_list.addItem(item)
            self.handlers.last_selected_variable = current_variable
            selected = find_variable_item(self.variable_list, current_variable)
            if selected:
                self.variable_list.setCurrentItem(selected)

            self.variable_list.blockSignals(False)
            
        except Exception as e:
            self.variable_list.blockSignals(False)
            log_error(f"変数リスト更新エラー: {str(e)}", details=traceback.format_exc())
            QMessageBox.warning(self, "エラー", "変数リストの更新に失敗しました。")
            
    def display_common_settings(self):
        """共通の設定（単位、不確かさ種類、分布、除数）を表示"""
        try:
            if not self.handlers.current_variable:
                return

            var_info = self.parent.variable_values[self.handlers.current_variable]
            
            # 単位の設定
            unit = var_info.get('unit', '')
            self.unit_input.setText(unit)
            
            # 定義の設定
            definition = var_info.get('definition', '')
            self.definition_input.setText(definition)

            # 不確かさ種類の設定
            is_result = getattr(self.handlers, 'current_variable_is_result', False)
            uncertainty_type = var_info.get('type', 'A')
            if is_result:
                # 計算結果変数は常にresultとして扱い、誤ってA/B/fixedへ上書きしない
                uncertainty_type = 'result'
                var_info['type'] = 'result'
            elif uncertainty_type not in ('A', 'B', 'fixed'):
                uncertainty_type = 'A'
                var_info['type'] = 'A'

            # 画面復元中に on_type_changed を発火させない
            self._set_signals_blocked([self.type_a_radio, self.type_b_radio, self.type_fixed_radio], True)
            try:
                if uncertainty_type == 'A':
                    self.type_a_radio.setChecked(True)
                elif uncertainty_type == 'B':
                    self.type_b_radio.setChecked(True)
                elif uncertainty_type == 'fixed':
                    self.type_fixed_radio.setChecked(True)
            finally:
                self._set_signals_blocked([self.type_a_radio, self.type_b_radio, self.type_fixed_radio], False)

            # TypeBの場合、分布と除数の設定
            if uncertainty_type == 'B':
                distribution = get_distribution_translation_key(
                    var_info.get('distribution', NORMAL_DISTRIBUTION)
                ) or NORMAL_DISTRIBUTION
                var_info['distribution'] = distribution
                self.type_b_widgets['distribution'].blockSignals(True)
                index = self.type_b_widgets['distribution'].findData(distribution)
                if index >= 0:
                    self.type_b_widgets['distribution'].setCurrentIndex(index)
                else:
                    self.type_b_widgets['distribution'].setCurrentIndex(0)
                self.type_b_widgets['distribution'].blockSignals(False)

                # 分布に応じた除数を設定（正規分布は保存済みの値を優先）
                values = var_info.get('values', []) if isinstance(var_info.get('values', []), list) else []
                value_index = self.value_combo.currentIndex()
                divisor = ''
                if 0 <= value_index < len(values):
                    divisor = values[value_index].get('divisor', '')
                if distribution != NORMAL_DISTRIBUTION and not divisor:
                    divisor = var_info.get('divisor', '')
                if distribution != NORMAL_DISTRIBUTION and not divisor:
                    divisor = get_distribution_divisor(distribution)

                self._set_signals_blocked([self.type_b_widgets['divisor']], True)
                try:
                    self.type_b_widgets['divisor'].setText(format_divisor_display(divisor, distribution))
                finally:
                    self._set_signals_blocked([self.type_b_widgets['divisor']], False)
                self.type_b_widgets['divisor'].setReadOnly(distribution != NORMAL_DISTRIBUTION)


            # 不確かさ種類に応じたウィジェットの表示を更新
            self.handlers.update_widget_visibility(uncertainty_type)
                
        except Exception as e:
            log_error(f"共通設定表示エラー: {str(e)}", details=traceback.format_exc())

    def display_current_value(self):
        """現在選択されている値の情報を表示"""
        if not hasattr(self, 'value_combo') or not hasattr(self, 'handlers') or not self.handlers.current_variable:
            return
            
        try:
            current_var = self.handlers.current_variable
            log_debug(f"[DEBUG] display_current_value: 開始 - 変数={current_var}")
            
            # 変数の辞書が存在することを確認
            if current_var not in self.parent.variable_values:
                log_debug(f"[DEBUG] display_current_value: 変数の辞書が存在しないため作成 - {current_var}")
                # 完全に新しい辞書を作成（前の変数の値の影響を受けないように）
                is_result = getattr(self.handlers, 'current_variable_is_result', False)
                self.parent.variable_values[current_var] = {
                    'values': [create_empty_value_dict()],
                    'unit': '',
                    'type': 'result' if is_result else 'A',
                    'definition': ''
                }
                
            var_info = self.parent.variable_values[current_var]
            
            # valuesが存在しない、またはリストでない場合は初期化
            if 'values' not in var_info or not isinstance(var_info['values'], list):
                log_debug("[DEBUG] display_current_value: valuesリストが不正なため初期化")
                var_info['values'] = []
                
            values = var_info['values']

            # 値のリストが空の場合はデフォルト値を追加
            if not values:
                log_debug("[DEBUG] display_current_value: 値のリストが空のため初期化")
                values.append(create_empty_value_dict())

            # 校正点の数に合わせて値のリストを拡張
            required_values = self.value_combo.count()
            if len(values) < required_values:
                log_debug(
                    f"[DEBUG] display_current_value: 値リストを校正点数に合わせて拡張 - 現在 {len(values)} -> 必要 {required_values}"
                )
                for _ in range(required_values - len(values)):
                    values.append(create_empty_value_dict())

            # 現在のインデックスを取得（範囲外の場合は0にリセット）
            index = self.value_combo.currentIndex()
            if index < 0 or index >= len(values):
                log_debug(
                    f"[DEBUG] display_current_value: インデックスが範囲外のため0にリセット - index={index}, length={len(values)}"
                )
                index = 0
                if self.value_combo.count() > 0:
                    self.value_combo.setCurrentIndex(0)
            
            # 現在の値を取得
            value_info = values[index]
            self.update_type_a_input_source_label(value_info)
            self.input_source_label.clear()
            if value_info.get('input_source'):
                from ..utils.value_handler import ValueHandler
                from ..utils.input_sources import source_packet
                try:
                    ValueHandler(self.parent,index).get_central_value(current_var)
                    packet=source_packet(self.parent,current_var,index)
                    self.input_source_label.setText(packet['label']+'\n'+packet['note'])
                except Exception as error:
                    value_info.update(central_value='',standard_uncertainty='',degrees_of_freedom='')
                    self.input_source_label.setText(tr_ui('入力元を確認してください：')+str(error))
            log_debug(f"[DEBUG] display_current_value: 辞書から取得した値={value_info}")
            log_debug(f"[DEBUG] display_current_value: 使用する値のインデックス={index}, 値の総数={len(values)}")
            
            # 計算結果変数は値入力をスキップし、単位などの共通設定のみ扱う
            if getattr(self.handlers, 'current_variable_is_result', False):
                self.handlers.update_widget_visibility('result')
                return

            # 不確かさ種類を取得（デフォルトはA）
            uncertainty_type = var_info.get('type', 'A')
            
            # 不確かさ種類に応じてウィジェットの表示を更新
            self.handlers.update_widget_visibility(uncertainty_type)
            linked=bool(value_info.get('input_source'))
            self.input_source_label.setVisible(uncertainty_type=='A' and linked)
            if linked:
                self.type_a_evaluation_button.hide()
                self.type_a_measurements_container.hide()
                for widget in (self.type_a_radio,self.type_b_radio,self.type_fixed_radio):widget.setEnabled(False)
            
            log_debug(
                f"[DEBUG] display_current_value: 復元開始 - 変数={current_var}, type={uncertainty_type}, value_index={index}"
            )
            
            # 値をセット（ウィジェットの表示/非表示は既に設定済み）
            if uncertainty_type == 'A':
                # 辞書から値を取得（読み取り専用）
                measurements = value_info.get('measurements', '')
                degrees_of_freedom = value_info.get('degrees_of_freedom', 0)
                if degrees_of_freedom == '':
                    degrees_of_freedom = 0
                from ..utils.variable_utils import TYPE_A_MODES
                mode = value_info.get('evaluation_mode', 'sample')
                self.type_a_evaluation_button.setText(tr_ui('評価方法：') + tr_ui(TYPE_A_MODES.get(mode, mode)) + '…')
                self.type_a_widgets['measurements'].setReadOnly(mode == 'summary')
                self.type_a_measurements_container.setEnabled(mode != 'summary')
                central_value = value_info.get('central_value', '')
                standard_uncertainty = value_info.get('standard_uncertainty', '')
                description = value_info.get('description', '')
                
                # ウィジェットに値を設定
                self.type_a_widgets['measurements'].setText(str(measurements))
                self.type_a_widgets['degrees_of_freedom'].setText(str(degrees_of_freedom))
                
                # 数値の表示精度を統一
                central_value = self._format_value_for_input(central_value)
                self.type_a_widgets['central_value'].setText(central_value)

                standard_uncertainty = self._format_value_for_input(standard_uncertainty)
                self.type_a_widgets['standard_uncertainty'].setText(standard_uncertainty)
                
                self.type_a_widgets['description'].setText(str(description))
                
                log_debug(
                    f"[DEBUG] TypeA復元: measurements='{measurements}', degrees_of_freedom='{degrees_of_freedom}', central_value='{central_value}', description='{description}'"
                )
                
            elif uncertainty_type == 'B':
                # 辞書から値を取得（読み取り専用）
                central_value = value_info.get('central_value', '')
                half_width = value_info.get('half_width', '')
                standard_uncertainty = value_info.get('standard_uncertainty', '')
                degrees_of_freedom = value_info.get('degrees_of_freedom', 0)
                description = value_info.get('description', '')
                distribution = get_distribution_translation_key(
                    var_info.get('distribution', NORMAL_DISTRIBUTION)
                ) or NORMAL_DISTRIBUTION
                var_info['distribution'] = distribution

                divisor = value_info.get('divisor', '')
                if distribution != NORMAL_DISTRIBUTION and not divisor:
                    divisor = var_info.get('divisor', '')
                if distribution != NORMAL_DISTRIBUTION and not divisor:
                    divisor = get_distribution_divisor(distribution)
                if degrees_of_freedom in ('', None, 0, '0', '0.0'):
                    degrees_of_freedom = 'inf'
                    value_info['degrees_of_freedom'] = degrees_of_freedom

                self.type_b_widgets['distribution'].blockSignals(True)
                distribution_index = self.type_b_widgets['distribution'].findData(distribution)
                if distribution_index >= 0:
                    self.type_b_widgets['distribution'].setCurrentIndex(distribution_index)
                self.type_b_widgets['distribution'].blockSignals(False)

                # 画面復元時の textChanged 副作用で値が上書きされないように抑止
                type_b_signal_widgets = [
                    self.type_b_widgets['central_value'],
                    self.type_b_widgets['half_width'],
                    self.type_b_widgets['standard_uncertainty'],
                    self.type_b_widgets['degrees_of_freedom'],
                    self.type_b_widgets['description'],
                    self.type_b_widgets['divisor'],
                ]
                self._set_signals_blocked(type_b_signal_widgets, True)
                try:
                    # ウィジェットに値を設定
                    central_value = self._format_value_for_input(central_value)
                    self.type_b_widgets['central_value'].setText(central_value)

                    half_width = self._format_value_for_input(half_width)
                    self.type_b_widgets['half_width'].setText(half_width)

                    standard_uncertainty = self._format_value_for_input(standard_uncertainty)
                    self.type_b_widgets['standard_uncertainty'].setText(standard_uncertainty)

                    self.type_b_widgets['degrees_of_freedom'].setText(str(degrees_of_freedom))
                    self.type_b_widgets['description'].setText(str(description))
                    self.type_b_widgets['divisor'].setText(format_divisor_display(divisor, distribution))
                finally:
                    self._set_signals_blocked(type_b_signal_widgets, False)

                self.type_b_widgets['divisor'].setReadOnly(distribution != NORMAL_DISTRIBUTION)
                
                log_debug(
                    f"[DEBUG] TypeB復元: central_value='{central_value}', half_width='{half_width}', degrees_of_freedom='{degrees_of_freedom}', description='{description}', divisor='{divisor}'"
                )

            elif uncertainty_type == 'fixed':  # fixed
                # 辞書から値を取得（読み取り専用）
                fixed_value = value_info.get('central_value', '')
                description = value_info.get('description', '')
                
                # ウィジェットに値を設定
                fixed_value = self._format_value_for_input(fixed_value)
                self.fixed_value_widgets['central_value'].setText(fixed_value)
                self.fixed_value_widgets['description'].setText(str(description))
                
                log_debug(f"[DEBUG] Fixed復元: fixed_value='{fixed_value}', description='{description}'")
                    
            # フォームレイアウトの更新
            self.update_form_layout()
            log_debug("[DEBUG] display_current_value: 復元完了")

        except Exception as e:
            log_error(f"現在値の表示エラー: {str(e)}", details=traceback.format_exc())

    def edit_type_a_evaluation(self):
        from ..dialogs.type_a_evaluation_dialog import TypeAEvaluationDialog
        name = self.handlers.current_variable
        index = self.value_combo.currentIndex()
        if not name or index < 0:
            return
        info = self.parent.variable_values.get(name, {})
        if info.get('type') != 'A':
            return
        value = info['values'][index]
        dialog = TypeAEvaluationDialog(value, self)
        if dialog.exec():
            value.update(dialog.result_value)
            self.display_current_value()

    def edit_input_source(self):
        from ..dialogs.input_source_dialog import InputSourceDialog
        name=self.handlers.current_variable;index=self.value_combo.currentIndex()
        if not name or index<0 or self.parent.variable_values[name].get('type')!='A':return
        dialog=InputSourceDialog(self.parent,name,index,self)
        draft=getattr(self,'_source_dialog_draft',None)
        if draft and draft['name']==name and draft['point']==self.parent.value_names[index]:
            dialog.kind.setCurrentIndex(dialog.kind.findData(draft['kind']))
            dialog.regression.setCurrentIndex(dialog.regression.findData(draft['model_id']))
            dialog.x_expression.setText(draft['x_expression'])
            dialog.x_mode.setCurrentIndex(draft['x_mode'])
            dialog.x_variable.setCurrentIndex(dialog.x_variable.findData(draft['x_variable']))
            dialog.proxy.measurement_tables=draft['tables']
            dialog.proxy.value_references=draft['refs']
            dialog.reload_tables(draft['table'])
            dialog.column.setCurrentIndex(dialog.column.findData(draft['column']))
            self._source_dialog_draft=None
        if dialog.exec():
            self.parent.variable_values[name]['values'][index]=dialog.result_value
            if dialog.result_value.get('input_source') and not self.parent.variable_values[name].get('unit','').strip():
                from ..utils.input_sources import source_packet
                self.parent.variable_values[name]['unit']=source_packet(dialog.proxy,name,index)['unit']
            self.parent.regressions=dialog.proxy.regressions
            self.parent.measurement_tables=dialog.proxy.measurement_tables
            self.parent.value_references=dialog.proxy.value_references
            self.parent._reference_signature=None
            self.display_current_value()
        elif dialog.navigate_model_id:
            self.parent.regressions=dialog.proxy.regressions
            point_name=self.parent.value_names[index]
            self._source_dialog_draft=dict(name=name,point=point_name,kind=dialog.kind.currentData(),
                model_id=dialog.regression.currentData(),x_expression=dialog.x_expression.text(),
                x_mode=dialog.x_mode.currentIndex(),x_variable=dialog.x_variable.currentData(),
                tables=dialog.proxy.measurement_tables,refs=dialog.proxy.value_references,
                table=dialog.table.currentData(),column=dialog.column.currentData())
            regression_tab=self.parent.regression_tab
            if not hasattr(regression_tab,'return_to_input_button'):
                regression_tab.return_to_input_button=QPushButton()
                regression_tab.details_group.layout().insertWidget(0,regression_tab.return_to_input_button)
            button=regression_tab.return_to_input_button
            button.setText(f'変数管理：{name} / {point_name}へ戻る')
            if getattr(button,'_return_slot',None):button.clicked.disconnect(button._return_slot)
            def return_to_input():
                button.hide()
                if name not in self.parent.variable_values or point_name not in self.parent.value_names:
                    self.parent.statusBar().showMessage('元の量または校正点が削除されたため戻れません',10000)
                    return
                self.parent.tab_widget.setCurrentWidget(self)
                self.value_combo.setCurrentIndex(self.parent.value_names.index(point_name))
                for i in range(self.variable_list.count()):
                    item=self.variable_list.item(i)
                    if item.data(Qt.UserRole)==name:self.variable_list.setCurrentItem(item);break
                self.edit_input_source()
            button._return_slot=return_to_input
            button.clicked.connect(return_to_input);button.show()
            regression_tab.refresh_model_list()
            for i in range(regression_tab.model_list.count()):
                item=regression_tab.model_list.item(i)
                if self.parent.regressions[item.text()].get('id')==dialog.navigate_model_id:
                    regression_tab.model_list.setCurrentItem(item);break
            self.parent.tab_widget.setCurrentWidget(regression_tab)

    def update_value_combo(self):
        """値の選択コンボボックスを更新（校正点設定タブの情報を参照）"""
        try:
            self.value_combo.blockSignals(True)
            self.value_combo.clear()
            
            # 校正点設定タブで管理された校正点リストを取得
            value_names = getattr(self.parent, 'value_names', [])
            
            # 校正点リストから項目を追加
            for name in value_names:
                self.value_combo.addItem(name)
            
            # 現在のインデックスを設定（範囲内の場合のみ）
            if 0 <= self.parent.current_value_index < len(value_names):
                self.value_combo.setCurrentIndex(self.parent.current_value_index)
            
            self.value_combo.blockSignals(False)
            
        except Exception as e:
            log_error(f"値の選択コンボボックス更新エラー: {str(e)}", details=traceback.format_exc())

    def update_form_layout(self):
        """フォームレイアウトを更新して、非表示のウィジェットを詰める"""
        try:
            # 単位と定義のフィールドは常に表示
            self.unit_input.setVisible(True)
            self.definition_input.setVisible(True)
            
            # 現在の不確かさ種類を取得
            uncertainty_type = 'A'
            if self.type_b_radio.isChecked():
                uncertainty_type = 'B'
            elif self.type_fixed_radio.isChecked():
                uncertainty_type = 'fixed'
                
            # フォームレイアウトを取得
            form_layout = self.settings_group.layout()
            if not isinstance(form_layout, QFormLayout):
                return
                
            # 各ウィジェットの表示状態を確認し、非表示の場合は行全体を非表示にする
            for i in range(form_layout.rowCount()):
                label_item = form_layout.itemAt(i, QFormLayout.LabelRole)
                field_item = form_layout.itemAt(i, QFormLayout.FieldRole)
                
                if label_item and field_item:
                    label_widget = label_item.widget()
                    field_widget = field_item.widget()
                    
                    # ラベルとフィールドの両方が存在する場合
                    if label_widget and field_widget and field_widget is not self.external_data_button:
                        # 単位と定義のフィールドは常に表示
                        if field_widget in [self.unit_input, self.definition_input]:
                            label_widget.setVisible(True)
                            field_widget.setVisible(True)
                        # その他のフィールドは不確かさ種類に応じて表示/非表示
                        else:
                            if not field_widget.isVisible():
                                label_widget.setVisible(False)
                                field_widget.setVisible(False)
                            else:
                                label_widget.setVisible(True)
                                field_widget.setVisible(True)

                            if label_widget and field_item:
                                field_layout = field_item.layout()
                                if field_layout:
                                    any_visible = False
                                    for j in range(field_layout.count()):
                                        sub_item = field_layout.itemAt(j)
                                        sub_widget = sub_item.widget() if sub_item else None
                                        if sub_widget and sub_widget.isVisible():
                                            any_visible = True
                                            break
                                    label_widget.setVisible(any_visible)
        
        except Exception as e:
            log_error(f"フォームレイアウト更新エラー: {str(e)}", details=traceback.format_exc())

    def get_distribution_options(self):
        """分布コンボボックスの選択肢を取得"""
        return [
            (NORMAL_DISTRIBUTION, self.tr(NORMAL_DISTRIBUTION)),
            (RECTANGULAR_DISTRIBUTION, self.tr(RECTANGULAR_DISTRIBUTION)),
            (TRIANGULAR_DISTRIBUTION, self.tr(TRIANGULAR_DISTRIBUTION)),
            (U_DISTRIBUTION, self.tr(U_DISTRIBUTION)),
        ]

    def showEvent(self, event):
        """タブが表示されたときのイベントハンドラ"""
        super().showEvent(event)
        self.restore_selection_state()
        
    def restore_selection_state(self):
        """選択状態を復元する"""
        try:
            # 量リストを更新
            self.update_variable_list(self.parent.variables, self.parent.result_variables)
            
            # 選択状態がNoneや不正値の場合は最初の変数・値を自動で選択
            if not self.handlers.last_selected_variable and self.variable_list.count() > 0:
                first_item = self.variable_list.item(0)
                if first_item:
                    self.handlers.last_selected_variable = first_item.data(Qt.UserRole)
            item = find_variable_item(self.variable_list, self.handlers.last_selected_variable)
            if item:
                self.variable_list.setCurrentItem(item)

            self.update_value_combo()
            target_index = self.parent.current_value_index
            if (not isinstance(target_index, int) or
                target_index < 0 or
                target_index >= self.value_combo.count()):
                target_index = 0

            if self.value_combo.count() > 0:
                self.value_combo.blockSignals(True)
                self.handlers.last_selected_value_index = target_index
                self.parent.current_value_index = target_index
                self.value_combo.setCurrentIndex(target_index)
                self.value_combo.blockSignals(False)

            self.display_common_settings()
            self.display_current_value()
                
        except Exception as e:
            log_error(f"選択状態の復元エラー: {str(e)}", details=traceback.format_exc())
