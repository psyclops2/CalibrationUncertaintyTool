from decimal import Decimal

import pytest

from src.utils.cmc import CMCError, CMCMaster, reported_coverage_factor


def test_cmc_matches_signed_boundaries_and_uses_the_explicit_range_basis():
    common = dict(method='comparison', dut='meter', quantity='voltage')
    lower = dict(id='negative', match=dict(common, nominal=dict(unit='V', min='-2', max='-1')),
                 cmc=dict(unit='µV', absolute='3'))
    upper = dict(id='near_zero', match=dict(common, nominal=dict(unit='V', min='-1', max='0', include_min=False),
                                            frequency=dict(unit='Hz', values=['60', '1000'])),
                 cmc=dict(unit='V', absolute='0.000001', combine='max',
                          relative=[dict(factor='0.000002', basis='range')]))
    master = CMCMaster(dict(schema_version=1, revision='demo', rules=[lower, upper]), 'demo')
    assert master.resolve(dict(common, nominal='-1000 mV'), 'V', '') == ('negative', Decimal('0.000003'))
    conditions = dict(common, nominal='-0.5 V', frequency='1 kHz', range='2 V')
    assert master.resolve(conditions, 'uV', '') == ('near_zero', Decimal('4'))
    with pytest.raises(CMCError, match='frequency'):
        master.resolve(dict(conditions, frequency=''), 'V', '')
    with pytest.raises(CMCError, match='basis range'):
        master.resolve(dict(conditions, range=''), 'V', '')
    with pytest.raises(CMCError, match='No matching'):
        master.resolve(dict(conditions, frequency='400 Hz'), 'V', '')
    with pytest.raises(CMCError, match='Incompatible'):
        master.resolve(conditions, 'A', '')


def test_cmc_rejects_overlap_even_when_values_are_equal():
    match = dict(method='comparison', dut='meter', quantity='voltage', nominal=dict(unit='V', values=['1']))
    rules = [dict(id=ident, match=match, cmc=dict(unit='mV', absolute='2')) for ident in ('a', 'b')]
    master = CMCMaster(dict(schema_version=1, revision='demo', rules=rules), 'demo')
    with pytest.raises(CMCError, match='Multiple CMC rules match: a, b'):
        master.resolve(dict(method='comparison', dut='meter', quantity='voltage', nominal='1 V'), 'V', '')


@pytest.mark.parametrize('cmc, expected', [('2.01', 2), ('2', 3), ('1.99', 3), (None, 3)])
def test_reported_k_only_changes_when_cmc_wins(cmc, expected):
    assert reported_coverage_factor({'U': 2, 'k': 3}, cmc) == expected
