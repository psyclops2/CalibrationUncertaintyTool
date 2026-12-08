"""Edit the project functions used in the model equation."""
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from src.utils.model_expression import split_equations, variable_names
from src.utils.model_functions import compile_model_functions
from src.utils.ui_translation import tr_ui


class ModelFunctionsDialog(QDialog):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle(tr_ui('モデル関数'))
        self.resize(810, 510)
        self.selected_row = -1
        self.entries = [dict(name=name, **fields) for name, fields in window.model_functions.items()]
        root = QVBoxLayout(self)
        panes = QHBoxLayout()
        root.addLayout(panes)
        sidebar = QVBoxLayout()
        panes.addLayout(sidebar)
        self.names = QListWidget()
        sidebar.addWidget(self.names)
        add_button = QPushButton(tr_ui('追加'))
        remove_button = QPushButton(tr_ui('削除'))
        sidebar.addWidget(add_button)
        sidebar.addWidget(remove_button)
        add_button.clicked.connect(self.add_function)
        remove_button.clicked.connect(self.remove_function)

        settings = QWidget()
        panes.addWidget(settings, 1)
        form = QFormLayout(settings)
        self.fields = {}
        for key, label in (
            ('name', '関数名'), ('argument', '引数名'), ('input_unit', '入力の単位'), ('output_unit', '出力の単位'),
            ('expression', '正換算式'), ('lower', '探索範囲の下限'), ('upper', '探索範囲の上限'),
            ('tolerance', '逆算の許容誤差'), ('source', '出典'),
        ):
            editor = QPlainTextEdit() if key == 'expression' else QLineEdit()
            if key == 'expression':
                editor.setPlaceholderText('x**2 if x < 1 else 2*x - 1')
            form.addRow(tr_ui(label), editor)
            self.fields[key] = editor
        hint = QLabel(tr_ui('探索範囲と許容誤差は入力の単位で指定します。逆算には単調で連続な区間を使います。'))
        hint.setWordWrap(True)
        root.addWidget(hint)
        self.error = QLabel()
        self.error.setWordWrap(True)
        root.addWidget(self.error)
        controls = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        controls.button(QDialogButtonBox.Save).setText(tr_ui('保存'))
        controls.button(QDialogButtonBox.Cancel).setText(tr_ui('キャンセル'))
        controls.accepted.connect(self.save)
        controls.rejected.connect(self.reject)
        root.addWidget(controls)
        self.names.addItems([item['name'] for item in self.entries])
        self.names.currentRowChanged.connect(self.select_function)
        self.names.setCurrentRow(0)
        if not self.entries:
            self.select_function(-1)

    def capture(self):
        if self.selected_row < 0:
            return
        entry = {key: (widget.toPlainText() if key == 'expression' else widget.text()).strip()
                 for key, widget in self.fields.items()}
        self.entries[self.selected_row] = entry
        self.names.item(self.selected_row).setText(entry['name'] or tr_ui('新しい関数'))

    def select_function(self, row):
        self.capture()
        self.selected_row = row
        entry = self.entries[row] if row >= 0 else {}
        for key, widget in self.fields.items():
            widget.setEnabled(row >= 0)
            setter = widget.setPlainText if key == 'expression' else widget.setText
            setter(entry.get(key, ''))

    def add_function(self):
        self.entries.append(dict(name='', argument='x', input_unit='1', output_unit='1', tolerance='0.001'))
        self.names.addItem(tr_ui('新しい関数'))
        self.names.setCurrentRow(len(self.entries) - 1)
        self.fields['name'].setFocus()

    def remove_function(self):
        if self.selected_row < 0:
            return
        row = self.selected_row
        self.selected_row = -1
        self.entries.pop(row)
        self.names.blockSignals(True)
        self.names.takeItem(row)
        selected = min(row, len(self.entries) - 1)
        self.names.setCurrentRow(selected)
        self.names.blockSignals(False)
        self.select_function(selected)

    def save(self):
        self.capture()
        definitions = {entry['name']: {key: value for key, value in entry.items() if key != 'name'}
                       for entry in self.entries}
        try:
            if len(definitions) != len(self.entries) or set(definitions).intersection(self.window.variables):
                raise ValueError(tr_ui('関数名は重複せず、量名とも異なる名前にしてください。'))
            compile_model_functions(definitions)
            for equation in split_equations(self.window.last_equation):
                if '=' in equation:
                    variable_names(equation.split('=', 1)[1], definitions)
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.definitions = definitions
        self.accept()
