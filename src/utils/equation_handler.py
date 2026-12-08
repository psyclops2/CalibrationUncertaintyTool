import sympy as sp
import traceback
from functools import lru_cache
import re
from decimal import Decimal, InvalidOperation
from .equation_normalizer import normalize_equation_text, normalize_variable_name
from .quantity_notation import IDENTIFIER
from .config_loader import ConfigLoader
from .app_logger import log_error
from .model_expression import parse_expression, variable_names, split_equations

@lru_cache(maxsize=128)
def _parse_equation(rhs, variables, definitions=()):
    symbols = {name: sp.Symbol(name, real=True) for name in variables}
    return symbols, parse_expression(rhs, symbols, {name: dict(fields) for name, fields in definitions})


@lru_cache(maxsize=512)
def _differentiate(expression, symbol):
    return sp.diff(expression, symbol)


@lru_cache(maxsize=512)
def _sympy_float(text, precision):
    return sp.Float(text, precision)


class EquationHandler:
    def __init__(self, main_window):
        self.main_window = main_window

    def get_target_equation(self, result_var):
        """選択された計算結果変数の式を返す。"""
        try:
            equation = getattr(self.main_window, "last_equation", "")
            if not equation and hasattr(self.main_window, "model_equation_tab"):
                equation = self.main_window.model_equation_tab.equation_input.toPlainText().strip()
                if equation:
                    self.main_window.last_equation = equation

            if not equation:
                return None

            normalized_equation = normalize_equation_text(equation)
            normalized_result_var = normalize_variable_name(result_var)
            equations = self._split_equations(normalized_equation)

            resolved_equation = self.resolve_equation(normalized_result_var, equations)
            if resolved_equation:
                return resolved_equation

            for eq in equations:
                if "=" not in eq:
                    continue
                left_side = normalize_variable_name(eq.split("=", 1)[0])
                if left_side == normalized_result_var:
                    return eq
            return None
        except ValueError:
            raise
        except Exception as e:
            log_error(f"式取得エラー: {str(e)}", details=traceback.format_exc())
            return None

    def _split_equations(self, text):
        """Split equation text by comma/newline/semicolon."""
        return split_equations(text)

    def _extract_rhs_expression(self, expression_text):
        """Extract a safe RHS expression for sympy parsing."""
        normalized = normalize_equation_text(expression_text or "").replace("^", "**").strip()
        if not normalized:
            return ""

        if "=" in normalized:
            if re.match(r"^\s*"+IDENTIFIER+r"\s*=", normalized):
                normalized = normalized.split("=", 1)[1].strip()
            else:
                normalized = normalized.split("=", 1)[0].strip()
                normalized = re.sub(
                    r"\s+"+IDENTIFIER+r"\s*$",
                    "",
                    normalized,
                ).strip()

        parts = self._split_equations(normalized)
        return parts[0] if parts else normalized


    def resolve_equation(self, target_var, equations):
        """Expand intermediate results into shared original input variables."""
        definitions = {}
        for equation in equations:
            if '=' not in equation:
                continue
            left, right = equation.split('=', 1)
            name = normalize_variable_name(left)
            if name in definitions:
                raise ValueError(f'結果の定義が重複しています: {name}')
            definitions[name] = right.strip()
        target_var = normalize_variable_name(target_var)
        if target_var not in definitions:
            return None
        cache = {}
        token = re.compile(IDENTIFIER)

        def expand(name, stack):
            if name in stack:
                raise ValueError('段階計算が循環しています: ' + ' → '.join(stack + [name]))
            if name in cache:
                return cache[name]
            rhs = definitions[name]
            if self.model_functions:
                self.parse_rhs(rhs, variable_names(rhs, self.model_functions), name)

            def substitute(match):
                word = match.group(0)
                # Do not interpret the exponent of a numeric literal as a variable.
                if match.start() and rhs[match.start()-1] in '0123456789.':
                    return word
                if word in definitions:
                    return '(' + expand(word, stack + [name]) + ')'
                return word
            cache[name] = token.sub(substitute, rhs)
            return cache[name]

        return f'{target_var} = {expand(target_var, [])}'

    def _substitute_central_values(self, expression, symbols, variables, value_handler):
        precision = None
        for var in variables:
            central_value = value_handler.get_central_value(var)
            if central_value == '':
                continue
            try:
                decimal_value = Decimal(central_value)
            except (InvalidOperation, TypeError, ValueError):
                return None
            if precision is None:
                precision = ConfigLoader.read_cached().get_precision()
            sympy_value = _sympy_float(str(decimal_value), precision)
            # Keep sequential substitution so intermediate rounding follows model order.
            expression = expression.xreplace({symbols[var]: sympy_value})
        return expression

    def get_variables_from_equation(self, equation):
        return variable_names(self._extract_rhs_expression(equation), self.model_functions)

    @property
    def model_functions(self):
        return getattr(self.main_window, 'model_functions', {})

    def parse_rhs(self, rhs, variables, result_name=None):
        definitions = tuple((name, tuple(sorted(fields.items())))
                            for name, fields in sorted(self.model_functions.items()))
        symbols, expression = _parse_equation(rhs, tuple(variables), definitions)
        if definitions:
            from .model_functions import check_model_function_units
            infos = getattr(self.main_window, 'variable_values', {})
            units = {name: infos.get(name, {}).get('unit', '') for name in variables}
            check_model_function_units(expression, units, infos.get(result_name, {}).get('unit', ''))
        return symbols, expression

    def calculate_sensitivity(self, equation, target_var, variables, value_handler):
        """感度係数を計算する。"""
        try:
            expr_str = self._extract_rhs_expression(equation)
            if not expr_str:
                return ''
            symbols, expr = self.parse_rhs(expr_str, variables, equation.partition('=')[0].strip())
            derivative = _differentiate(expr, symbols[target_var])
            result = self._substitute_central_values(derivative, symbols, variables, value_handler)
            return '' if result is None else result

        except Exception as e:
            log_error(f"諢溷ｺｦ菫よ焚險育ｮ励お繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            raise ValueError(f'感度係数を計算できません: {e}') from e

    def calculate_result_central_value(self, equation, variables, value_handler):
        """計算結果変数の中心値を計算する。"""
        try:
            expr_str = self._extract_rhs_expression(equation)
            if not expr_str:
                return ''
            symbols, expr = self.parse_rhs(expr_str, variables, equation.partition('=')[0].strip())
            expr = self._substitute_central_values(expr, symbols, variables, value_handler)
            if expr is None:
                return ''
            try:
                return expr.evalf()
            except (TypeError, ValueError):
                return ''
        except Exception as e:
            log_error(f"荳ｭ螟ｮ蛟､險育ｮ励お繝ｩ繝ｼ: {str(e)}", details=traceback.format_exc())
            raise ValueError(f'中心値を計算できません: {e}') from e
