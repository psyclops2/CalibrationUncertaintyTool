"""Resolve a calibration result against a revisioned laboratory CMC master."""
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re

from .config_loader import ConfigLoader


class CMCError(ValueError):
    """The CMC cannot be determined or applied for this result."""


_PREFIXES = {'': 0, 'p': -12, 'n': -9, 'µ': -6, 'm': -3, 'c': -2,
             'k': 3, 'M': 6, 'G': 9}
_UNITS = ('V', 'A', 'Ω', 'Hz', 's', 'm', 'g', 'Pa', 'W', 'F', 'H', 'K', 'S', 'N')


def number(value):
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise CMCError(f'Invalid CMC number: {value!r}') from error
    if not result.is_finite():
        raise CMCError('CMC numbers must be finite')
    return result


def _unit(unit):
    unit = unit.strip().replace('μ', 'µ')
    if unit.startswith('u'):
        unit = 'µ' + unit[1:]
    if unit.lower().endswith('ohm'):
        unit = unit[:-3] + 'Ω'
    if unit in ('', '1'):
        return '1', 0
    if unit in ('°C', 'degC'):
        return '°C', 0
    if unit in _UNITS:
        return unit, 0
    for prefix, power in _PREFIXES.items():
        if prefix and unit.startswith(prefix) and unit[len(prefix):] in _UNITS:
            return unit[len(prefix):], power
    return unit, 0


def unit_scale(source, target):
    source_unit, source_power = _unit(source)
    target_unit, target_power = _unit(target)
    if source_unit != target_unit:
        raise CMCError(f'Incompatible CMC units: {source!r}, {target!r}')
    return Decimal(1).scaleb(source_power - target_power)


def _quantity(text, unit):
    parts = text.strip().split(maxsplit=1)
    if not parts or (len(parts) == 1 and unit not in ('', '1')):
        raise CMCError(f'Expected a number with an explicit unit for {unit!r}: {text!r}')
    return number(parts[0]) * unit_scale(parts[1] if len(parts) == 2 else '1', unit)


def _text_fields(value):
    return isinstance(value, dict) and all(isinstance(key, str) and key.strip() and
                                           isinstance(item, str) for key, item in value.items())


def validate_cmc_settings(settings):
    if (not _text_fields(settings) or settings.keys() - {'path', 'revision', 'floor_note', 'sha256'}
            or not all(settings.get(key, '').strip() for key in ('path', 'revision'))):
        raise CMCError('CMC settings require a master path and revision')
    if 'sha256' in settings and not re.fullmatch('[a-f0-9]{64}', settings['sha256']):
        raise CMCError('Invalid CMC master SHA-256')


def validate_cmc_conditions(conditions):
    if not _text_fields(conditions):
        raise CMCError('CMC conditions must be an object with text values')


def _condition(spec):
    if isinstance(spec, str) and spec.strip():
        return spec
    if not isinstance(spec, dict) or not isinstance(spec.get('unit'), str):
        raise CMCError('A CMC match condition must be a code or a numeric condition with a unit')
    spec = dict(spec)
    if 'values' in spec:
        if set(spec) != {'unit', 'values'} or not isinstance(spec['values'], list) or not spec['values']:
            raise CMCError('CMC point lists require a unit and at least one value')
        spec['values'] = frozenset(number(value) for value in spec['values'])
        return spec
    if (spec.keys() - {'unit', 'min', 'max', 'include_min', 'include_max'}
            or not {'min', 'max'} <= spec.keys()
            or any(type(spec.get(key, True)) is not bool for key in ('include_min', 'include_max'))):
        raise CMCError('CMC intervals require a unit and both endpoints')
    spec['min'], spec['max'] = number(spec['min']), number(spec['max'])
    if spec['min'] >= spec['max']:
        raise CMCError('CMC interval minimum must be less than its maximum')
    return spec


def _matches(spec, text):
    if isinstance(spec, str):
        return spec == text.strip()
    value = _quantity(text, spec['unit'])
    if 'values' in spec:
        return value in spec['values']
    return (spec['min'] < value < spec['max']
            or (value == spec['min'] and spec.get('include_min', True))
            or (value == spec['max'] and spec.get('include_max', True)))


def _formula(spec):
    if not isinstance(spec, dict) or spec.keys() - {'unit', 'absolute', 'relative', 'combine'}:
        raise CMCError('Invalid CMC formula')
    if not isinstance(spec.get('unit'), str) or not {'absolute', 'relative'} & spec.keys():
        raise CMCError('CMC formula requires a unit and at least one term')
    mode = spec.get('combine', 'sum')
    if mode not in ('sum', 'max'):
        raise CMCError('CMC combine must be sum or max')
    absolute = number(spec.get('absolute', 0))
    relative = spec.get('relative', [])
    if not isinstance(relative, list) or ('relative' in spec and not relative) or absolute < 0:
        raise CMCError('Invalid CMC terms')
    terms = []
    for term in relative:
        if (not isinstance(term, dict) or set(term) != {'factor', 'basis'}
                or not isinstance(term['basis'], str) or not term['basis'].strip()):
            raise CMCError('A relative CMC term requires a factor and a basis condition')
        factor = number(term['factor'])
        if factor <= 0:
            raise CMCError('A relative CMC factor must be positive')
        terms.append((factor, term['basis']))
    if not absolute and not terms:
        raise CMCError('A fixed CMC must be positive')
    return spec['unit'], absolute, terms, mode


class CMCMaster:
    def __init__(self, master, revision):
        if not isinstance(master, dict) or master.get('schema_version') != 1:
            raise CMCError('Unsupported CMC master schema')
        if master.get('revision') != revision:
            raise CMCError(f'CMC master revision mismatch (expected {revision!r})')
        self.revision = revision
        self.first = date.fromisoformat(master['valid_from']) if 'valid_from' in master else None
        self.last = date.fromisoformat(master['valid_through']) if 'valid_through' in master else None
        if self.first and self.last and self.first > self.last:
            raise CMCError('CMC master validity dates are reversed')
        self.rules = {}
        if not isinstance(master.get('rules'), list) or not master['rules']:
            raise CMCError('CMC master requires at least one rule')
        for rule in master['rules']:
            if not isinstance(rule, dict) or not isinstance(rule.get('id'), str) or not rule['id'].strip():
                raise CMCError('CMC rule requires an ID')
            ident = rule['id']
            if ident in self.rules:
                raise CMCError(f'Duplicate CMC rule ID: {ident}')
            match = rule.get('match')
            if (not isinstance(match, dict) or not {'method', 'dut', 'quantity', 'nominal'} <= match.keys()
                    or any(not isinstance(match[key], str) for key in ('method', 'dut', 'quantity'))
                    or not isinstance(match['nominal'], dict)):
                raise CMCError(f'{ident}: CMC rule requires method, dut, quantity and numeric nominal conditions')
            if any(not key.strip() for key in match):
                raise CMCError(f'{ident}: empty CMC condition name')
            self.rules[ident] = ({key: _condition(spec) for key, spec in match.items()}, _formula(rule.get('cmc')))

    def resolve(self, conditions, unit, calibration_date):
        if self.first or self.last:
            try:
                day = date.fromisoformat(calibration_date)
            except ValueError as error:
                raise CMCError('CMC master requires an ISO calibration date (YYYY-MM-DD)') from error
            if (self.first and day < self.first) or (self.last and day > self.last):
                raise CMCError('Calibration date is outside the validity of the CMC master')
        matches, incomplete = [], []
        for ident, (criteria, formula) in self.rules.items():
            if any(conditions.get(key, '').strip() and not _matches(spec, conditions[key])
                   for key, spec in criteria.items() if isinstance(spec, str)):
                continue
            missing = {key for key in criteria if not conditions.get(key, '').strip()}
            if any(not _matches(spec, conditions[key]) for key, spec in criteria.items()
                   if key not in missing and not isinstance(spec, str)):
                continue
            if missing:
                incomplete.append(f'{ident} ({", ".join(sorted(missing))})')
            else:
                matches.append((ident, formula))
        if incomplete:
            raise CMCError('Missing CMC conditions for ' + ', '.join(incomplete))
        if not matches:
            raise CMCError('No matching CMC rule')
        if len(matches) > 1:
            raise CMCError('Multiple CMC rules match: ' + ', '.join(ident for ident, _ in matches))
        ident, (formula_unit, absolute, terms, mode) = matches[0]
        parts = [absolute]
        for factor, basis in terms:
            if not conditions.get(basis, '').strip():
                raise CMCError(f'{ident}: missing relative CMC basis {basis}')
            parts.append(factor * abs(_quantity(conditions[basis], formula_unit)))
        value = (max(parts) if mode == 'max' else sum(parts)) * unit_scale(formula_unit, unit)
        if value <= 0:
            raise CMCError(f'{ident}: evaluated CMC must be positive')
        return ident, value


class CertificateCMC:
    def __init__(self, project, config, base_dir=None):
        self.project = project
        self.enabled = ConfigLoader.read_cached().is_cmc_enabled()
        self.config = config
        self.settings = config.get('cmc')
        self.calibration_date = config['info'].get('calibration_date', '')
        self.master = None
        self.error = None
        if self.enabled and self.settings is not None:
            try:
                validate_cmc_settings(self.settings)
                content = (Path(base_dir or Path.cwd()) / self.settings['path']).read_bytes()
                self.digest = hashlib.sha256(content).hexdigest()
                if 'sha256' in self.settings and self.settings['sha256'] != self.digest:
                    raise CMCError('CMC master contents differ from the selected revision')
                self.master = CMCMaster(json.loads(content.decode('utf-8-sig'), parse_float=Decimal),
                                        self.settings['revision'])
            except (OSError, ValueError, TypeError) as error:
                self.error = CMCError(f'CMC master: {error}')

    def legacy(self, name, point_id, *, default_output=None):
        if not self.enabled:
            return None
        attrs = self.project.get('point_attributes', {}).get(point_id, {})
        outputs = self.project.get('result_variables', [])
        variables = (self.project.get('value_references') or {}).get('variables', {})
        if 'Result quantity' in attrs:
            applies = attrs['Result quantity'] == variables.get(name)
        else:
            applies = bool(outputs) and name == (default_output or outputs[0])
        return number(attrs['cmc']) if applies and 'cmc' in attrs else None

    def resolve(self, section, column, name, point_id, result, *, final):
        if not self.enabled:
            return None, None
        if self.settings is None:
            if column.get('cmc_quantity') or section.get('cmc_conditions'):
                raise CMCError('Select a CMC master for this certificate')
            return self.legacy(name, point_id), None
        if self.error:
            raise self.error
        if not column.get('cmc_quantity', '').strip():
            raise CMCError('Set the CMC quantity code for this output')
        attrs = self.project.get('point_attributes', {}).get(point_id, {})
        conditions = dict(section.get('cmc_conditions', {}))
        conditions.update({key[4:]: value for key, value in attrs.items() if key.startswith('cmc.')})
        conditions['quantity'] = column['cmc_quantity']
        if not all(conditions.get(key, '').strip() for key in ('method', 'dut', 'nominal')):
            raise CMCError('Set CMC method, dut and nominal conditions')
        probability = result['coverage_probability']
        if probability is None or not 0.945 <= probability <= 0.955:
            raise CMCError('CMC comparison requires a coverage probability of approximately 95%')
        ident, cmc = self.master.resolve(conditions, result['unit'], self.calibration_date)
        if number(column['scale']) != unit_scale(result['unit'], column['unit'] or result['unit']):
            raise CMCError('Certificate display multiplier does not match the CMC unit conversion')
        calculated, reported = expanded_uncertainties(result, cmc)
        below = calculated < cmc
        if below and final and not self.settings.get('floor_note', '').strip():
            raise CMCError(f'U_calc is below CMC ({ident}); review the result or set an approved reporting note')
        return cmc, dict(rule_id=ident, revision=self.master.revision, master_sha256=self.digest,
                         conditions=conditions, unit=result['unit'], cmc=str(cmc), U_calc=str(calculated),
                         U_reported=str(reported), floor_applied=below,
                         k_calc=result['k'], k_reported=reported_coverage_factor(result, cmc))

    def resolve_result(self, name, point_id, result):
        """Look up the certificate binding for a calculation-tab result."""
        if not self.enabled or not self.settings:
            return self.legacy(name, point_id), None
        quantity = (self.project.get('value_references') or {}).get('variables', {}).get(name)
        candidates = []
        for section in self.config['sections']:
            row = next((row for row in section['rows'] if row['point_id'] == point_id), None)
            if row is None:
                continue
            for column in section['columns']:
                if column['kind'] == 'result' and column['metric'] == 'value' and column['quantity_id'] == quantity:
                    candidates.append((row['included'], section, column))
        included = any(selected for selected, _, _ in candidates)
        decisions, errors = {}, []
        for selected, section, column in candidates:
            if selected != included:
                continue
            try:
                cmc, audit = self.resolve(section, column, name, point_id, result, final=False)
            except CMCError as error:
                errors.append(error)
            else:
                decisions[audit['rule_id'], cmc] = cmc, audit
        if errors and (included or not decisions):
            raise errors[0]
        if len(decisions) > 1:
            raise CMCError('Conflicting CMC decisions for the same point and output')
        return next(iter(decisions.values()), (None, None))


def expanded_uncertainties(result, cmc):
    """Unrounded model-unit values shared by the certificate, budget and JSON."""
    if result['U'] is None:
        raise ValueError(result['coverage_error'] or 'Expanded uncertainty is unavailable')
    calculated = number(result['U'])
    if cmc is None:
        return calculated, calculated
    cmc = number(cmc)
    if cmc < 0:
        raise CMCError('CMC must be nonnegative')
    return calculated, max(calculated, cmc)


def reported_coverage_factor(result, cmc):
    if cmc is None:
        return result['k']
    calculated, reported = expanded_uncertainties(result, cmc)
    return 2 if reported > calculated else result['k']
