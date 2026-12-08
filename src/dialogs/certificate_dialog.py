"""Certificate information and a result-table editor; document layout stays fixed."""
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget, QHeaderView, QStyle, QStyleOptionHeader)

from src.utils.certificate import (FIELDS, certificate_image_directory, certificate_json_sources,
    default_certificate, normalize_certificate, validate_certificate, format_certificate_number, coverage_columns)
from src.utils.cmc import CertificateCMC, validate_cmc_conditions
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.external_binder import load_certificate_info
from src.utils.ui_translation import tr_ui
from src.utils.value_references import enable_references, new_id


def button(layout, title, action):
    widget = QPushButton(tr_ui(title))
    widget.clicked.connect(action)
    layout.addWidget(widget)
    return widget


def make_column(label, kind='manual', quantity_id='', metric='value', unit='', scale='1'):
    return dict(id=new_id(), label=label, kind=kind, quantity_id=quantity_id,
                metric=metric, unit=unit, scale=scale)


class CertificateHeader(QHeaderView):
    """Paint the coverage-factor symbol in italic, without italicizing its label."""
    def __init__(self, owner):
        super().__init__(Qt.Horizontal, owner.rows)
        self.owner = owner

    def paintSection(self, painter, rect, index):
        columns = self.owner.row_columns
        column = columns[index-1] if 1 <= index <= len(columns) else None
        if not column or column['kind'] != 'result' or column['metric'] != 'k':
            return super().paintSection(painter, rect, index)
        option = QStyleOptionHeader(); self.initStyleOption(option)
        option.rect = rect; option.section = index; option.text = ''
        painter.save()
        self.style().drawControl(QStyle.CE_Header, option, painter, self)
        document = QTextDocument(); document.setDefaultFont(self.font()); document.setDocumentMargin(0)
        from src.utils.certificate import escaped
        document.setHtml('<div align="center">'+escaped(column['label'])+'<br><i>k</i></div>')
        document.setTextWidth(rect.width())
        painter.setClipRect(rect)
        painter.translate(rect.x(), rect.y() + max(0, (rect.height()-document.size().height())/2))
        document.drawContents(painter)
        painter.restore()


class ColumnDialog(QDialog):
    """Edit one column; an output brings its uncertainty with it."""
    def __init__(self, owner, column=None):
        super().__init__(owner)
        self.owner = owner
        self.column = copy.deepcopy(column or make_column(''))
        self.setWindowTitle(tr_ui('掲載する列')); self.setMinimumWidth(440)
        form = QFormLayout(self)
        self.source = QComboBox()
        self.source.addItem(tr_ui('条件・公称値を記入'), dict(kind='manual', quantity_id='', metric='value'))
        for name in owner.window.variables:
            ident = owner.references['variables'][name]
            kind = 'result' if name in owner.window.result_variables else 'quantity'
            label = tr_ui('出力量') if kind == 'result' else tr_ui('入力量')
            definition = owner.window.variable_values[name].get('definition', '')
            self.source.addItem(f'{label}: {name}' + (f' — {definition}' if definition else ''),
                                dict(kind=kind, quantity_id=ident, metric='value'))
        target = {k: self.column[k] for k in ('kind', 'quantity_id', 'metric')}
        index = self.source.findData(target)
        if column and index < 0:
            self.source.addItem(tr_ui('参照先が見つかりません'), target); index = self.source.count()-1
        self.source.setCurrentIndex(max(0, index))
        self.heading = QLineEdit(self.column['label'])
        self.unit = QComboBox()
        self.cmc_quantity = QLineEdit(self.column.get('cmc_quantity', ''))
        form.addRow(tr_ui('掲載する値'), self.source)
        form.addRow(tr_ui('見出し'), self.heading)
        form.addRow(tr_ui('表示単位'), self.unit)
        form.addRow(tr_ui('CMC測定量コード'), self.cmc_quantity)
        self.hint = QLabel(tr_ui('出力量には対応する拡張不確かさの列を付けます。'))
        self.hint.setWordWrap(True); form.addRow(self.hint)
        self.source.currentIndexChanged.connect(self.source_changed)
        self.source_changed()
        if column:
            idx = self.unit.findData([column['unit'], column['scale']])
            if idx < 0:
                self.unit.addItem(column['unit'] or tr_ui('単位なし'), [column['unit'], column['scale']]); idx = self.unit.count()-1
            self.unit.setCurrentIndex(idx)
        self.error = QLabel(); self.error.setWordWrap(True); form.addRow(self.error)
        controls = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        controls.button(QDialogButtonBox.Cancel).setText(tr_ui('キャンセル'))
        controls.accepted.connect(self.save); controls.rejected.connect(self.reject); form.addRow(controls)

    def source_changed(self, *_):
        source = self.source.currentData(); self.unit.clear()
        self.cmc_quantity.setEnabled(source['kind'] == 'result')
        if self.sender() is self.source:
            self.cmc_quantity.clear()
        self.unit.setEditable(source['kind'] == 'manual')
        name = next((n for n, ident in self.owner.references['variables'].items() if ident == source['quantity_id']), '')
        unit = self.owner.window.variable_values.get(name, {}).get('unit', '')
        self.unit.addItem(unit or tr_ui('単位なし'), [unit, '1'])
        # Prefix conversion is offered only for an explicitly recognized base unit.
        if unit in ('V', 'A', 'Ω', 'Ohm', 'W', 'Hz', 's', 'm', 'g', 'Pa', 'F', 'H'):
            for prefix, factor in (('n', '1e9'), ('µ', '1e6'), ('m', '1e3'), ('k', '1e-3'), ('M', '1e-6')):
                self.unit.addItem(prefix+unit, [prefix+unit, factor])
        if not self.heading.text().strip() or self.sender() is self.source:
            self.heading.setText(name or tr_ui('条件'))

    def save(self):
        if not self.heading.text().strip():
            self.error.setText(tr_ui('見出しを入力してください。')); return
        source = self.source.currentData()
        if source['kind'] == 'result' and any(
                c['kind'] == 'result' and c['metric'] == 'value' and c['quantity_id'] == source['quantity_id']
                and c['id'] != self.column['id'] for c in self.owner.section()['columns']):
            self.error.setText(tr_ui('この出力量は既に掲載されています。')); return
        self.column.update(self.source.currentData())
        manual = self.source.currentData()['kind'] == 'manual'
        unit = self.unit.currentText().strip() if manual else self.unit.currentData()[0]
        if manual and unit == tr_ui('単位なし'): unit = ''
        self.column.update(label=self.heading.text().strip(), unit=unit,
                           scale='1' if manual else self.unit.currentData()[1])
        self.column.pop('cmc_quantity', None)
        if self.cmc_quantity.isEnabled() and self.cmc_quantity.text().strip():
            self.column['cmc_quantity'] = self.cmc_quantity.text().strip()
        self.accept()


class CertificateDialog(QDialog):
    def __init__(self, window, page=0):
        super().__init__(window)
        self.window = window
        self.config = normalize_certificate(window.certificate) if window.certificate else default_certificate()
        self.sources = copy.deepcopy(window.external_sources)
        self.base_dir = Path(window.current_file_path).resolve().parent if window.current_file_path else Path.cwd()
        active_sources = certificate_json_sources(self.config, self.sources)
        self.loaded_source_id = next(reversed(active_sources), '')
        self.source_changed = False
        draft = SimpleNamespace(variables=window.variables, value_names=window.value_names,
                                value_references=copy.deepcopy(window.value_references))
        self.references = enable_references(draft)
        self.point_names = dict(zip(self.references['points'], window.value_names))
        self._section_id = None; self._loading = True; self.row_columns = []
        self.setWindowTitle(tr_ui('校正証明書の設定')); self.resize(960, 740)
        layout = QVBoxLayout(self); self.tabs = QTabWidget(); layout.addWidget(self.tabs)
        self.build_info(); self.build_results()
        self.error = QLabel(); self.error.setWordWrap(True); layout.addWidget(self.error)
        controls = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        controls.button(QDialogButtonBox.Save).setText(tr_ui('保存'))
        controls.button(QDialogButtonBox.Cancel).setText(tr_ui('キャンセル'))
        controls.accepted.connect(self.save); controls.rejected.connect(self.reject); layout.addWidget(controls)
        self._loading = False
        self.load_section()
        self.tabs.currentChanged.connect(self.refresh_cmc_preview)
        self.tabs.setCurrentIndex(min(page, 1))
        for widget in self.findChildren(QPushButton): widget.setAutoDefault(False)

    def build_info(self):
        content = QWidget(); body = QVBoxLayout(content); self.info_fields = {}
        self.build_source_controls(body)
        self.language = QComboBox(); self.language.addItem('日本語', 'ja'); self.language.addItem('English', 'en')
        self.language.setCurrentIndex(self.language.findData(self.config['language']))
        row = QFormLayout(); row.addRow(tr_ui('証明書の言語'), self.language); body.addLayout(row)
        groups = [
            ('依頼・校正対象', ('certificate_number', 'issue_date', 'calibration_date', 'customer_name', 'customer_address', 'product_name', 'manufacturer', 'model', 'serial_number', 'asset_number')),
            ('実施条件・トレーサビリティ', ('location', 'conditions', 'traceability')),
            ('発行機関', ('issuer_name', 'issuer_address', 'responsible_person')),
            ('必要な場合の追記', ('receipt_date', 'item_condition', 'departures', 'statement'))]
        for title, fields in groups:
            box = QGroupBox(tr_ui(title)); form = QFormLayout(box)
            for key in fields:
                multiline = key in ('customer_address', 'issuer_address', 'conditions', 'traceability', 'statement', 'departures')
                editor = QPlainTextEdit() if multiline else QLineEdit()
                value = self.config['info'].get(key, '')
                if multiline: editor.setMaximumHeight(64); editor.setPlainText(value)
                else: editor.setText(value)
                form.addRow(tr_ui(FIELDS[key][0]), editor); self.info_fields[key] = editor
            if title == '必要な場合の追記':
                box.setCheckable(True)
                def expanded(checked, current=form):
                    for i in range(current.count()):
                        widget = current.itemAt(i).widget()
                        if widget: widget.setVisible(checked)
                box.toggled.connect(expanded)
                box.setChecked(False)
            body.addWidget(box)
        cmc = self.config.get('cmc', {})
        self.cmc_pin = (cmc.get('path'), cmc.get('revision'), cmc.get('sha256'))
        cmc_box = QGroupBox(tr_ui('校正測定能力（CMC）'))
        cmc_form = QFormLayout(cmc_box)
        master_row = QHBoxLayout()
        self.cmc_path = QLineEdit(cmc.get('path', ''))
        master_row.addWidget(self.cmc_path, 1)
        button(master_row, '参照…', self.choose_cmc_master)
        cmc_form.addRow(tr_ui('CMCマスタ（JSON）'), master_row)
        self.cmc_revision = QLineEdit(cmc.get('revision', ''))
        cmc_form.addRow(tr_ui('CMCマスタの版'), self.cmc_revision)
        self.cmc_floor_note = QLineEdit(cmc.get('floor_note', ''))
        cmc_form.addRow(tr_ui('下限適用時の証明書注記'), self.cmc_floor_note)
        body.addWidget(cmc_box)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(content)
        self.tabs.addTab(scroll, tr_ui('証明書情報'))

    def build_source_controls(self, body):
        form = QFormLayout()
        row = QHBoxLayout()
        self.source_combo = QComboBox()
        self.source_combo.addItem(tr_ui('手動入力'), '')
        for key, source in certificate_json_sources({}, self.sources).items():
            self.source_combo.addItem(f"JSON · {source['name']}", key)
        self.source_combo.setCurrentIndex(self.source_combo.findData(self.loaded_source_id))
        row.addWidget(self.source_combo, 1)
        button(row, 'JSONを選択…', self.choose_certificate_json)
        self.reload_json_button = button(row, 'JSONを再読込', self.reload_certificate_json)
        self.remove_json_button = button(row, '登録を解除', self.remove_certificate_json)
        form.addRow(tr_ui('入力元'), row)
        image_row = QHBoxLayout()
        self.image_directory = QLabel()
        self.image_directory.setWordWrap(True)
        self.image_directory.setTextInteractionFlags(Qt.TextSelectableByMouse)
        image_row.addWidget(self.image_directory, 1)
        self.image_directory_button = button(image_row, '変更…', self.choose_image_directory)
        self.reset_image_directory_button = button(image_row, '既定に戻す', self.reset_image_directory)
        form.addRow(tr_ui('証明書画像フォルダ'), image_row)
        body.addLayout(form)
        self.source_combo.currentIndexChanged.connect(self.update_source_controls)
        self.update_source_controls()
        self.source_changed = False

    def update_source_controls(self, *_):
        self.source_changed = True
        if hasattr(self, 'error'):
            self.error.clear()
        source_id = self.source_combo.currentData()
        source = self.sources.get(source_id)
        project = dict(certificate=dict(source_id=source_id), external_sources=self.sources)
        directory = certificate_image_directory(project, self.base_dir)
        self.image_directory.setText(str(directory))
        self.source_combo.setToolTip(str(self.base_dir / source['path']) if source else '')
        self.reload_json_button.setEnabled(bool(source))
        self.remove_json_button.setEnabled(bool(source))
        self.image_directory_button.setEnabled(bool(source))
        self.reset_image_directory_button.setEnabled(bool(source and 'image_dir' in source))

    def choose_certificate_json(self):
        path, _ = QFileDialog.getOpenFileName(self, tr_ui('JSONを選択…'), str(self.base_dir), 'JSON (*.json)')
        if not path:
            return
        path = Path(path).resolve()
        key = next((key for key, source in certificate_json_sources({}, self.sources).items()
                    if (self.base_dir / source['path']).resolve() == path), None)
        if key is None:
            key = new_id()
            self.sources[key] = dict(name=path.name, path=str(path), format='json_certificate')
            self.source_combo.addItem(f'JSON · {path.name}', key)
        self.source_combo.setCurrentIndex(self.source_combo.findData(key))
        self.reload_certificate_json()

    def remove_certificate_json(self):
        source_id = self.source_combo.currentData()
        self.sources.pop(source_id)
        current = self.source_combo.currentIndex()
        self.source_combo.setCurrentIndex(0)
        self.source_combo.removeItem(current)

    def choose_image_directory(self):
        path = QFileDialog.getExistingDirectory(self, tr_ui('証明書画像フォルダ'), self.image_directory.text())
        if path:
            self.sources[self.source_combo.currentData()]['image_dir'] = path
            self.update_source_controls()

    def reset_image_directory(self):
        self.sources[self.source_combo.currentData()].pop('image_dir', None)
        self.update_source_controls()

    def reload_certificate_json(self):
        try:
            self.read_certificate_json()
            self.error.clear()
        except (ValueError, OSError, LookupError, ArithmeticError) as error:
            self.error.setText(str(error))

    def read_certificate_json(self):
        source_id = self.source_combo.currentData()
        fields = load_certificate_info(self.sources[source_id], self.language.currentData(), self.base_dir)
        for key, value in fields.items():
            editor = self.info_fields[key]
            if isinstance(editor, QPlainTextEdit):
                editor.setPlainText(value)
            else:
                editor.setText(value)
        self.loaded_source_id = source_id
        self.source_changed = True

    def build_results(self):
        page = QWidget(); body = QVBoxLayout(page)
        row = QHBoxLayout(); self.section_list = QComboBox(); self.section_list.setMinimumWidth(260); row.addWidget(self.section_list, 1)
        for section in self.config['sections']: self.section_list.addItem(section['title'], section['id'])
        button(row, '項目を追加', self.add_section); button(row, '項目を削除', self.delete_section); body.addLayout(row)
        form = QFormLayout(); self.section_fields = {}
        for key, title in (('title', '校正項目名'), ('method', '方法・手順書番号'), ('conditions', '項目の校正条件'), ('notes', '項目の注記')):
            editor = QLineEdit(); form.addRow(tr_ui(title), editor); self.section_fields[key] = editor
        self.cmc_conditions = QLineEdit()
        self.cmc_conditions.setPlaceholderText('{"method":"dc", "dut":"meter", "site":"permanent"}')
        self.cmc_conditions.editingFinished.connect(self.refresh_cmc_preview)
        form.addRow(tr_ui('CMC共通条件（JSON）'), self.cmc_conditions)
        body.addLayout(form)
        row = QHBoxLayout()
        button(row, '列を追加…', self.add_column); button(row, '選択列を変更…', self.edit_column)
        button(row, '列を削除', self.delete_column)
        button(row, '列を左へ', lambda: self.move_column(-1)); button(row, '列を右へ', lambda: self.move_column(1))
        row.addStretch(); body.addLayout(row)
        self.rows = QTableWidget(); self.rows.setAlternatingRowColors(True)
        self.rows.setHorizontalHeader(CertificateHeader(self))
        self.rows.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.rows.horizontalHeader().setStretchLastSection(True)
        self.rows.horizontalHeader().sectionDoubleClicked.connect(self.edit_column)
        body.addWidget(self.rows, 1)
        row = QHBoxLayout(); button(row, '行を上へ', lambda: self.move_row(-1)); button(row, '行を下へ', lambda: self.move_row(1))
        row.addStretch(); body.addLayout(row)
        hint = QLabel(tr_ui('掲載する点にチェックします。計算値は参照表示し、条件と注記だけをここで記入します。'))
        hint.setWordWrap(True); body.addWidget(hint)
        self.section_list.currentIndexChanged.connect(self.change_section)
        self.tabs.addTab(page, tr_ui('結果表の設定'))

    def section(self):
        return next((s for s in self.config['sections'] if s['id'] == self._section_id), None)

    def choose_cmc_master(self):
        path, _ = QFileDialog.getOpenFileName(self, tr_ui('CMCマスタを選択'), str(self.base_dir), 'JSON (*.json)')
        if not path:
            return
        try:
            content = Path(path).read_bytes()
            data = json.loads(content.decode('utf-8-sig'))
            revision = data['revision']
            if not isinstance(revision, str) or not revision.strip():
                raise ValueError('Missing CMC master revision')
        except (KeyError, TypeError, ValueError, OSError) as error:
            self.error.setText(str(error))
            return
        self.error.clear()
        self.cmc_path.setText(path)
        self.cmc_revision.setText(revision)
        self.cmc_pin = (path, revision, hashlib.sha256(content).hexdigest())

    def cmc_settings(self):
        path = self.cmc_path.text().strip()
        if path:
            revision = self.cmc_revision.text().strip()
            settings = dict(path=path, revision=revision, floor_note=self.cmc_floor_note.text().strip())
            if (path, revision) == self.cmc_pin[:2] and self.cmc_pin[2]:
                settings['sha256'] = self.cmc_pin[2]
            return settings
        return None

    def update_cmc_conditions(self, section):
        text = self.cmc_conditions.text().strip()
        if text:
            conditions = json.loads(text)
            validate_cmc_conditions(conditions)
            section['cmc_conditions'] = conditions
        else:
            section.pop('cmc_conditions', None)

    def refresh_cmc_preview(self, *_):
        section = self.section()
        if self._loading or section is None or self.tabs.currentIndex() != 1:
            return
        try:
            self.update_cmc_conditions(section)
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.error.clear()
        self.commit_section()
        self.refresh_rows()

    def commit_section(self):
        section = self.section()
        if self._loading or not section: return
        section.update({key: editor.text() for key, editor in self.section_fields.items()})
        for i, row in enumerate(section['rows']):
            row['included'] = self.rows.item(i, 0).checkState() == Qt.Checked
            row['note'] = self.rows.item(i, len(self.row_columns)+1).text()
            row['cells'] = {c['id']: self.rows.item(i, j+1).text() for j, c in enumerate(self.row_columns) if c['kind'] == 'manual'}
        index = self.section_list.findData(section['id'])
        if index >= 0: self.section_list.setItemText(index, section['title'])

    def change_section(self, *_):
        if self._loading:
            return
        section = self.section()
        if section:
            try:
                self.update_cmc_conditions(section)
            except ValueError as error:
                self.error.setText(str(error))
                self._loading = True
                self.section_list.setCurrentIndex(self.section_list.findData(self._section_id))
                self._loading = False
                return
        self.commit_section()
        self.load_section()

    def load_section(self):
        self._section_id = self.section_list.currentData(); section = self.section(); self._loading = True
        for key, editor in self.section_fields.items():
            editor.setText(section[key] if section else '')
            editor.setEnabled(bool(section))
        cmc = section.get('cmc_conditions', {}) if section else {}
        self.cmc_conditions.setText(json.dumps(cmc, ensure_ascii=False) if cmc else '')
        self.cmc_conditions.setEnabled(bool(section))
        self.rows.setEnabled(bool(section))
        self._loading = False; self.refresh_rows()

    def refresh_rows(self):
        section = self.section(); self.rows.setRowCount(0)
        if not section: return
        section['columns'] = coverage_columns(section['columns'], self.config['language'])
        existing = {r['point_id'] for r in section['rows']}
        section['rows'] += [dict(point_id=p, included=False, cells={}, note='') for p in self.references['points'] if p not in existing]
        self.row_columns = copy.deepcopy(section['columns'])
        self.rows.setColumnCount(len(self.row_columns)+2)
        self.rows.setHorizontalHeaderLabels([tr_ui('採用')] + [c['label'] + ('\nk' if c['kind'] == 'result' and c['metric'] == 'k' else '\n'+c['unit'] if c['unit'] else '') for c in self.row_columns] + [tr_ui('行の注記')])
        self.rows.setRowCount(len(section['rows']))
        project = self.window.get_save_data()
        project['value_references'] = self.references
        snapshot = EvaluationSnapshot(project)
        config = {'info': {'calibration_date': self.info_fields['calibration_date'].text().strip()}}
        if self.cmc_settings():
            config['cmc'] = self.cmc_settings()
        policy = CertificateCMC(project, config, self.base_dir)
        names = {ident: name for name, ident in self.references['variables'].items()}
        outputs = {c['quantity_id']: c for c in self.row_columns if c['kind'] == 'result' and c['metric'] == 'value'}
        for i, row in enumerate(section['rows']):
            check = QTableWidgetItem(); check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            check.setCheckState(Qt.Checked if row['included'] else Qt.Unchecked); self.rows.setItem(i, 0, check)
            decisions = {}
            for j, column in enumerate(self.row_columns):
                kind = column['kind']
                tooltip = ''
                try:
                    point = self.references['points'].index(row['point_id'])
                    if kind == 'manual': value = row['cells'].get(column['id'], '')
                    elif kind == 'point': value = self.point_names[row['point_id']]
                    else:
                        name = names[column['quantity_id']]
                        cmc = None
                        if kind == 'result' and column['quantity_id'] in outputs:
                            output = outputs[column['quantity_id']]
                            result = snapshot.output(name, point)
                            if name not in decisions:
                                decisions[name] = policy.resolve(section, output, name, row['point_id'], result, final=False)
                            cmc, audit = decisions[name]
                            if audit is not None:
                                tooltip = (f"{audit['rule_id']} ({audit['revision']})\n"
                                           f"CMC = {cmc} {result['unit']}\nU_calc = {audit['U_calc']} {result['unit']}\n"
                                           f"k_calc = {audit['k_calc']} / k_reported = {audit['k_reported']}")
                        value = format_certificate_number(snapshot, column, name, point, cmc_override=cmc)
                except (ValueError, KeyError, TypeError) as error:
                    value = tr_ui('取得できません：{0}').format(str(error))
                item = QTableWidgetItem(str(value))
                item.setToolTip(tooltip or str(value))
                if kind != 'manual': item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.rows.setItem(i, j+1, item)
            self.rows.setItem(i, len(self.row_columns)+1, QTableWidgetItem(row['note']))
        self.rows.resizeColumnsToContents()
        for j, column in enumerate(self.row_columns):
            if column['kind'] == 'result' and column['metric'] == 'k':
                self.rows.setColumnWidth(j+1, max(self.rows.columnWidth(j+1), self.rows.fontMetrics().horizontalAdvance(column['label']) + 20))

    def add_section(self):
        self.commit_section()
        columns = [make_column(tr_ui('校正点'), 'point')]
        if self.window.result_variables:
            name = self.window.result_variables[0]; ident = self.references['variables'][name]
            unit = self.window.variable_values[name].get('unit', '')
            columns += [make_column(name, 'result', ident, unit=unit), make_column(tr_ui('拡張不確かさ'), 'result', ident, 'U', unit)]
        section = dict(id=new_id(), title=tr_ui('新しい校正項目'), method='', conditions='', notes='', columns=columns,
                       rows=[dict(point_id=p, included=True, cells={}, note='') for p in self.references['points']])
        self.config['sections'].append(section)
        self.section_list.addItem(section['title'], section['id']); self.section_list.setCurrentIndex(self.section_list.count()-1)
        self.load_section()

    def delete_section(self):
        if not self.section(): return
        ident = self._section_id; self._section_id = None
        self.config['sections'] = [s for s in self.config['sections'] if s['id'] != ident]
        self.section_list.removeItem(self.section_list.currentIndex()); self.load_section()

    def selected_column(self, index=None):
        if type(index) is not int: index = self.rows.currentColumn()
        return index-1

    def add_column(self):
        self.commit_section()
        if not self.section(): return
        dialog = ColumnDialog(self)
        if dialog.exec():
            column = dialog.column; self.section()['columns'].append(column)
            if column['kind'] == 'result':
                self.section()['columns'].append(make_column(tr_ui('拡張不確かさ'), 'result', column['quantity_id'], 'U', column['unit'], column['scale']))
            self.refresh_rows()

    def edit_column(self, index=None):
        self.commit_section(); index = self.selected_column(index); section = self.section()
        if not section or not 0 <= index < len(section['columns']): return
        column = section['columns'][index]
        if column['kind'] == 'point': return
        if column['kind'] == 'result' and column['metric'] in ('U', 'k'):
            index = next((i for i,c in enumerate(section['columns']) if c['kind'] == 'result' and c['quantity_id'] == column['quantity_id'] and c['metric'] == 'value'), None)
            if index is None:
                self.error.setText(tr_ui('対応する出力量がありません。列を削除して出力量を追加してください。')); return
            column = section['columns'][index]
        dialog = ColumnDialog(self, column)
        if not dialog.exec(): return
        related = [c for c in section['columns'] if column['kind'] == 'result' and c['kind'] == 'result' and c['quantity_id'] == column['quantity_id'] and c['metric'] == 'U']
        section['columns'][index] = dialog.column
        if dialog.column['kind'] == 'result':
            replacement = make_column(tr_ui('拡張不確かさ'), 'result', dialog.column['quantity_id'], 'U', dialog.column['unit'], dialog.column['scale'])
            if related: related[0].update({k:v for k,v in replacement.items() if k != 'id'})
            else: section['columns'].insert(index+1, replacement)
        elif related: section['columns'] = [c for c in section['columns'] if c not in related]
        self.refresh_rows()

    def delete_column(self):
        self.commit_section(); index = self.selected_column(); section = self.section()
        if not section or not 0 <= index < len(section['columns']): return
        column = section['columns'][index]
        if column['kind'] == 'point': return
        section['columns'] = [c for c in section['columns'] if c['id'] != column['id'] and not (column['kind'] == c['kind'] == 'result' and c['quantity_id'] == column['quantity_id'])]
        self.refresh_rows()

    def move_column(self, offset):
        self.commit_section(); index = self.selected_column(); section = self.section()
        if not section or not 0 <= index < len(section['columns']) or not 0 <= index+offset < len(section['columns']): return
        columns = section['columns']; columns[index], columns[index+offset] = columns[index+offset], columns[index]
        self.refresh_rows(); self.rows.setCurrentCell(0, index+offset+1)

    def move_row(self, offset):
        self.commit_section(); index = self.rows.currentRow(); section = self.section()
        if not section or index < 0 or not 0 <= index+offset < len(section['rows']): return
        rows = section['rows']; rows[index], rows[index+offset] = rows[index+offset], rows[index]
        self.refresh_rows(); self.rows.setCurrentCell(index+offset, 0)

    def capture(self):
        self.commit_section(); self.config['language'] = self.language.currentData()
        if self.section():
            self.update_cmc_conditions(self.section())
        cmc = self.cmc_settings()
        if cmc:
            self.config['cmc'] = cmc
        else:
            self.config.pop('cmc', None)
        self.config['info'] = {k: e.toPlainText() if isinstance(e, QPlainTextEdit) else e.text() for k,e in self.info_fields.items()}
        if self.source_changed:
            self.config['source_id'] = self.source_combo.currentData()
        return normalize_certificate(self.config)

    def save(self):
        try:
            source_id = self.source_combo.currentData()
            if source_id and source_id != self.loaded_source_id:
                self.read_certificate_json()
            config = self.capture(); validate_certificate(config)
            self.window.certificate = config; self.window.value_references = copy.deepcopy(self.references)
            self.window.external_sources = self.sources
            self.accept()
        except Exception as error: self.error.setText(str(error))
