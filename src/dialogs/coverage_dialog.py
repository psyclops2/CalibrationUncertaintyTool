from src.utils.ui_translation import tr_ui
import math
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QComboBox,
                               QLineEdit, QLabel, QDialogButtonBox, QMessageBox, QCheckBox,
                               QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView)
from PySide6.QtCore import Qt
from src.utils.coverage import validate_coverage, coverage_probability
from src.utils.number_formatter import format_coverage_factor, format_expanded_uncertainty


class CoverageDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr_ui('拡張不確かさの設定'))
        self.setMinimumWidth(640)
        self.settings = None
        owner = parent if hasattr(parent, 'get_save_data') else getattr(parent, 'main_window', None)
        self.output_name = (parent.result_combo.currentText() if hasattr(parent, 'result_combo') else
                            owner.get_selected_result_variable() if hasattr(owner, 'get_selected_result_variable') else '')
        self._preview_inputs = []
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        scope = tr_ui('{0}（すべての校正点）').format(self.output_name) if self.output_name else tr_ui('すべての校正点')
        form.addRow(tr_ui('適用先'), QLabel(scope))
        self.method = QComboBox()
        for key, label in (
            ('student', tr_ui('包含確率を指定して計算')),
            ('manual', tr_ui('包含係数 k を直接指定')),
            ('ea', tr_ui('EA-4/02の表を使用（95.45%）')),
            ('table', tr_ui('設定済みのt分布表を使用（95%）')),
            ('legacy', tr_ui('NITE 指針')),
        ):
            self.method.addItem(label, key)
        self.method.setCurrentIndex(self.method.findData(settings.get('method', 'legacy')))
        self.factor = QLineEdit(str(settings.get('k', '2')))
        self.note = QLineEdit(settings.get('note', ''))
        self.probability = QComboBox()
        self.probability.setEditable(True)
        self.probability.addItems(['95','95.45','99'])
        probability = settings.get('probability', .95 if settings.get('method') == 'student' else None)
        self.probability.setCurrentText('' if probability is None else f'{float(probability)*100:g}')
        self.fixed_probability = QLabel()
        self.floor_df = QCheckBox(tr_ui('整数に切り捨てる'))
        self.floor_df.setChecked(settings.get('floor_df',False))
        form.addRow(tr_ui('計算方法'), self.method)
        form.addRow(tr_ui('包含確率（%）'),self.probability)
        form.addRow(tr_ui('包含確率'), self.fixed_probability)
        form.addRow(tr_ui('自由度の扱い'),self.floor_df)
        form.addRow(tr_ui('包含係数 k'), self.factor)
        self.note_label = QLabel()
        self.note.setPlaceholderText(tr_ui('校正手順書・証明書などの参照先'))
        form.addRow(self.note_label, self.note)
        def update_fields():
            method = self.method.currentData()
            if method == 'student' and not self.probability.currentText().strip():
                self.probability.setCurrentText('95')
            form.setRowVisible(self.factor,method=='manual')
            form.setRowVisible(self.probability,method in ('manual','student'))
            form.setRowVisible(self.floor_df,method=='student')
            form.setRowVisible(self.fixed_probability, method not in ('manual','student'))
            if method in ('ea', 'table'):
                probability = coverage_probability({'method': method})
                self.fixed_probability.setText(f'{probability*100:g}%')
            elif method == 'legacy':
                self.fixed_probability.setText(tr_ui('約95%'))
            self.note_label.setText(tr_ui('根拠・参照資料') if method == 'manual' else tr_ui('根拠・参照資料（任意）'))
            self.update_preview()
        self.method.currentIndexChanged.connect(update_fields)
        self.preview_group = QGroupBox(tr_ui('計算値の確認'))
        preview_layout = QVBoxLayout(self.preview_group)
        preview_layout.addWidget(QLabel(tr_ui('拡張不確かさ U = k × 合成標準不確かさ u_c')))
        self.preview_table = QTableWidget(0, 4)
        self.preview_table.setHorizontalHeaderLabels([
            tr_ui('校正点'), tr_ui('使用する自由度'), tr_ui('包含係数 k'), tr_ui('拡張不確かさ U')])
        self.preview_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.preview_table.verticalHeader().hide()
        self.preview_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.preview_table.horizontalHeader().setMinimumSectionSize(100)
        preview_layout.addWidget(self.preview_table)
        layout.addWidget(self.preview_group)
        if self.output_name and hasattr(owner, 'get_save_data'):
            from src.utils.evaluation_snapshot import EvaluationSnapshot
            snapshot = EvaluationSnapshot(owner.get_save_data())
            for point, name in enumerate(owner.value_names):
                try:
                    result = snapshot.output(self.output_name, point)
                    self._preview_inputs.append((name, result['u'], result['df'], result['unit'], ''))
                except (ValueError, TypeError, ArithmeticError) as error:
                    self._preview_inputs.append((name, None, None, '', str(error)))
        self.preview_group.setVisible(bool(self._preview_inputs))
        self.preview_table.setRowCount(len(self._preview_inputs))
        height = self.preview_table.horizontalHeader().height() + min(5, len(self._preview_inputs)) * 32 + 4
        self.preview_table.setFixedHeight(height)
        self.probability.currentTextChanged.connect(self.update_preview)
        self.factor.textChanged.connect(self.update_preview)
        self.floor_df.toggled.connect(self.update_preview)
        update_fields()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr_ui('適用'))
        buttons.button(QDialogButtonBox.Cancel).setText(tr_ui('キャンセル'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def update_preview(self, *_):
        if not hasattr(self, 'preview_table'):
            return
        from src.utils.uncertainty_calculator import UncertaintyCalculator
        from src.utils.coverage import EA_TABLE
        method = self.method.currentData()
        for row, (name, uncertainty, df, unit, error) in enumerate(self._preview_inputs):
            factor = expanded = None
            used_df = df
            try:
                if error:
                    raise ValueError(error)
                if method == 'manual':
                    factor = float(self.factor.text())
                    if not math.isfinite(factor) or factor <= 0:
                        raise ValueError()
                    used_df = None
                else:
                    settings = {'method': method}
                    if method == 'student':
                        settings.update(probability=float(self.probability.currentText()) / 100,
                                        floor_df=self.floor_df.isChecked())
                    factor = UncertaintyCalculator(None).get_coverage_factor(df, settings)
                    if df is not None and math.isfinite(df) and df < 1e100:
                        if method == 'student' and self.floor_df.isChecked():
                            used_df = math.floor(df)
                        elif method == 'ea':
                            used_df = max(n for n in EA_TABLE if 0 < n <= math.floor(df))
                if factor is not None:
                    expanded = uncertainty * factor
            except (ValueError, TypeError, ArithmeticError):
                factor = expanded = None
            if used_df is None:
                df_text = '—'
            elif used_df >= 1e100:
                df_text = '∞'
            elif used_df == math.floor(used_df) and used_df < 1e9:
                df_text = str(int(used_df))
            else:
                df_text = f'{used_df:.8g}'
            expanded_text = '—' if expanded is None else format_expanded_uncertainty(expanded)
            if expanded is not None and unit:
                expanded_text += ' ' + unit
            cells = [name, df_text, '—' if factor is None else format_coverage_factor(factor, {'method': self.method.currentData()}), expanded_text]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if column:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if error:
                    item.setToolTip(error)
                self.preview_table.setItem(row, column, item)

    def accept(self):
        settings = {'method': self.method.currentData(), 'note': self.note.text().strip()}
        if settings['method'] == 'manual':
            settings['k'] = self.factor.text().strip()
        try:
            if settings['method'] == 'manual':
                if not self.probability.currentText().strip():
                    raise ValueError(tr_ui('包含確率を入力してください。'))
                settings['probability'] = float(self.probability.currentText())/100
            if settings['method'] == 'student':
                settings.update(probability=float(self.probability.currentText())/100, floor_df=self.floor_df.isChecked())
            elif settings['method'] in ('ea', 'table', 'legacy'):
                settings['probability'] = coverage_probability(settings)
            validate_coverage(settings)
        except (ValueError, TypeError) as error:
            QMessageBox.warning(self, tr_ui('包含係数を確認してください'), str(error))
            return
        self.settings = settings
        super().accept()
