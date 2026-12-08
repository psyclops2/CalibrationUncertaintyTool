"""Project-defined numerical functions shared by model evaluation and sampling."""
from dataclasses import dataclass
from functools import lru_cache
import keyword
import math
import re

import numpy as np
import sympy as sp

from .quantity_notation import IDENTIFIER
from .unit_parser import parse_unit_expression


@dataclass(frozen=True)
class FunctionDefinition:
    name: str
    argument: str
    expression: str
    input_unit: str
    output_unit: str
    lower: str
    upper: str
    tolerance: str
    source: str = ''


def compile_model_functions(definitions):
    if not isinstance(definitions, dict):
        raise ValueError('モデル関数の設定はオブジェクトで指定してください。')
    functions = {}
    for name, fields in definitions.items():
        if not isinstance(fields, dict) or any(not isinstance(value, str) for value in fields.values()):
            raise ValueError(f'{name}: モデル関数の各設定には文字列を指定してください。')
        try:
            functions[name] = _compile(FunctionDefinition(name, **fields))
        except (ArithmeticError, TypeError, ValueError) as error:
            raise ValueError(f'{name}: {error}') from error
    return functions


class ModelFunctionCall(sp.Function):
    nargs = 1
    is_real = True

    @classmethod
    def eval(cls, value):
        if value.is_number:
            result = cls._imp_(float(value))
            if not math.isfinite(result):
                raise ValueError(f'{cls.display_name}: 値が関数の有効範囲外です。')
            return sp.Float(result)
        return None

    def _eval_evalf(self, prec):
        if self.args[0].is_number:
            return self.func.eval(self.args[0])
        return self

    def _sympystr(self, printer):
        arg = printer.doprint(self.args[0])
        name = self.func.display_name
        return f'inverse({name}, {arg})' if self.func.reversed else f'{name}({arg})'


def check_model_function_units(expression, units, result_unit=''):
    def canonical(unit):
        return (unit.strip().replace('℃', 'degC').replace('°C', 'degC')
                .replace('Ω', 'ohm').replace('µ', 'u').replace('μ', 'u'))

    for call in expression.atoms(ModelFunctionCall):
        argument = call.args[0]
        unit = units.get(str(argument), '') if argument.is_Symbol else (
            argument.func.output_unit if isinstance(argument, ModelFunctionCall) else '')
        if unit and canonical(unit) != canonical(call.func.input_unit):
            raise ValueError(f'{call.func.display_name}: 引数の数値単位は {call.func.input_unit} を指定してください。')
    if (result_unit and isinstance(expression, ModelFunctionCall)
            and canonical(result_unit) != canonical(expression.func.output_unit)):
        raise ValueError(f'{expression.func.display_name}: 結果の数値単位は {expression.func.output_unit} を指定してください。')


@lru_cache(maxsize=128)
def _compile(definition):
    from .model_expression import CONSTANTS, FUNCTIONS, parse_expression

    for name in (definition.name, definition.argument):
        if (not re.fullmatch(IDENTIFIER, name) or keyword.iskeyword(name)
                or name in (*CONSTANTS, *FUNCTIONS, 'inverse')):
            raise ValueError(f'無効な関数名または引数名: {name}')
    for unit in (definition.input_unit, definition.output_unit):
        if not unit.strip():
            raise ValueError('入出力の単位を指定してください。無次元量には 1 を指定します。')
        parse_unit_expression(unit)
    lower, upper, tolerance = map(float, (definition.lower, definition.upper, definition.tolerance))
    if not all(map(math.isfinite, (lower, upper, tolerance, upper - lower))) or not lower < upper:
        raise ValueError('有効範囲の下限と上限に有限の値を指定してください。')
    if tolerance <= 0 or tolerance < max(math.ulp(lower), math.ulp(upper)):
        raise ValueError('逆算の許容誤差に、計算精度で表現できる正の値を指定してください。')
    argument = sp.Symbol(definition.argument, real=True)
    expression = parse_expression(definition.expression, {definition.argument: argument}, allow_piecewise=True)
    if expression.free_symbols - {argument}:
        raise ValueError('定義式で使える量は引数だけです。係数は数値で指定してください。')
    evaluate = sp.lambdify(argument, expression, modules='numpy', dummify=True)

    def function(values):
        with np.errstate(all='ignore'):
            result = np.asarray(evaluate(values))
        if np.iscomplexobj(result):
            return np.where(result.imag == 0, result.real, np.nan)
        return result.astype(float)

    samples = function(np.linspace(lower, upper, 257))
    if samples.shape != (257,) or not np.all(np.isfinite(samples)):
        raise ValueError('有効範囲内の全確認点で有限の実数を返す式を指定してください。')
    output_span = abs(float(samples[-1]) - float(samples[0]))
    if not math.isfinite(output_span):
        raise ValueError('有効範囲での出力の変化幅が計算精度を超えています。')
    differences = np.diff(samples)
    increasing = bool(samples[-1] > samples[0])
    if not (np.all(differences > 0) if increasing else np.all(differences < 0)):
        raise ValueError('逆算する関数には単調な範囲を指定してください。')
    for branch in expression.atoms(sp.Piecewise):
        for _, condition in branch.args:
            if condition == sp.true:
                continue
            if condition.lhs == argument and condition.rhs.is_number:
                breakpoint = float(condition.rhs)
            elif condition.rhs == argument and condition.lhs.is_number:
                breakpoint = float(condition.lhs)
            else:
                raise ValueError('分岐条件には、引数と数値の比較を使ってください。')
            if lower < breakpoint < upper:
                adjacent = function(np.nextafter(breakpoint, [-np.inf, np.inf]))
                if (not np.all(np.isfinite(adjacent))
                        or abs(adjacent[1] - adjacent[0]) > output_span * 1e-9):
                    raise ValueError('逆算の有効範囲では分岐の前後で式が連続している必要があります。')
    slope = sp.diff(expression, argument)

    def forward(values):
        values = np.asarray(values, dtype=float)
        return np.where((lower <= values) & (values <= upper), function(values), np.nan)

    def inverse(values):
        values = np.asarray(values, dtype=float)
        a = np.full_like(values, lower)
        b = np.full_like(values, upper)
        first, last = samples[0], samples[-1]
        valid = (np.minimum(first, last) <= values) & (values <= np.maximum(first, last))
        while np.any(b - a > 2 * tolerance):
            middle = a + (b - a) / 2
            result = function(middle)
            valid &= np.isfinite(result)
            matched = result == values
            left = (result < values) if increasing else (result > values)
            a = np.where(left | matched, middle, a)
            b = np.where(~left | matched, middle, b)
        result = a + (b - a) / 2
        result = np.where(values == first, lower, np.where(values == last, upper, result))
        return np.where(valid, result, np.nan)

    def derivative(call, input_index=1):
        if input_index != 1:
            from sympy.core.function import ArgumentIndexError
            raise ArgumentIndexError(call, input_index)
        arg = call.args[0]
        if call.func.reversed:
            return 1 / slope.xreplace({argument: call})
        return slope.xreplace({argument: arg})

    def node(reverse, evaluator, input_unit, output_unit):
        identifier = definition.name.encode('utf-8').hex()
        return type(f'_{"inverse" if reverse else "forward"}_{identifier}', (ModelFunctionCall,), {
            'display_name': definition.name, 'reversed': reverse, 'fdiff': derivative,
            'input_unit': input_unit, 'output_unit': output_unit, '_imp_': staticmethod(evaluator),
        })

    return (node(False, forward, definition.input_unit, definition.output_unit),
            node(True, inverse, definition.output_unit, definition.input_unit))
