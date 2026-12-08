from html.parser import HTMLParser

from src.utils.monte_carlo_report import validation_html, comparison_document


def example_record():
    """A fixed-count reference comparison with small uncertainty relative to its value."""
    return dict(result='L', point='P1', unit='m', probability=.95, mode='fixed',
                gum=dict(mean=.049999926, u=3.218101148e-8, df='1e+100', k=1.959963985,
                         interval=[.04999986293, .04999998907]),
                simulation=dict(trials=200000, tolerance=5e-9, summary=dict(
                    mean=.049999926, u=3.425645183e-8, intervals={
                        'equal_tail': [.04999985941, .04999999246],
                        'shortest': [.04999985838, .04999999141]})),
                comparison=dict(status='pending', reason='fixed_trials', interval='equal_tail',
                                endpoint_differences=[3.518952012e-9, 3.38658495e-9]))


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = 0
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == 'table': self.tables += 1
        if tag == 'tr': self.rows.append(0)
        if tag in ('td', 'th'): self.rows[-1] += 1


def test_reference_comparison_is_one_readable_table_with_a_qualified_conclusion():
    markup = validation_html(example_record())
    parser = TableParser(); parser.feed(markup)
    assert parser.tables == 1 and parser.rows == [3, 3, 3, 3, 3]
    assert '固定試行数による参考比較' in markup and 'GUMの検証は行っていません' in markup
    assert '両端とも許容差以内です' in markup
    assert '0.0499998629' in markup and '0.0499999925' in markup
    assert '3.22 × 10⁻⁸' in markup and '3.43 × 10⁻⁸' in markup
    assert '1e+100' not in markup and '正規分布近似' in markup
    assert '最短包含区間' not in markup
    for internal in ('NumPy', '識別値', 'UTC', '独立試行群', '乱数シード'):
        assert internal not in markup


def test_selected_shortest_interval_and_user_text_are_rendered_safely():
    record = example_record()
    record['comparison']['interval'] = 'shortest'
    record['result'] = '<script>test</script>'
    markup = validation_html(record)
    assert '最短包含区間' in markup and '両側等確率区間' not in markup
    assert '0.0499998584' in markup
    assert '<script>' not in markup and '&lt;script&gt;' in markup


def test_standalone_html_contains_only_the_current_view_and_optional_embedded_plot():
    markup = comparison_document(example_record(), 'abc123')
    assert markup.startswith('<!DOCTYPE html>')
    assert '<meta charset="utf-8">' in markup
    assert 'src="data:image/png;base64,abc123"' in markup
    assert 'application/json' not in markup
    assert 'http:' not in markup and 'https:' not in markup
