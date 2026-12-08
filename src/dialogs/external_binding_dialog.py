"""Edit a variable's external table mapping using its source columns."""
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHeaderView,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPushButton, QTableWidget,
    QVBoxLayout,
)

from src.utils.external_binder import load_external_table
from src.utils.project_io import validate_external_data


def mode_labels(label):
    return {
        'series': label('繰り返し測定値', 'Repeated measurements'),
        'mean': label('平均', 'Mean'),
        'single': label('1件の値', 'Single value'),
        'bound_min': label('指定範囲内の最小値', 'Minimum within bound'),
        'ols_intercept': label('直線回帰の切片', 'Linear fit intercept'),
        'ols_slope': label('直線回帰の傾き', 'Linear fit slope'),
    }


def select_text(combo, choices, value):
    combo.clear()
    combo.addItems(choices)
    combo.setCurrentText(value)


def selected_key(combo):
    index = combo.currentIndex()
    if index >= 0 and combo.currentText() == combo.itemText(index):
        key = combo.itemData(index)
        if key is not None:
            return key
    return combo.currentText()


class ExternalBindingDialog(QDialog):
    def __init__(self, parent, variable, variable_type, sources, attributes, binding):
        super().__init__(parent)
        self.label = label = parent.label
        self.base_dir = parent.base_dir
        self.sources = sources
        self.attributes = attributes
        self.columns = []
        self.variable = variable
        self.original = binding
        self.setWindowTitle(label(f'読み取り設定 — {variable}', f'Reading settings — {variable}'))
        self.resize(780, 615)
        layout = QVBoxLayout(self)
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.source = self.choice(label('データソース', 'Data source'), {
            key: f'{source["name"]} ({key})' for key, source in sources.items()
        }, binding.get('source_id'))
        self.source_status = QLabel()
        self.source_status.setWordWrap(True)
        self.form.addRow('', self.source_status)
        modes = {'A': ('series', 'single', 'bound_min'),
                 'fixed': ('single', 'mean', 'bound_min', 'ols_intercept', 'ols_slope')}
        all_modes = mode_labels(label)
        self.mode = self.choice(label('取り込む内容', 'Read as'), {
            key: all_modes[key] for key in modes.get(variable_type, ('single', 'bound_min'))
        }, binding.get('mode'))

        self.value_column = self.column_field(label('値の列', 'Value column'))
        self.point_id_column = self.column_field(label('校正点IDの列（任意）', 'Calibration point ID column (optional)'))
        self.aliases = QLineEdit()
        self.aliases.setReadOnly(True)
        self.alias_values = list(binding.get('value_columns', []))
        primary_column = binding.get('value_column', '')
        if not primary_column and self.alias_values:
            primary_column = self.alias_values.pop(0)
        self.aliases.setText(', '.join(self.alias_values))
        alias_row = QHBoxLayout()
        alias_row.addWidget(self.aliases, 1)
        alias_button = QPushButton(label('編集…', 'Edit…'))
        alias_button.clicked.connect(self.edit_aliases)
        alias_row.addWidget(alias_button)
        self.form.addRow(label('予備の列名（任意）', 'Fallback column names (optional)'), alias_row)
        self.alias_row = alias_row
        self.x_column = self.column_field(label('回帰の x 列', 'Regression x column'))
        self.y_column = self.column_field(label('回帰の y 列', 'Regression y column'))
        self.compare_column = self.column_field(label('境界を比較する列', 'Bound comparison column'))
        self.point_attr = self.text_choice()
        self.select_attribute(self.point_attr, binding.get('point_attr', ''))
        self.form.addRow(label('境界に使う校正点の属性', 'Point attribute for the bound'), self.point_attr)
        self.direction = self.choice(label('境界の方向', 'Bound direction'), {
            'upper': label('属性値より上', 'Above the attribute value'),
            'lower': label('属性値より下', 'Below the attribute value'),
            'by_sign': label('符号で選ぶ', 'Based on sign'),
        }, binding.get('direction'))
        targets = {'central_value': label('中心値', 'Central value')}
        if variable_type == 'B':
            targets['half_width'] = label('半幅', 'Half-width')
        self.target = self.choice(label('反映先', 'Write to'), targets, binding.get('target_field'))
        self.df_column = self.column_field(label('自由度の列（任意）', 'Degrees of freedom column (optional)'))
        self.missing = self.choice(label('データがない場合', 'If data is missing'), {
            'skip_point': label('校正点をスキップ', 'Skip the point'),
            'clear_value': label('不足している入力値を空欄にする', 'Clear the missing input value'),
            'error': label('取り込みを中止', 'Stop the import'),
        }, binding.get('on_missing'))
        if binding.get('point_match'):
            scope = QLabel(' · '.join(
                f'{parent.attribute_label(key)} = {parent.attribute_value_label(key, value)}'
                for key, value in binding['point_match'].items()))
            scope.setWordWrap(True)
            self.form.addRow(label('対象の校正点', 'Calibration point scope'), scope)

        layout.addWidget(QLabel(label('行の絞り込み（すべての条件に一致）', 'Row filters (match all conditions)')))
        self.filters = QTableWidget(0, 5)
        self.filters.setHorizontalHeaderLabels([label('ファイルの列', 'File column'), label('比較', 'Operator'),
                                                label('比較先の種類', 'Compare with'), label('値または属性名', 'Value or attribute'), ''])
        self.filters.verticalHeader().hide()
        self.filters.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.filters.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.filters.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.filters, 1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        add = QPushButton(label('条件を追加', 'Add filter'))
        actions.addWidget(add)
        actions.addStretch()
        add.clicked.connect(lambda: self.add_filter({}))
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Ok).setText(label('OK', 'OK'))
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText(label('キャンセル', 'Cancel'))
        layout.addWidget(controls)
        controls.accepted.connect(self.accept)
        controls.rejected.connect(self.reject)

        self.column_fields = {'value_column': self.value_column, 'x_column': self.x_column,
                              'y_column': self.y_column, 'compare_column': self.compare_column,
                              'df_column': self.df_column, 'point_id_column': self.point_id_column}
        for key, field in self.column_fields.items():
            field.setCurrentText(binding.get(key, ''))
        self.value_column.setCurrentText(primary_column)
        self.refresh_columns()
        for rule in binding.get('filters', []):
            self.add_filter(rule)
        self.source.currentIndexChanged.connect(self.refresh_columns)
        self.mode.currentIndexChanged.connect(self.update_fields)
        self.update_fields()
        self.initial_configuration = self.configuration()

    def choice(self, title, options, value):
        field = QComboBox()
        for key, name in options.items():
            field.addItem(name, key)
        if value in options:
            field.setCurrentIndex(field.findData(value))
        self.form.addRow(title, field)
        return field

    def text_choice(self):
        field = QComboBox()
        field.setEditable(True)
        field.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        return field

    def select_attribute(self, combo, value):
        combo.clear()
        for key in self.attributes:
            combo.addItem(self.parent().attribute_label(key), key)
        index = combo.findData(value)
        combo.setCurrentIndex(index)
        if index < 0:
            combo.setEditText(value)

    def column_field(self, label):
        field = self.text_choice()
        self.form.addRow(label, field)
        return field

    def edit_aliases(self):
        value, accepted = QInputDialog.getMultiLineText(
            self, self.label('予備の列名', 'Fallback column names'),
            self.label('探す順番に1行ずつ入力', 'Enter one column name per line, in order'),
            '\n'.join(self.alias_values),
        )
        if accepted:
            self.alias_values = [name for name in value.splitlines() if name.strip()]
            self.aliases.setText(', '.join(self.alias_values))

    def refresh_columns(self):
        source = self.sources[self.source.currentData()]
        self.columns = []
        try:
            rows = load_external_table(source, base_dir=self.base_dir)
            self.columns = list(dict.fromkeys(column for row in rows for column in row))
            self.source_status.setText(Path(source['path']).name)
            self.source_status.setToolTip(source['path'])
        except (OSError, ValueError, LookupError) as error:
            self.source_status.setText(self.label('列を読み取れません。列名は直接入力できます。',
                                                  'Could not load columns. You can type column names.'))
            self.source_status.setToolTip(str(error))
        fields = [*self.column_fields.values(),
                  *(self.filters.cellWidget(row, 0) for row in range(self.filters.rowCount()))]
        for field in fields:
            select_text(field, ['', *self.columns], field.currentText())

    def update_fields(self):
        mode = self.mode.currentData()
        regression = mode in ('ols_slope', 'ols_intercept')
        bounded = mode == 'bound_min'
        single_value = mode in ('single', 'bound_min')
        for field, visible in (
            (self.value_column, not regression), (self.alias_row, not regression),
            (self.x_column, regression), (self.y_column, regression),
            (self.compare_column, bounded), (self.point_attr, bounded), (self.direction, bounded),
            (self.df_column, single_value), (self.target, single_value and self.target.count() > 1),
        ):
            self.form.setRowVisible(field, visible)

    def add_filter(self, rule):
        row = self.filters.rowCount()
        self.filters.insertRow(row)
        column = self.text_choice()
        select_text(column, self.columns, rule.get('column', ''))
        operator = QComboBox()
        operator.addItems(['==', '!=', '>', '>=', '<', '<='])
        operator.setCurrentText(rule.get('op', '=='))
        kind = QComboBox()
        kind.addItem(self.label('固定値', 'Literal value'), 'value')
        kind.addItem(self.label('校正点の属性', 'Point attribute'), 'point_attr')
        kind.setCurrentIndex(int('point_attr' in rule))
        operand = self.text_choice()

        def set_operand_choices(value):
            if kind.currentData() == 'point_attr':
                self.select_attribute(operand, value)
            else:
                select_text(operand, [], value)

        set_operand_choices(rule.get(kind.currentData(), ''))
        kind.currentIndexChanged.connect(lambda: set_operand_choices(''))
        remove = QPushButton(self.label('削除', 'Remove'))
        remove.clicked.connect(lambda: self.remove_filter(remove))
        for index, widget in enumerate((column, operator, kind, operand, remove)):
            self.filters.setCellWidget(row, index, widget)

    def remove_filter(self, button):
        for row in range(self.filters.rowCount()):
            if self.filters.cellWidget(row, 4) is button:
                self.filters.removeRow(row)
                break

    def accept(self):
        binding = self.configuration()
        source_id = binding['source_id']
        project = dict(self.parent().draft, external_bindings={self.variable: binding},
                       external_sources={source_id: self.sources[source_id]}, certificate={})
        try:
            validate_external_data(project)
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.result_binding = self.original if self.original and binding == self.initial_configuration else binding
        super().accept()

    def configuration(self):
        mode = self.mode.currentData()
        config = dict(source_id=self.source.currentData(), mode=mode)
        if 'on_missing' in self.original or self.missing.currentData() != 'skip_point':
            config['on_missing'] = self.missing.currentData()
        if 'point_match' in self.original:
            config['point_match'] = self.original['point_match'].copy()
        if self.point_id_column.currentText().strip():
            config['point_id_column'] = self.point_id_column.currentText().strip()
        if mode in ('ols_intercept', 'ols_slope'):
            config.update(x_column=self.x_column.currentText(), y_column=self.y_column.currentText())
        else:
            if self.value_column.currentText():
                config['value_column'] = self.value_column.currentText()
            if self.alias_values:
                config['value_columns'] = self.alias_values
        if mode == 'bound_min':
            config.update(compare_column=self.compare_column.currentText(), point_attr=selected_key(self.point_attr),
                          direction=self.direction.currentData())
        if mode in ('single', 'bound_min'):
            if self.target.currentData() == 'half_width':
                config['target_field'] = 'half_width'
            if self.df_column.currentText():
                config['df_column'] = self.df_column.currentText()
        if self.filters.rowCount():
            config['filters'] = []
            for row in range(self.filters.rowCount()):
                column, operator, kind, operand = [self.filters.cellWidget(row, index) for index in range(4)]
                config['filters'].append({'column': column.currentText(), 'op': operator.currentText(),
                                          kind.currentData(): selected_key(operand)})
        return config
