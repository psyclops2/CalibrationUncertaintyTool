"""Configure and refresh the current project's external data sources."""
import copy
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)

from src.dialogs.external_binding_dialog import ExternalBindingDialog, mode_labels
from src.utils.external_binder import apply_external_bindings, detect_external_format
from src.utils.project_io import validate_project
from src.utils.value_references import new_id


POINT_ATTRIBUTE_LABELS = {
    'DUT Range': ('被校正器レンジ', 'DUT range'),
    'DUT ch': ('被校正器チャンネル', 'DUT channel'),
    'Ref. Range': ('標準器レンジ', 'Reference range'),
    'Ref Range Num': ('標準器レンジ（数値）', 'Reference range (numeric)'),
    'Set Point': ('設定値', 'Set point'),
    'Set Point Unit': ('設定値の単位', 'Set point unit'),
    'Baseline setting': ('基準読みの設定値', 'Baseline setting'),
    'Polarity': ('極性', 'Polarity'),
    'DCV group': ('直流電圧のグループ', 'DCV group'),
    'DCV model': ('直流電圧のモデル', 'DCV model'),
    'nominal': ('公称値', 'Nominal value'),
    'DUT specification': ('被校正器の仕様', 'DUT specification'),
    'Function': ('校正機能', 'Function'),
    'Result quantity': ('出力量', 'Output quantity'),
    'Related results': ('関連する出力量', 'Related output quantities'),
    'Certificate candidate': ('証明書への掲載候補', 'Certificate candidate'),
    'Method': ('測定方式', 'Measurement method'),
    'cmc': ('校正測定能力（CMC）', 'CMC'),
}
POINT_ATTRIBUTE_VALUES = {
    'DCV group': {'positive': ('正', 'Positive'), 'negative': ('負', 'Negative'), 'zero': ('ゼロ', 'Zero')},
    'DCV model': {'output': ('出力', 'Output'), 'zero': ('ゼロ確認', 'Zero check')},
    'DUT specification': {'available': ('あり', 'Available'), 'missing': ('なし', 'Missing')},
    'Certificate candidate': {'yes': ('はい', 'Yes'), 'no': ('いいえ', 'No')},
    'Method': {
        'direct': ('直接測定', 'Direct measurement'), 'shunt': ('シャント', 'Shunt'),
        'ct': ('電流変換器', 'Current transducer'), 'electrical': ('電気出力', 'Electrical output'),
    },
}


class PointAttributeDelegate(QStyledItemDelegate):
    def __init__(self, dialog):
        super().__init__(dialog.attributes_table)
        self.dialog = dialog

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.column() > 0:
            header = self.dialog.attributes_table.horizontalHeaderItem(index.column())
            if header is not None:
                key = header.data(Qt.ItemDataRole.UserRole)
                option.text = self.dialog.attribute_value_label(key, option.text)


class ExternalSourcesDialog(QDialog):
    def __init__(self, window, *, variable=None):
        super().__init__(window)
        self.window = window
        self.japanese = window.language_manager.current_language == 'ja'
        self.base_dir = Path(window.current_file_path).resolve().parent if window.current_file_path else Path.cwd()
        self.setWindowTitle(self.label('外部データ参照', 'External Data Sources'))
        self.resize(980, 550)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        sources_page = QWidget()
        sources_layout = QVBoxLayout(sources_page)
        sources_layout.addWidget(QLabel(self.certificate_json_notice()))
        self.sources_table = QTableWidget(0, 5)
        self.sources_table.setHorizontalHeaderLabels([
            'ID', self.label('名前', 'Name'), self.label('ファイル', 'File'),
            self.label('形式', 'Format'), self.label('文字コード', 'Encoding'),
        ])
        self.sources_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.sources_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        sources_layout.addWidget(self.sources_table)
        source_actions = QHBoxLayout()
        self.button(source_actions, '追加', 'Add', self.add_source)
        self.button(source_actions, '削除', 'Remove', self.remove_source)
        self.button(source_actions, '参照…', 'Browse…', self.browse_source)
        source_actions.addStretch()
        sources_layout.addLayout(source_actions)
        tabs.addTab(sources_page, self.label('データソース', 'Sources'))

        bindings_page = QWidget()
        bindings_layout = QVBoxLayout(bindings_page)
        self.bindings_table = QTableWidget(0, 5)
        self.bindings_table.setHorizontalHeaderLabels([
            self.label('入力変数', 'Input variable'), self.label('データソース', 'Data source'),
            self.label('取り込む内容', 'Read as'), self.label('参照する列', 'Source columns'),
            self.label('行の絞り込み', 'Row filters'),
        ])
        self.bindings_table.verticalHeader().hide()
        self.bindings_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.bindings_table.verticalHeader().setDefaultSectionSize(2 * self.bindings_table.fontMetrics().lineSpacing() + 10)
        self.bindings_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.bindings_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.bindings_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.bindings_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.bindings_table.cellDoubleClicked.connect(lambda *_: self.edit_binding())
        bindings_layout.addWidget(self.bindings_table)
        binding_actions = QHBoxLayout()
        bindings_layout.addLayout(binding_actions)
        self.edit_button = self.button(binding_actions, '読み取り設定を編集…', 'Edit reading settings…', self.edit_binding)
        self.clear_button = self.button(binding_actions, '割り当てを解除', 'Clear mapping', self.remove_binding)
        self.bindings_table.itemSelectionChanged.connect(self.update_binding_actions)
        binding_actions.addStretch()
        tabs.addTab(bindings_page, self.label('変数の割り当て', 'Bindings'))

        attributes_page = QWidget()
        attributes_layout = QVBoxLayout(attributes_page)
        attributes_layout.addWidget(QLabel(self.label(
            'レンジや設定値など、ファイルの行を選ぶために使う値を校正点ごとに入力します。',
            'Enter values such as range and set point for matching each calibration point to file rows.')))
        self.attributes_table = QTableWidget()
        self.attributes_table.setItemDelegate(PointAttributeDelegate(self))
        self.attributes_table.verticalHeader().hide()
        self.attributes_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        attributes_layout.addWidget(self.attributes_table)
        attribute_actions = QHBoxLayout()
        attributes_layout.addLayout(attribute_actions)
        self.button(attribute_actions, '属性の列を追加…', 'Add an attribute column…', self.add_attribute)
        self.button(attribute_actions, '選択した属性の列を削除', 'Remove selected attribute column', self.remove_attribute)
        attribute_actions.addStretch()
        tabs.addTab(attributes_page, self.label('校正点の属性', 'Point Attributes'))

        self.prune_checkbox = QCheckBox(self.label(
            '未測定の校正点をプロジェクトから除外する', 'Remove unmeasured points from the project'))
        layout.addWidget(self.prune_checkbox)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.button(actions, '設定を適用', 'Apply Settings', self.apply_settings)
        self.reload_button = self.button(actions, '外部データを再読込して反映', 'Reload & Apply', self.reload_and_apply)
        actions.addStretch()
        self.button(actions, '閉じる', 'Close', self.reject)
        layout.addLayout(actions)

        self.draft = copy.deepcopy(window.get_save_data())
        if not self.draft.get('value_references'):
            self.draft['value_references'] = dict(version=1, points=[new_id() for _ in self.draft['value_names']],
                                                variables={}, rules={}, values={})
        refs = self.draft['value_references']
        for name in dict.fromkeys(self.draft['variables'] + self.draft['result_variables']):
            if name not in refs['variables']:
                refs['variables'][name] = new_id()
        for key, source in self.draft.get('external_sources', {}).items():
            if source['format'] != 'json_certificate':
                self.append_source(key, source)
        self.sources_table.itemChanged.connect(self.show_bindings)
        self.show_configuration(variable)
        if variable is not None and self.selected_variable() == variable:
            if self.sources_table.rowCount():
                tabs.setCurrentWidget(bindings_page)
                QTimer.singleShot(0, self, self.edit_binding)
            else:
                self.status.setText(self.label(f'{variable} に割り当てるファイルを登録してください。',
                                               f'Register a file to assign to {variable}.'))
        elif self.draft.get('external_bindings'):
            tabs.setCurrentWidget(bindings_page)

    def label(self, japanese, english):
        return japanese if self.japanese else english

    def attribute_label(self, key):
        return self.label(*POINT_ATTRIBUTE_LABELS.get(key, (key, key)))

    def attribute_value_label(self, key, value):
        return self.label(*POINT_ATTRIBUTE_VALUES.get(key, {}).get(value, (value, value)))

    def set_attribute_header(self, column, key):
        item = QTableWidgetItem(self.attribute_label(key))
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setToolTip(key)
        self.attributes_table.setHorizontalHeaderItem(column, item)

    def certificate_json_notice(self):
        return self.label('証明書JSONはレポートの「証明書情報…」で設定・再読込します。',
                          'Set and reload certificate JSON in Certificate information on the Report tab.')

    def button(self, layout, japanese, english, callback):
        button = QPushButton(self.label(japanese, english))
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def show_configuration(self, variable=None):
        attributes = self.draft.get('point_attributes', {})
        points = self.draft['value_references']['points']
        columns = list(dict.fromkeys(key for fields in attributes.values() for key in fields))
        self.attributes_table.clear()
        self.attributes_table.setRowCount(len(points))
        self.attributes_table.setColumnCount(len(columns) + 1)
        self.attributes_table.setHorizontalHeaderItem(0, QTableWidgetItem(self.label('校正点', 'Calibration point')))
        for column, key in enumerate(columns, 1):
            self.set_attribute_header(column, key)
        for row, (point, name) in enumerate(zip(points, self.draft['value_names'])):
            item = QTableWidgetItem(name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(point)
            self.attributes_table.setItem(row, 0, item)
            for column, key in enumerate(columns, 1):
                if key in attributes.get(point, {}):
                    self.attributes_table.setItem(row, column, QTableWidgetItem(attributes[point][key]))
        self.bindings = copy.deepcopy(self.draft.get('external_bindings', {}))
        self.show_bindings(variable=variable)

    def show_bindings(self, *, variable=None):
        table = self.bindings_table
        selected = variable if variable is not None else self.selected_variable()
        source_names = {self.source_text(row, 0): self.source_text(row, 1)
                        for row in range(self.sources_table.rowCount())}
        modes = mode_labels(self.label)
        outputs = set(self.draft['result_variables'])
        variables = [name for name, info in self.draft['variable_values'].items()
                     if name not in outputs and info.get('type') != 'result']
        table.clearContents()
        table.setRowCount(len(variables))
        for row, name in enumerate(variables):
            binding = self.bindings.get(name, {})
            source = binding.get('source_id', '')
            columns = [binding[key] for key in ('value_column', 'x_column', 'y_column') if key in binding]
            columns.extend(binding.get('value_columns', []))
            conditions = []
            fixed_conditions = []
            for rule in binding.get('filters', []):
                if 'point_attr' in rule:
                    attribute = self.attribute_label(rule['point_attr'])
                    operand = self.label(f'校正点の「{attribute}」', f'point attribute [{attribute}]')
                else:
                    operand = rule['value']
                condition = f'{rule["column"]} {rule["op"]} {operand}'
                conditions.append(condition)
                if 'value' in rule:
                    fixed_conditions.append(condition)
            summary = ' · '.join(fixed_conditions)
            point_conditions = len(conditions) - len(fixed_conditions)
            if point_conditions:
                count = self.label(f'校正点の属性で照合（{point_conditions} 条件）', f'Match point attributes ({point_conditions})')
                summary = '\n'.join(filter(None, (summary, count)))
            values = (name, source_names.get(source) or source, modes.get(binding.get('mode'), ''),
                      '\n'.join(columns), summary)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip('\n'.join(conditions) if column == 4 else value)
                table.setItem(row, column, item)
        table.resizeColumnsToContents()
        for column, maximum in enumerate((155, 185, 160, 170)):
            table.setColumnWidth(column, min(table.columnWidth(column), maximum))
        if variables:
            table.setCurrentCell(variables.index(selected) if selected in variables else 0, 0)
        self.update_binding_actions()

    def selected_variable(self):
        row = self.bindings_table.currentRow()
        item = self.bindings_table.item(row, 0) if row >= 0 else None
        return item.text() if item else None

    def update_binding_actions(self):
        name = self.selected_variable()
        self.edit_button.setEnabled(name is not None)
        self.clear_button.setEnabled(name in self.bindings)

    def edit_binding(self):
        name = self.selected_variable()
        if name is None:
            return
        try:
            sources = {key: source for key, source in self.collect_sources().items()
                       if source['format'] != 'json_certificate'}
        except ValueError as error:
            self.status.setText(str(error))
            return
        if not sources:
            self.status.setText(self.label('先に「データソース」でファイルを登録してください。',
                                           'Register a file on the Sources tab first.'))
            return
        variable_type = self.draft['variable_values'][name].get('type', 'A')
        editor = ExternalBindingDialog(self, name, variable_type, sources, self.attribute_columns(),
                                       self.bindings.get(name, {}))
        if editor.exec() == QDialog.DialogCode.Accepted:
            self.bindings[name] = editor.result_binding
            self.show_bindings()
            self.status.clear()

    def remove_binding(self):
        self.bindings.pop(self.selected_variable(), None)
        self.show_bindings()

    def attribute_columns(self):
        return [self.attributes_table.horizontalHeaderItem(column).data(Qt.ItemDataRole.UserRole)
                for column in range(1, self.attributes_table.columnCount())]

    def add_attribute(self):
        name, accepted = QInputDialog.getText(self, self.label('属性の列を追加', 'Add an attribute column'),
                                              self.label('属性名', 'Attribute name'))
        name = name.strip()
        if not accepted or not name:
            return
        if name in self.attribute_columns():
            self.status.setText(self.label('同じ名前の属性がすでにあります。', 'An attribute with this name already exists.'))
            return
        column = self.attributes_table.columnCount()
        self.attributes_table.insertColumn(column)
        self.set_attribute_header(column, name)
        self.attributes_table.setCurrentCell(0, column)

    def remove_attribute(self):
        column = self.attributes_table.currentColumn()
        if column > 0:
            self.attributes_table.removeColumn(column)

    def collect_attributes(self):
        columns = self.attribute_columns()
        points = self.draft['value_references']['points']
        return {point: {key: item.text() for column, key in enumerate(columns, 1)
                        if (item := self.attributes_table.item(row, column)) is not None}
                for row, point in enumerate(points)}

    def append_source(self, key, source):
        row = self.sources_table.rowCount()
        self.sources_table.insertRow(row)
        values = (key, source.get('name', ''), source.get('path', ''),
                  source.get('format', 'csv'), source.get('encoding', ''))
        for column, value in enumerate(values):
            self.sources_table.setItem(row, column, QTableWidgetItem(value))
        return row

    def add_source(self):
        used = {self.sources_table.item(row, 0).text() for row in range(self.sources_table.rowCount())}
        used.update(self.draft.get('external_sources', {}))
        index = 1
        while f'source_{index}' in used:
            index += 1
        key = f'source_{index}'
        self.sources_table.setCurrentCell(self.append_source(key, {'name': key}), 2)

    def remove_source(self):
        row = self.sources_table.currentRow()
        if row >= 0:
            self.sources_table.removeRow(row)
            self.show_bindings()

    def browse_source(self):
        row = self.sources_table.currentRow()
        if row < 0:
            return
        current = self.sources_table.item(row, 2).text()
        path, _ = QFileDialog.getOpenFileName(self, self.windowTitle(), str(self.base_dir / current),
                                             self.label('外部データ', 'External data') + ' (*.csv *.json);;'
                                             + self.label('すべてのファイル', 'All files') + ' (*)')
        if path:
            format_name = detect_external_format(path)
            if format_name == 'json_certificate':
                self.status.setText(self.certificate_json_notice())
                self.status.setToolTip('')
                return
            self.sources_table.item(row, 2).setText(path)
            self.sources_table.item(row, 3).setText(format_name)
            self.status.clear()
            self.status.setToolTip('')

    def source_text(self, row, column):
        item = self.sources_table.item(row, column)
        return item.text().strip() if item else ''

    def collect_sources(self):
        sources = {key: source for key, source in self.draft.get('external_sources', {}).items()
                   if source['format'] == 'json_certificate'}
        for row in range(self.sources_table.rowCount()):
            key, name, path, format_name, encoding = (
                self.source_text(row, column) for column in range(5))
            if key in sources:
                raise ValueError(self.label(f'ソース ID が重複しています {key}', f'Duplicate source ID {key}'))
            if format_name == 'json_certificate' or detect_external_format(self.base_dir / path) == 'json_certificate':
                raise ValueError(self.certificate_json_notice())
            sources[key] = dict(name=name, path=path, format=format_name)
            if encoding:
                sources[key]['encoding'] = encoding
        return sources

    def configuration(self):
        candidate = dict(self.draft, external_sources=self.collect_sources(),
                         external_bindings=self.bindings, point_attributes=self.collect_attributes())
        validate_project(candidate)
        return candidate

    def apply_settings(self):
        self.apply(reload=False)

    def reload_and_apply(self):
        self.apply(reload=True)

    def apply(self, *, reload):
        try:
            candidate = self.configuration()
            summary = self.label('設定を反映しました。', 'Settings applied.')
            details = []
            if reload:
                candidate, report = apply_external_bindings(candidate, base_dir=self.base_dir,
                                                            prune_missing_points=self.prune_checkbox.isChecked(),
                                                            refresh_certificate=False)
                updated, skipped = report['updated_points'], report['skipped_points']
                summary = self.label(f'{updated} 点を更新、{skipped} 点をスキップしました。',
                                     f'Updated {updated} points. Skipped {skipped} points.')
                details = [message for point in report['points'].values()
                           for message in point['warnings'] + point['errors']]
                if details:
                    summary += self.label(f' 詳細 {len(details)} 件。', f' {len(details)} diagnostics.')
            if not self.window.apply_external_data(candidate):
                return False
            self.draft = copy.deepcopy(self.window.get_save_data())
            self.show_configuration()
            self.status.setText(summary)
            self.status.setToolTip('\n'.join(details))
            return True
        except (ValueError, LookupError, OSError, ArithmeticError) as error:
            self.status.setText(str(error))
            self.status.setToolTip('')
            return False
