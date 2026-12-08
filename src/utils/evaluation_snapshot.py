"""Evaluate explicit points and outputs without reading or changing GUI controls."""
import copy
import math
from types import SimpleNamespace
from decimal import Decimal
import numpy as np
from .equation_handler import EquationHandler
from .value_handler import ValueHandler
from .input_sources import statistical_state, effective_df
from .coverage import coverage_probability, output_coverage_settings
from .uncertainty_calculator import UncertaintyCalculator
from .value_references import evaluate_half_widths


def finite_number(value, label):
    if value is None or str(value).strip() == '':
        raise ValueError(f'{label}: missing value')
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f'{label}: non-finite value')
    return result


class EvaluationSnapshot:
    def __init__(self, project):
        self.project = copy.deepcopy(project)
        self.window = SimpleNamespace(**self.project)
        for key, default in (('value_references', None), ('regressions', {}), ('measurement_tables', {}),
                             ('correlation_coefficients', {}), ('variable_values', {})):
            if not hasattr(self.window, key): setattr(self.window, key, default)
        self.window.reference_errors = {}
        if self.window.value_references:
            for (name, point), result in evaluate_half_widths(self.window.value_references, self.window.variable_values, self.window).items():
                if result['error']:
                    self.window.reference_errors[name, point] = result['error']
                else:
                    self.window.variable_values[name]['values'][point].update(
                        half_width=str(result['value']), standard_uncertainty=str(result['uncertainty']))
        self.equations = EquationHandler(self.window)
        self.cache = {}
        self._input_budgets = {}

    def input_budget(self, name, point):
        """Return input estimates and their propagated contributions in model order."""
        self.output(name, point)
        return self._input_budgets[name, point]

    def central(self, name, point):
        if name not in self.window.variable_values: raise ValueError(f'Missing quantity: {name}')
        if name in self.window.result_variables: return self.output(name, point)['value']
        return finite_number(ValueHandler(self.window, point).get_central_value(name), name)

    def output(self, name, point):
        key = name, point
        if key in self.cache: return self.cache[key]
        if name not in self.window.result_variables: raise ValueError(f'Missing output: {name}')
        equation = self.equations.get_target_equation(name)
        if not equation: raise ValueError(f'Missing equation: {name}')
        names = self.equations.get_variables_from_equation(equation)
        names = [n for n in self.window.variables if n in names]
        handler = ValueHandler(self.window, point)
        gradient = []
        inputs = []
        for variable in names:
            central = finite_number(handler.get_central_value(variable), variable)
            u = finite_number(handler.get_standard_uncertainty(variable), variable + ' u')
            if u < 0: raise ValueError(f'{variable}: negative uncertainty')
            df = handler.get_degrees_of_freedom(variable)
            if self.window.variable_values[variable].get('type') != 'fixed':
                if df in ('', None) or Decimal(str(df)).is_nan() or Decimal(str(df)) <= 0:
                    raise ValueError(f'{variable}: invalid degrees of freedom')
            gradient.append(finite_number(self.equations.calculate_sensitivity(equation, variable, names, handler), variable + ' sensitivity'))
            inputs.append(dict(name=variable, unit=self.window.variable_values[variable].get('unit', ''),
                               value=central, u=u, c=gradient[-1], contribution=abs(gradient[-1] * u), df=df))
        covariance, groups, dfs = statistical_state(self.window, names, point, handler)
        vector = np.asarray(gradient)
        variance = max(0., float(vector @ covariance @ vector))
        uncertainty = math.sqrt(variance)
        for row in inputs:
            row['index'] = (row['contribution'] / uncertainty) ** 2 if uncertainty else 0.
        self._input_budgets[key] = inputs
        df = effective_df(covariance, vector, groups, dfs)
        value = finite_number(self.equations.calculate_result_central_value(equation, names, handler), name)
        settings = copy.deepcopy(output_coverage_settings(self.window.variable_values[name]))
        error = ''
        try:
            k = UncertaintyCalculator(self.window).get_coverage_factor(df, settings)
            probability = coverage_probability(settings)
        except ValueError as exc:
            k = None; probability = None; error = str(exc)
        result = dict(value=value, u=uncertainty, df=df, k=k, U=None if k is None else uncertainty*k,
                      coverage=settings, coverage_probability=probability, coverage_error=error,
                      unit=self.window.variable_values[name].get('unit', ''))
        self.cache[key] = result
        return result
