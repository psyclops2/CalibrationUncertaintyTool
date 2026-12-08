from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                           QTextEdit, QGroupBox, QMessageBox, QLineEdit,
                           QListWidget, QListWidgetItem, QPushButton, QMenu)
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QFont, QTextCursor
import sympy as sp
import re
import traceback
import json
import os

from src.utils.equation_formatter import EquationFormatter
from src.tabs.base_tab import BaseTab
from src.utils.translation_keys import *
from src.utils.equation_handler import EquationHandler
from src.utils.model_expression import variable_names, split_equations, FUNCTIONS, CONSTANTS
from src.utils.equation_normalizer import normalize_equation_text, normalize_variable_name
from src.utils.app_logger import log_debug, log_error
from src.utils.quantity_notation import GREEK, IDENTIFIER, format_names_in_text
from src.utils.ui_translation import tr_ui

FUNCTION_INSERTIONS = {
    'sin': ('sin(x)','正弦'), 'cos': ('cos(x)','余弦'), 'tan': ('tan(x)','正接'),
    'asin': ('asin(x)','逆正弦'), 'acos': ('acos(x)','逆余弦'), 'atan': ('atan(x)','逆正接'),
    'atan2': ('atan2(y, x)','2引数の逆正接'),
    'sinh': ('sinh(x)','双曲線正弦'), 'cosh': ('cosh(x)','双曲線余弦'), 'tanh': ('tanh(x)','双曲線正接'),
    'exp': ('exp(x)','指数関数'), 'log': ('log(x)','自然対数'), 'ln': ('ln(x)','自然対数'),
    'sqrt': ('sqrt(x)','平方根'), 'abs': ('abs(x)','絶対値'), 'Abs': ('Abs(x)','絶対値'),
}

class DraggableListWidget(QListWidget):
    order_changed = Signal(list)  # 並び順変更時に新しい順序を通知するシグナル
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragDropMode(QListWidget.InternalMove)
        self.setSelectionMode(QListWidget.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.MoveAction)
        
    def dropEvent(self, event):
        super().dropEvent(event)
        # 新しい並び順を取得してシグナルを発行
        new_order = [self.item(i).text() for i in range(self.count())]
        self.order_changed.emit(new_order)

class ModelEquationTab(BaseTab):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.variable_order_file = os.path.join("data", "variable_order.json")

        self.setup_ui()

    def retranslate_ui(self):
        """UIテキストを現在の言語設定で更新する"""
        log_debug(f"[DEBUG] Retranslating UI for context: {self.metaObject().className()}")
        self.equation_group.setTitle(self.tr(MODEL_EQUATION_INPUT))
        self.variable_group.setTitle(self.tr(VARIABLE_LIST_DRAG_DROP))
        self.display_group.setTitle(self.tr(HTML_DISPLAY))
        self.insert_greek_button.setText(tr_ui('文字を挿入'))
        self.insert_function_button.setText(tr_ui('数式を挿入'))
        self.model_functions_button.setText(tr_ui('関数を定義…'))
        for key,source in (('lower','小文字'),('upper','大文字'),('variant','異体字')):
            self.letter_menus[key].setTitle(tr_ui(source))
        for name,(template,description) in FUNCTION_INSERTIONS.items():
            self.function_actions[name].setText(template+' — '+tr_ui(description))
        self.pi_action.setText('pi — '+tr_ui('円周率'))
        self.inverse_action.setText('inverse(f, y) — '+tr_ui('登録した関数を逆算'))
        self.registered_functions_menu.setTitle(tr_ui('モデル関数'))
        
    def setup_ui(self):
        """メインウィンドウのUIを構築する"""

        layout = QVBoxLayout()
        
        # モデル方程式入力エリア
        self.equation_group = QGroupBox(self.tr(MODEL_EQUATION_INPUT))
        equation_layout = QVBoxLayout()
        
        self.equation_input = QTextEdit()
        self.equation_input.setAcceptRichText(False)
        self.equation_input.setFont(QFont('Consolas',11))
        self.equation_input.setMaximumHeight(300)
        self.equation_input.focusOutEvent = self._on_equation_focus_lost
        equation_layout.addWidget(self.equation_input)

        notation_row = QHBoxLayout()
        self.insert_greek_button = QPushButton(tr_ui('文字を挿入'))
        greek_menu = QMenu(self.insert_greek_button)
        greek_menu.setFont(QFont('Consolas',11))
        self.letter_menus = {key:greek_menu.addMenu(tr_ui(label)) for key,label in (
            ('lower','小文字'),('upper','大文字'),('variant','異体字'))}
        self.greek_actions = {}
        for name,char in GREEK.items():
            group = 'variant' if name.endswith('1') else 'upper' if name[0].isupper() else 'lower'
            action = self.letter_menus[group].addAction(f'{char}  \\{name}\\')
            action.triggered.connect(lambda checked=False,code=name:self._insert_greek(code))
            self.greek_actions[name] = action
        self.insert_greek_button.setMenu(greek_menu)
        notation_row.addWidget(self.insert_greek_button)
        self.insert_function_button = QPushButton(tr_ui('数式を挿入'))
        function_menu = QMenu(self.insert_function_button)
        self.function_actions = {}
        for name,(template,description) in FUNCTION_INSERTIONS.items():
            action = function_menu.addAction(template+' — '+tr_ui(description))
            action.triggered.connect(lambda checked=False,text=template:self._insert_function(text))
            self.function_actions[name] = action
        function_menu.addSeparator()
        self.pi_action = function_menu.addAction('pi — '+tr_ui('円周率'))
        self.pi_action.triggered.connect(lambda:self._insert_function('pi'))
        self.inverse_action = function_menu.addAction('inverse(f, y) — '+tr_ui('登録した関数を逆算'))
        self.inverse_action.triggered.connect(lambda: self._insert_function('inverse(f, y)'))
        self.registered_functions_menu = function_menu.addMenu(tr_ui('モデル関数'))
        function_menu.aboutToShow.connect(self.refresh_model_function_menu)
        self.insert_function_button.setMenu(function_menu)
        notation_row.addWidget(self.insert_function_button)
        self.model_functions_button = QPushButton(tr_ui('関数を定義…'))
        self.model_functions_button.clicked.connect(self.edit_model_functions)
        notation_row.addWidget(self.model_functions_button)
        notation_row.addStretch()
        equation_layout.addLayout(notation_row)
        
        self.equation_status = QLabel("")
        equation_layout.addWidget(self.equation_status)
        
        self.equation_group.setLayout(equation_layout)
        layout.addWidget(self.equation_group)
        
        # 変数リスト表示エリア
        self.variable_group = QGroupBox(self.tr(VARIABLE_LIST_DRAG_DROP))
        variable_layout = QVBoxLayout()
        
        self.variable_list = DraggableListWidget(self)
        self.variable_list.order_changed.connect(self.on_variable_order_changed)
        variable_layout.addWidget(self.variable_list)
        
        self.variable_group.setLayout(variable_layout)
        layout.addWidget(self.variable_group)
        
        # HTML表示エリア
        self.display_group = QGroupBox(self.tr(HTML_DISPLAY))
        display_layout = QVBoxLayout()
        
        self.html_display = QTextEdit()
        self.html_display.setReadOnly(True)
        self.html_display.setMaximumHeight(200)
        display_layout.addWidget(self.html_display)
        
        self.display_group.setLayout(display_layout)
        layout.addWidget(self.display_group)
        
        self.setLayout(layout)

    def refresh_model_function_menu(self):
        menu = self.registered_functions_menu
        menu.clear()
        for name, definition in self.parent.model_functions.items():
            direct = f"{name}({definition['argument']})"
            reverse = f'inverse({name}, y)'
            menu.addAction(direct, lambda text=direct: self._insert_function(text))
            menu.addAction(reverse, lambda text=reverse: self._insert_function(text, after=', '))
        menu.setEnabled(bool(self.parent.model_functions))

    def edit_model_functions(self):
        from src.dialogs.model_functions_dialog import ModelFunctionsDialog

        dialog = ModelFunctionsDialog(self.parent, self)
        if dialog.exec():
            self.parent.model_functions = dialog.definitions
            self.parent.calculation_results.clear()
            self.on_equation_changed()
            tab = self.parent.uncertainty_calculation_tab
            tab.on_result_changed(tab.result_combo.currentText())
            self.parent.monte_carlo_tab._invalidate_results(clear_display=True)
            self.parent.unit_validation_tab.refresh()


    def on_variable_order_changed(self, new_order):
        """Handle variable order changes."""
        try:
            if not hasattr(self.parent, 'variables'):
                return

            input_vars = []
            result_vars = []
            for var in new_order:
                if var in self.parent.result_variables:
                    result_vars.append(var)
                else:
                    input_vars.append(var)

            self.parent.variables = result_vars + input_vars
            if hasattr(self.parent, 'variables_tab'):
                self.parent.variables_tab.update_variable_list(
                    self.parent.variables,
                    self.parent.result_variables
                )
        except Exception as e:
            log_error(f"変数の並び順更新エラー: {str(e)}", details=traceback.format_exc())
            QMessageBox.warning(self, self.tr(MESSAGE_ERROR), f"{self.tr('VARIABLE_ORDER_UPDATE_FAILED')}: {str(e)}")

    def save_variable_order(self):
        """Save variable order to JSON."""
        try:
            if not hasattr(self.parent, 'variables'):
                return

            os.makedirs(os.path.dirname(self.variable_order_file), exist_ok=True)
            with open(self.variable_order_file, 'w', encoding='utf-8') as f:
                json.dump({
                    'variables': self.parent.variables,
                    'result_variables': self.parent.result_variables
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            log_error(f"変数の並び順保存エラー: {str(e)}", details=traceback.format_exc())
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), f"{self.tr('VARIABLE_ORDER_SAVE_FAILED')}: {str(e)}")
            
    def load_variable_order(self):
        """変数の並び順をJSONファイルから読み込む"""
        try:
            if not os.path.exists(self.variable_order_file):
                return
                
            with open(self.variable_order_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                
            if not hasattr(self.parent, 'variables'):
                return
                
            # 保存済みの並び順を適用
            self.parent.variables = data.get('variables', self.parent.variables)
            self.parent.result_variables = data.get('result_variables', self.parent.result_variables)
            
            # Variables タブを更新
            if hasattr(self.parent, 'variables_tab'):
                self.parent.variables_tab.update_variable_list(
                    self.parent.variables,
                    self.parent.result_variables
                )
            
            # このタブの変数一覧を更新
            self.update_variable_list()
            

            
        except Exception as e:
            log_error(f"変数の並び順読込エラー: {str(e)}", details=traceback.format_exc())
            QMessageBox.critical(self, self.tr(MESSAGE_ERROR), f"{self.tr('VARIABLE_ORDER_LOAD_FAILED')}: {str(e)}")
            
    def update_variable_list(self):
        """変数リストを更新する"""
        try:
            self.variable_list.clear()
            
            if hasattr(self.parent, 'variables'):
                for var in self.parent.variables:
                    item = QListWidgetItem(var)
                    self.variable_list.addItem(item)
                    

        except Exception as e:
            log_error(f"変数リスト更新エラー: {str(e)}", details=traceback.format_exc())
            
    def _on_equation_focus_lost(self, event):
        """Handle focus out on equation input (internal)."""
        QTextEdit.focusOutEvent(self.equation_input, event)
        
        # 現在の方程式を取得
        current_equation = self.equation_input.toPlainText().strip() 
        
        # 変更がない場合は何もしない
        if current_equation == self.parent.last_equation:
            return

        try:
            applied = self.check_equation_changes(current_equation)
            if not applied:
                self.update_html_display(self.parent.last_equation)
                return

            # 偏微分タブを更新
            if hasattr(self.parent, 'partial_derivative_tab'):
                self.parent.partial_derivative_tab.update_equation_display()

            # レポートタブを更新
            if hasattr(self.parent, 'report_tab'):
                self.parent.report_tab.update_report_if_current()

            # 不確かさ計算タブを更新
            if hasattr(self.parent, 'uncertainty_calculation_tab'):
                self.parent.uncertainty_calculation_tab.update_result_combo()
                self.parent.uncertainty_calculation_tab.update_value_combo()
                
        except Exception as e:
            log_error(f"方程式処理エラー: {str(e)}", details=traceback.format_exc())
            self.equation_status.setText(f"エラー: {str(e)}")
        
        # HTML表示を必ず更新
        self.update_html_display(self.parent.last_equation)
        
    def on_equation_focus_lost(self, event):
        """Handle focus out on equation input."""
        self._on_equation_focus_lost(event)
        
    def check_equation_changes(self, equation):
        """方程式変更を確認し、変数の追加・削除を反映する"""
        try:
            log_debug(f"\n{'#'*80}")
            log_debug(f"#" + " " * 30 + "方程式変更チェック" + " " * 30 + "#")
            log_debug(f"{'#'*80}")
            log_debug(f"入力された方程式: '{equation}'")
            
            # 方程式を正規化
            normalized_equation = normalize_equation_text(equation)
            equations = split_equations(normalized_equation)
            new_vars = set()  # 入力変数
            result_vars = set()  # 計算結果変数
            
            # まず左辺の変数を計算結果変数として収集

            for eq in equations:
                if '=' not in eq:
                    continue
                left_side = self._normalize_variable_name(eq.split('=', 1)[0])
                if (not re.fullmatch(IDENTIFIER,left_side) or left_side in FUNCTIONS or left_side in CONSTANTS
                        or left_side in getattr(self.parent, 'model_functions', {})):
                    raise ValueError('左辺には量名を1つ入力してください。^は量名ではなく、右辺のべき乗に使います。')
                result_vars.add(left_side)
                log_debug(f"  - 左辺から検出: {left_side}")
            

            
            # 右辺から入力変数を抽出

            for eq in equations:
                if '=' not in eq:
                    continue
                    
                left_side, right_side = eq.split('=', 1)
                left_side = self._normalize_variable_name(left_side)
                right_side = right_side.strip()
                log_debug(f"  方程式解析: {left_side} = {right_side}")
                
                for term in variable_names(right_side, getattr(self.parent, 'model_functions', {})):
                    if term not in result_vars:
                        new_vars.add(term)

            # 変数の追加・削除を計算
            all_vars = new_vars | result_vars
            current_vars = {self._normalize_variable_name(var) for var in self.parent.variables}
            added_vars = all_vars - current_vars
            removed_vars = current_vars - all_vars
            


            
            # 削除がある場合は確認ダイアログを表示
            if removed_vars:

                msg = QMessageBox()
                msg.setIcon(QMessageBox.Question)
                msg.setWindowTitle("変数の変更確認")

                message = "モデル式の変更により、以下の変数の変更が必要です:\n\n"

                if added_vars:
                    added_inputs = added_vars & new_vars
                    added_results = added_vars & result_vars
                    if added_inputs:
                        message += f"追加される入力変数: {', '.join(sorted(added_inputs))}\n"
                    if added_results:
                        message += f"追加される計算結果: {', '.join(sorted(added_results))}\n"

                message += f"削除される変数: {', '.join(sorted(removed_vars))}\n"
                message += "\nこの変更を適用しますか？"

                msg.setText(message)
                msg.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
                msg.setDefaultButton(QMessageBox.No)
                
                log_debug("確認メッセージ:")
                log_debug(message)
                
                if msg.exec_() == QMessageBox.Yes:

                    
                    # 現在の変数順を取得
                    current_order = self.parent.variables.copy()
                    
                    # 削除対象を現在の順序から取り除く
                    current_order = [
                        var for var in current_order
                        if self._normalize_variable_name(var) not in removed_vars
                    ]
                    
                    # 追加変数は現在の順序の末尾に追加
                    existing_normalized = {self._normalize_variable_name(var) for var in current_order}
                    for var in added_vars:
                        if var not in existing_normalized:
                            current_order.append(var)
                    
                    # 変更内容を反映
                    input_vars = [var for var in current_order if var in new_vars]
                    result_var_list = [var for var in current_order if var in result_vars]
                    
                    # 計算結果変数を先頭、入力変数を後方に配置
                    self.parent.variables = result_var_list + input_vars
                    self.parent.result_variables = result_var_list
                    
        

                    
                    # 新しい変数の保存領域を初期化
                    for var in added_vars:
                        self.parent.ensure_variable_initialized(var, is_result=var in result_vars)

                    
                    # 削除された変数のデータを破棄
                    for var in list(self.parent.variable_values):
                        if self._normalize_variable_name(var) in removed_vars:
                            refs = getattr(self.parent, 'value_references', None)
                            if refs:
                                refs['variables'].pop(var, None)
                            del self.parent.variable_values[var]

                    
                    # 必要なら親側の変数検出処理も再実行
                    if hasattr(self.parent, 'detect_variables'):

                        self.parent.detect_variables()
                    
                    # Variables タブの一覧を更新
                    if hasattr(self.parent, 'variables_tab'):

                        self.parent.variables_tab.update_variable_list(
                            self.parent.variables, 
                            self.parent.result_variables
                        )
                    
                    # このタブの変数一覧を更新
                    self.update_variable_list()
                    
                    # 最終的に適用した方程式を保存
                    self.parent.last_equation = equation

                    
                else:
                    # キャンセル時は元の方程式に戻す
                    self.equation_input.setText(self.parent.last_equation)
                    return False
            else:
                if added_vars:
                    # 現在の変数順を取得
                    current_order = self.parent.variables.copy()
                    
                    # 追加変数は現在の順序の末尾に追加
                    existing_normalized = {self._normalize_variable_name(var) for var in current_order}
                    for var in added_vars:
                        if var not in existing_normalized:
                            current_order.append(var)
                    
                    # 変更内容を反映
                    input_vars = [var for var in current_order if var in new_vars]
                    result_var_list = [var for var in current_order if var in result_vars]
                    
                    # 計算結果変数を先頭、入力変数を後方に配置
                    self.parent.variables = result_var_list + input_vars
                    self.parent.result_variables = result_var_list
                    
                    # 新しい変数の保存領域を初期化
                    for var in added_vars:
                        self.parent.ensure_variable_initialized(var, is_result=var in result_vars)
                    
                    # 必要なら親側の変数検出処理も再実行
                    if hasattr(self.parent, 'detect_variables'):
                        self.parent.detect_variables()
                    
                    # Variables タブの一覧を更新
                    if hasattr(self.parent, 'variables_tab'):
                        self.parent.variables_tab.update_variable_list(
                            self.parent.variables, 
                            self.parent.result_variables
                        )
                    
                    # このタブの変数一覧を更新
                    self.update_variable_list()
                
                # 変数追加だけなら方程式だけ保存
                self.parent.last_equation = equation

            
            log_debug(f"\n{'#'*80}")
            log_debug(f"#" + " " * 30 + "方程式変更チェック完了" + " " * 30 + "#")
            log_debug(f"{'#'*80}\n")
            return True
            
        except Exception as e:
            self.parent.log_error(
                f"方程式変更チェックエラー: {str(e)}",
                "方程式チェックエラー",
                details=traceback.format_exc(),
            )
            self.equation_status.setText(str(e))
            return False
            
    def resolve_equation(self, target_var, equations):
        """
        連立した方程式を展開して、指定した結果変数の式を解決する。
        
        Args:
            target_var (str): 対象の結果変数。例: 'W'
            equations (list): 方程式文字列のリスト。例: ['W = V * I', 'V = V_MEAS + V_CAL']
            
        Returns:
            str: 展開済みの式。例: 'W = (V_MEAS + V_CAL) * (I_MEAS + I_CAL)'
        """
        try:
            # 左辺をキー、右辺を値とする辞書へ変換
            eq_dict = {}
            for eq in equations:
                if '=' not in eq:
                    continue
                left, right = eq.split('=', 1)
                eq_dict[left.strip()] = right.strip()
            
            # 対象変数の式を取得
            if target_var not in eq_dict:
                return None
            
            # 右辺を再帰的に展開
            def expand_expression(expr):
                # 文字列を演算子単位で分解
                terms = []
                current_term = ''
                i = 0
                while i < len(expr):
                    char = expr[i]
                    if char in '+-*/^()':
                        if current_term:
                            terms.append(current_term.strip())
                            current_term = ''
                        terms.append(char)
                    else:
                        current_term += char
                    i += 1
                if current_term:
                    terms.append(current_term.strip())
                
                # 各項を再帰的に展開
                expanded_terms = []
                for term in terms:
                    if term in '+-*/^()':
                        expanded_terms.append(term)
                    else:
                        # 他の式で定義されていればさらに展開
                        if term in eq_dict:
                            expanded_terms.append(f"({expand_expression(eq_dict[term])})")
                        else:
                            expanded_terms.append(term)
                
                return ''.join(expanded_terms)
            
            # 対象変数の右辺を展開
            expanded_right = expand_expression(eq_dict[target_var])
            return f"{target_var} = {expanded_right}"
            
        except Exception as e:
            log_error(f"式展開エラー: {str(e)}", details=traceback.format_exc())
            return None

    def update_html_display(self, equation):
        """方程式をHTML形式で表示する"""
        try:
            if not equation:
                self.html_display.clear()
                return

            formatted = EquationFormatter(self.parent).format_equation(equation)
            html = f'<div style="font-size: 16px;">{formatted}</div>'
            
            self.html_display.setHtml(html)

        except Exception as e:
            log_error(f"HTML表示更新エラー: {str(e)}", details=traceback.format_exc())

    def _insert_greek(self, code):
        self.equation_input.insertPlainText('\\'+code+'\\')
        self.equation_input.setFocus()

    def _insert_function(self, text, *, after='('):
        cursor = self.equation_input.textCursor()
        start = cursor.selectionStart()
        cursor.insertText(text)
        if after in text:
            offset = text.index(after) + len(after)
            start += offset
            end = start + len(text[offset:].split(')')[0])
            cursor.setPosition(start)
            cursor.setPosition(end,QTextCursor.KeepAnchor)
        self.equation_input.setTextCursor(cursor)
        self.equation_input.setFocus()

    @staticmethod
    def _format_subscripts(text):
        """Convert V_ref_stability to V<sub>ref_stability</sub>."""
        return format_names_in_text(text)

    def detect_variables(self, equation):
        """モデル式から変数を抽出する"""
        try:
            # 現在の変数リストをクリア
            self.variables.clear()
            
            # 方程式を正規化
            normalized_equation = normalize_equation_text(equation)
            equations = split_equations(normalized_equation)
            
            # 左辺の変数を計算結果変数として集める
            result_variables = set()
            
            # 左辺の変数を収集
            for eq in equations:
                if '=' not in eq:
                    continue
                left_side = self._normalize_variable_name(eq.split('=', 1)[0])
                result_variables.add(left_side)
            

            
            # 右辺から入力変数を抽出
            for eq in equations:
                if '=' not in eq:
                    continue
                    
                left_side, right_side = eq.split('=', 1)
                left_side = self._normalize_variable_name(left_side)
                right_side = right_side.strip()

                
                # 正規表現で変数名候補を検出
                detected_vars = variable_names(right_side, getattr(self.parent, 'model_functions', {}))

                
                # 結果変数以外だけを入力変数として追加
                for var in detected_vars:
                    normalized_var = self._normalize_variable_name(var)
                    if normalized_var and normalized_var not in result_variables:
                        self.variables.append(normalized_var)
            
            # 重複を除去
            self.variables = list(dict.fromkeys(self.variables))

            
        except Exception as e:

            raise 

    def _normalize_variable_name(self, name):
        """前後の空白を除去し、変数名を正規化する"""
        return normalize_variable_name(name)

    def set_equation(self, equation):
        """Set equation text."""
        try:
            normalized_equation = equation or ""
            self.equation_input.setText(normalized_equation)
            self.update_html_display(normalized_equation)
            self.update_variable_list()
        except Exception as e:
            self.parent.log_error(
                f"方程式設定エラー: {str(e)}",
                "方程式設定エラー",
                details=traceback.format_exc(),
            )

    def on_equation_changed(self):
        """Handle equation text changes."""
        try:
            equation = self.equation_input.toPlainText().strip()
            self.update_html_display(equation)
            self.detect_variables(equation)

            if hasattr(self.parent, 'partial_derivative_tab'):
                self.parent.partial_derivative_tab.update_equation_display()
            if hasattr(self.parent, 'report_tab'):
                self.parent.report_tab.update_report_if_current()
            if hasattr(self.parent, 'uncertainty_calculation_tab'):
                self.parent.uncertainty_calculation_tab.update_result_combo()
                self.parent.uncertainty_calculation_tab.update_value_combo()
        except Exception as e:
            log_error(f"方程式変更処理エラー: {str(e)}", details=traceback.format_exc())

    def parse_equation(self, equation):
        import re
        normalized_equation = normalize_equation_text(equation)
        equations = split_equations(normalized_equation)
        result_vars = []
        input_vars = set()
        for eq in equations:
            if '=' not in eq:
                continue
            left, right = eq.split('=', 1)
            left = self._normalize_variable_name(left)
            right = right.strip()
            result_vars.append(left)
            for var in variable_names(right, getattr(self.parent, 'model_functions', {})):
                normalized_var = self._normalize_variable_name(var)
                if normalized_var and normalized_var != left:
                    input_vars.add(normalized_var)
        if hasattr(self.parent, 'result_variables'):
            self.parent.result_variables = result_vars
        if hasattr(self.parent, 'input_variables'):
            self.parent.input_variables = list(input_vars)
        variables = result_vars + [v for v in input_vars if v not in result_vars]
        if hasattr(self.parent, 'variables'):
            self.parent.variables = variables
        self._ensure_variable_values_initialized()
        return variables

    def _ensure_variable_values_initialized(self):
        """検出済みの変数に対応する variable_values を初期化する"""
        if not hasattr(self.parent, 'ensure_variable_initialized'):
            return

        for var in getattr(self.parent, 'result_variables', []):
            self.parent.ensure_variable_initialized(var, is_result=True)

        for var in getattr(self.parent, 'variables', []):
            if var not in getattr(self.parent, 'result_variables', []):
                self.parent.ensure_variable_initialized(var)
