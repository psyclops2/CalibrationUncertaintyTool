import pytest

from src.utils.unit_parser import UnitParseError, format_dimension, parse_unit_expression


def test_parse_dimensionless_variants():
    assert parse_unit_expression("") == {}
    assert parse_unit_expression("1") == {}
    assert parse_unit_expression("-") == {}


def test_parse_simple_compound_units():
    dim = parse_unit_expression("m/s^2")
    assert dim["m"] == 1
    assert dim["s"] == -2


def test_parse_parentheses_and_power():
    dim = parse_unit_expression("(m/s)^2")
    assert dim["m"] == 2
    assert dim["s"] == -2


def test_parse_derived_units_expand():
    assert parse_unit_expression("Pa") == parse_unit_expression("N/m^2")
    assert parse_unit_expression("J") == parse_unit_expression("N*m")
    assert parse_unit_expression("W") == parse_unit_expression("J/s")
    assert parse_unit_expression("V") == parse_unit_expression("W/A")
    assert parse_unit_expression("ohm") == parse_unit_expression("V/A")
    assert parse_unit_expression("Ω") == parse_unit_expression("V/A")


def test_parse_celsius_aliases_as_kelvin():
    assert parse_unit_expression("degC") == parse_unit_expression("K")
    assert parse_unit_expression("digC") == parse_unit_expression("K")
    assert parse_unit_expression("℃") == parse_unit_expression("K")


def test_parse_unknown_unit_raises():
    with pytest.raises(UnitParseError):
        parse_unit_expression("foobar")


def test_parse_unsupported_character_raises():
    with pytest.raises(UnitParseError):
        parse_unit_expression("m§s")


@pytest.mark.parametrize('prefixed,base', [
    ('mm', 'm'), ('cm', 'm'), ('km', 'm'), ('dam', 'm'), ('hm', 'm'),
    ('µm', 'm'), ('μm', 'm'), ('um', 'm'), ('nm', 'm'),
    ('mV', 'V'), ('kV', 'V'), ('µV', 'V'), ('μA', 'A'), ('uA', 'A'),
    ('kPa', 'Pa'), ('MPa', 'Pa'), ('mPa', 'Pa'), ('MHz', 'Hz'),
    ('g', 'kg'), ('mg', 'kg'), ('µg', 'kg'), ('Mg', 'kg'),
    ('L', 'm^3'), ('l', 'm^3'), ('mL', 'm^3'), ('ml', 'm^3'), ('µL', 'm^3'),
    ('g/mL', 'kg/m^3'), ('kg/mL', 'kg/m^3'), ('1/kPa', '1/Pa'),
    ('kΩ', 'ohm'), ('kohm', 'ohm'), ('pF', 'F'), ('mH', 'H'),
    ('min', 's'), ('h', 's'), ('d', 's'), ('1/min', '1/s'),
    ('dB', '1'), ('Np', '1'), ('rad', '1'), ('sr', '1'),
    ('MBq', '1/s'), ('mGy', 'm^2/s^2'), ('mSv', 'm^2/s^2'), ('kat', 'mol/s'),
])
def test_si_prefixes_and_accepted_units_preserve_dimension(prefixed, base):
    assert parse_unit_expression(prefixed) == parse_unit_expression(base)


@pytest.mark.parametrize('prefix', ['Q', 'R', 'Y', 'Z', 'E', 'P', 'T', 'G', 'M', 'k', 'h', 'da',
                                     'd', 'c', 'm', 'µ', 'n', 'p', 'f', 'a', 'z', 'y', 'r', 'q'])
def test_every_si_prefix_is_supported(prefix):
    assert parse_unit_expression(prefix + 'm') == parse_unit_expression('m')


@pytest.mark.parametrize('unit', ['Kg', 'mkg', 'µkg', 'mmL', 'kkPa', 'mfoobar', 'foobar', 'dBm'])
def test_invalid_symbols_and_compound_prefixes_are_not_silently_accepted(unit):
    with pytest.raises(UnitParseError):
        parse_unit_expression(unit)


def test_spaces_are_products_and_do_not_become_prefixes():
    assert parse_unit_expression('m s') == parse_unit_expression('m*s')
    assert parse_unit_expression('m s') != parse_unit_expression('ms')
    assert parse_unit_expression('kg m / s ^ 2') == parse_unit_expression('N')


def test_signed_and_fractional_powers_and_dimension_display_roundtrip():
    assert parse_unit_expression('g*mL^-1') == parse_unit_expression('g/mL')
    assert parse_unit_expression('mm^(+2)') == parse_unit_expression('m^2')
    for expression in ('m^(1/3)', 'kg/(m^3*s^2)', 'V^(-2)', 'm^(-1/2)'):
        dimension = parse_unit_expression(expression)
        assert parse_unit_expression(format_dimension(dimension)) == dimension


def test_format_dimension_renders_dimensionless():
    assert format_dimension({}) == "1"
