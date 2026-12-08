import base64
import copy
import json
from pathlib import Path
import pytest
from PySide6.QtCore import QElapsedTimer, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QFileDialog
from src.main_window import MainWindow
from src.cli import main as run_cli
from src.dialogs.settings_dialog import SettingsDialog
from src.utils.certificate import render_certificate, validate_certificate, normalize_certificate
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.external_binder import apply_external_bindings
from src.utils.project_io import read_project, write_project
from src.utils.config_loader import ConfigLoader
from src.dialogs.certificate_dialog import CertificateDialog, ColumnDialog
from examples.verification.voltage_comparison.build_sample import make_project


def wait_for_print_preview(preview):
    timer = QElapsedTimer()
    timer.start()
    while not preview.zoom.isEnabled() and timer.elapsed() < 10000:
        QTest.qWait(25)
    assert preview.zoom.isEnabled()


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MainWindow, '_offer_recovery', lambda self: None)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: QMessageBox.Ok)
    w = MainWindow(); w._change_timer.stop(); w._recovery_timer.stop()
    assert w.load_data(make_project(), show_message=False)
    # Synthetic report metadata for exercising complete-document export.
    w.variable_values['V']['coverage'].update(probability=.95)
    yield w
    w.hide(); w.close()


def test_snapshot_and_certificate_do_not_change_gui_or_input(window):
    before = copy.deepcopy(window.get_save_data())
    calc = window.uncertainty_calculation_tab
    selection = (calc.result_combo.currentText(), calc.value_combo.currentIndex(), window.current_value_index)
    snapshot = EvaluationSnapshot(before)
    for point, expected in enumerate((8.155784859031043e-5, .0003516627171974115, .0005903396762328165)):
        result = snapshot.output('V', point)
        assert result['u'] == pytest.approx(expected, rel=1e-13)
        assert result['k'] == 2
    markup = render_certificate(before)
    assert 'DUT−REFの電圧差' in markup and 'DEMO-V-001' in markup
    assert '>0.09</td>' in markup
    assert '95%' in markup
    assert 'REFレンジ' not in markup
    assert window.get_save_data() == before
    assert selection == (calc.result_combo.currentText(), calc.value_combo.currentIndex(), window.current_value_index)


def test_all_sample_output_snapshots_match_calculation_tab(window):
    root = Path(__file__).resolve().parents[1] / 'examples'
    for area in ('ea402', 'gum', 'euramet'):
        for path in sorted((root / area / 'projects').glob('*.cutp')):
            assert window.load_data(read_project(path), show_message=False)
            snapshot = EvaluationSnapshot(window.get_save_data())
            tab = window.uncertainty_calculation_tab
            for name in window.result_variables:
                tab.on_result_changed(name)
                tab.result_combo.setCurrentText(name)
                expected = window.calculation_results[name][window.value_names[0]]
                result = snapshot.output(name, 0)
                assert result['value'] == pytest.approx(expected['result_central_value'], abs=1e-14), (path, name)
                assert result['u'] == pytest.approx(expected['result_standard_uncertainty'], rel=1e-12), (path, name)
                assert result['k'] == pytest.approx(expected['coverage_factor']), (path, name)


def test_roundtrip_and_missing_field_reset(window, tmp_path):
    original = copy.deepcopy(window.certificate)
    for suffix in ('cutp', 'json'):
        path = tmp_path / ('certificate.'+suffix)
        write_project(path, window.get_save_data())
        assert window.load_data(read_project(path), show_message=False)
        assert window.certificate == original
        assert render_certificate(window.get_save_data())
    data = window.get_save_data(); data.pop('certificate')
    assert window.load_data(data, show_message=False)
    assert window.certificate == {}
    data['certificate'] = []
    assert not window.load_data(data, show_message=False)


def test_metadata_templates_images_escaping_and_no_external_dependencies(window, tmp_path, monkeypatch):
    monkeypatch.setattr('src.utils.certificate.CERTIFICATE_IMAGE_DIR', tmp_path)
    window.certificate['info']['customer_name'] = '<script>alert(1)</script> & $customer'
    image = QImage(100, 40, QImage.Format_RGB32); image.fill(Qt.blue)
    assert image.save(str(tmp_path / 'Company logo.png'))
    markup = render_certificate(window.get_save_data())
    assert '&lt;script&gt;' in markup and '<script>' not in markup
    assert '<img class="company_logo"' in markup and 'data:image/png;base64,' in markup
    assert 'src="http' not in markup
    saved = window.get_save_data()['certificate']
    assert 'templates' not in saved and 'html' not in saved
    legacy = dict(saved, version=1, templates={'document': '<script>bad</script>', 'css': 'bad'})
    with pytest.raises(ValueError, match='unsupported version'): normalize_certificate(legacy)


def test_shared_certificate_images_overwrite_and_remove_on_save(window, tmp_path, monkeypatch):
    from src.utils import certificate

    folder = tmp_path / 'templates' / 'certificate' / 'img'
    folder.mkdir(parents=True)
    monkeypatch.setattr(certificate, 'CERTIFICATE_IMAGE_DIR', folder)
    original = QImage(20, 10, QImage.Format_RGB32)
    original.fill(Qt.blue)
    logo_path = folder / 'Company logo.png'
    assert original.save(str(logo_path))
    original_logo = logo_path.read_bytes()
    incoming = QImage(30, 12, QImage.Format_RGB32)
    incoming.fill(Qt.red)
    source = tmp_path / 'incoming.jpg'
    assert incoming.save(str(source))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(source), ''))

    canceled = SettingsDialog(ConfigLoader(), window)
    canceled._choose_certificate_image('company_logo')
    canceled._remove_certificate_image('company_logo')
    canceled.reject()
    assert logo_path.read_bytes() == original_logo

    dialog = SettingsDialog(ConfigLoader(), window)
    for role in certificate.CERTIFICATE_IMAGE_FILENAMES:
        dialog._choose_certificate_image(role)
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert logo_path.read_bytes() != original_logo
    for filename in certificate.CERTIFICATE_IMAGE_FILENAMES.values():
        path = folder / filename
        assert path.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
        assert QImage(str(path)).size() == incoming.size()
    assert window.certificate['images'] == {}

    project = window.get_save_data()
    html = render_certificate(project)
    assert html.index('<img class="accredited_symbol"') < html.index('<div class="document-identity">')
    assert html.index('<div class="document-identity">') < html.index('<img class="company_logo"')
    assert html.count('src="data:image/png;base64,') == 3
    assert '<img class="signature"' in html
    remove = SettingsDialog(ConfigLoader(), window)
    remove._remove_certificate_image('signature')
    assert (folder / 'lab manager signature.png').is_file()
    remove.accept()
    assert not (folder / 'lab manager signature.png').exists()
    assert '<img class="signature"' not in render_certificate(project)
    templates = certificate.default_templates()
    templates['cover'] = templates['cover'].replace('$accredited_symbol', '')
    monkeypatch.setattr(certificate, 'default_templates', lambda: templates)
    html = render_certificate(project)
    assert '<img class="accredited_symbol"' not in html
    assert '<img class="company_logo"' in html


def test_certificate_json_uses_its_image_directory_without_manual_fallback(window, tmp_path, monkeypatch):
    from src.utils import certificate

    def save_image(directory, filename, color):
        path = directory / filename
        image = QImage(20, 10, QImage.Format_RGB32)
        image.fill(color)
        assert image.save(str(path))
        return base64.b64encode(path.read_bytes()).decode('ascii')

    manual = tmp_path / 'manual'
    external = tmp_path / 'data' / 'img'
    manual.mkdir()
    external.mkdir(parents=True)
    monkeypatch.setattr(certificate, 'CERTIFICATE_IMAGE_DIR', manual)
    logo = 'Company logo.png'
    shared = save_image(manual, logo, Qt.blue)
    provided = save_image(external, logo, Qt.red)
    shared_signature = save_image(manual, 'lab manager signature.png', Qt.green)
    project = window.get_save_data()
    html = render_certificate(project)
    assert shared in html and shared_signature in html

    source = dict(name='Device', format='json_certificate', path='data/device.json')
    project['external_sources'] = {'device': source}
    html = render_certificate(project, base_dir=tmp_path)
    assert provided in html and shared not in html
    assert '<img class="signature"' not in html

    source.update(path='elsewhere/device.json', image_dir='data/img')
    assert provided in render_certificate(project, base_dir=tmp_path)


def test_certificate_info_switches_between_json_and_manual(window, tmp_path, monkeypatch):
    from src.utils import certificate

    global_images = tmp_path / 'global'
    external_images = tmp_path / 'external'
    external_images.mkdir()
    monkeypatch.setattr(certificate, 'CERTIFICATE_IMAGE_DIR', global_images)
    source_path = tmp_path / 'device.json'
    source_path.write_text('{"customer_name": "Imported customer"}', encoding='utf-8')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(source_path), ''))
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: str(external_images))

    dialog = CertificateDialog(window)
    assert dialog.source_combo.currentData() == ''
    assert dialog.image_directory.text() == str(global_images)
    dialog.choose_certificate_json()
    source_id = dialog.source_combo.currentData()
    assert dialog.image_directory.text() == str(tmp_path / 'img')
    assert dialog.info_fields['customer_name'].text() == 'Imported customer'
    dialog.choose_image_directory()
    dialog.save()
    project = window.get_save_data()
    assert project['certificate']['source_id'] == source_id
    assert certificate.certificate_image_directory(project) == external_images
    path = tmp_path / 'evaluated.cutp'
    write_project(path, project)
    assert read_project(path)['certificate']['source_id'] == source_id

    window.external_sources['other'] = dict(name='Other', path=str(tmp_path / 'missing.json'),
                                            format='json_certificate')
    updated, _ = apply_external_bindings(window.get_save_data())
    assert updated['certificate']['info']['customer_name'] == 'Imported customer'

    dialog = CertificateDialog(window)
    dialog.source_combo.setCurrentIndex(0)
    dialog.info_fields['customer_name'].setText('Manual customer')
    dialog.save()
    assert window.certificate['source_id'] == ''
    source_path.unlink()
    project, report = apply_external_bindings(window.get_save_data())
    assert project['certificate']['info']['customer_name'] == 'Manual customer'
    assert source_id in project['external_sources']
    assert 'certificate_fields' not in report
    assert certificate.certificate_image_directory(project) == global_images


def test_unknown_uncertainty_missing_entries_and_zero_are_distinct(window):
    data = window.get_save_data()
    data['correlation_coefficients'] = {'V_dut': {'V_refIndcating': .5}, 'V_refIndcating': {'V_dut': .5}}
    data['variable_values']['V']['coverage'] = {'method': 'legacy'}
    assert EvaluationSnapshot(data).output('V', 0)['U'] is None
    with pytest.raises(ValueError, match='拡張不確かさ'): render_certificate(data)
    data = window.get_save_data(); data['certificate']['sections'][0]['rows'][0]['cells']['setting'] = ''
    with pytest.raises(ValueError, match='公称測定点'): render_certificate(data)
    data = window.get_save_data(); data['value_references']['rules'] = {}
    for name, info in data['variable_values'].items():
        if name not in data['result_variables']:
            info['type'] = 'fixed'
            for value in info['values']: value.update(central_value='0')
    assert EvaluationSnapshot(data).output('V', 0)['U'] == 0
    markup = render_certificate(data)
    assert '>0</td>' in markup and '>--</td>' not in markup


def test_point_ids_conditions_notes_different_coverage_and_deleted_binding(window):
    data = window.get_save_data()
    data['certificate']['sections'][0]['rows'][1]['note'] = '参考値'
    data['variable_values']['V']['coverage'] = {'method': 'manual', 'k': '3', 'probability': .95, 'note': '指定した条件'}
    markup = render_certificate(data)
    assert '>3</td>' in markup and '参考値' in markup
    assert '指定した条件' not in markup
    assert 'k = ' not in markup
    
    for column in data['certificate']['sections'][0]['columns'][2:]: column['quantity_id'] = 'deleted'
    with pytest.raises(ValueError, match='Missing quantity'): render_certificate(data)


def test_editor_cancel_save_order_and_calculated_cells(window):
    before = window.get_save_data()
    dialog = CertificateDialog(window, 1)
    assert dialog.tabs.count() == 2
    assert dialog.rows.columnCount() == 7
    assert not (dialog.rows.item(0, 3).flags() & Qt.ItemIsEditable)
    dialog.info_fields['customer_name'].setText('Changed')
    dialog.rows.item(0, 1).setText('1.000')
    dialog.reject(); assert window.get_save_data() == before
    dialog = CertificateDialog(window, 1)
    dialog.info_fields['customer_name'].setText('Changed')
    dialog.rows.item(0, 1).setText('1.000')
    dialog.rows.setCurrentCell(0, 0); dialog.move_row(1)
    dialog.save(); assert dialog.result() == dialog.DialogCode.Accepted
    assert window.certificate['info']['customer_name'] == 'Changed'
    assert window.certificate['sections'][0]['rows'][1]['cells']['setting'] == '1.000'
    assert render_certificate(window.get_save_data())


def test_cmc_master_uses_same_floor_in_editor_certificate_and_cli(window, tmp_path, monkeypatch):
    from src.utils import config_loader

    app_config = tmp_path / 'config.ini'
    app_config.write_bytes(Path(config_loader._DEFAULT_CONFIG_PATH).read_bytes())
    monkeypatch.setattr(config_loader, '_DEFAULT_CONFIG_PATH', str(app_config))
    project = window.get_save_data()
    project['variable_values']['V']['coverage'] = dict(method='manual', k='3', probability=.95, note='Test coverage')
    config = project['certificate']
    section = config['sections'][0]
    section['cmc_conditions'] = dict(method='test-method', dut='test-meter')
    output = next(c for c in section['columns'] if c['kind'] == 'result' and c['metric'] == 'value')
    output['cmc_quantity'] = 'voltage'
    for index, point in enumerate(project['value_references']['points'], 1):
        project.setdefault('point_attributes', {}).setdefault(point, {}).update({'cmc.nominal': f'{index} V'})
    rules = [dict(id='test-floor', match=dict(method='test-method', dut='test-meter', quantity='voltage',
                                             nominal=dict(unit='V', values=['1', '2'])),
                  cmc=dict(unit='mV', absolute='2.04')),
             dict(id='test-low-floor', match=dict(method='test-method', dut='test-meter', quantity='voltage',
                                                 nominal=dict(unit='V', values=['3'])),
                  cmc=dict(unit='mV', absolute='0.1'))]
    master = tmp_path / 'cmc.json'
    master.write_text(json.dumps(dict(schema_version=1, revision='demo', rules=rules)), encoding='utf-8')
    config['cmc'] = dict(path='cmc.json', revision='demo')

    with pytest.raises(ValueError, match='U_calc is below CMC'):
        render_certificate(project, base_dir=tmp_path)
    config['cmc']['floor_note'] = 'Synthetic floor note.'
    audit = []
    markup = render_certificate(project, base_dir=tmp_path, cmc_audit=audit)
    assert 'Synthetic floor note.' in markup and len(audit) == 3
    assert audit[0]['U_display'] == '2.1'
    assert [item['k_reported'] for item in audit] == [2, 2, 3]
    assert '>2.1</td>' in markup and '>2.0</td>' not in markup

    project_path = tmp_path / 'project.cutp'
    write_project(project_path, project)
    assert window.load_data(read_project(project_path), show_message=False)
    window.set_current_file_path(str(project_path))
    calc = window.uncertainty_calculation_tab
    calc.on_result_changed('V')
    calc.on_value_changed(0)
    assert not calc.cmc_comparison_group.isHidden()
    assert calc.cmc_label.text() == calc.reported_uncertainty_label.text() == '0.00204 V'
    assert calc.coverage_factor_label.text() == '3.00'
    assert calc.reported_coverage_label.text() == '2.00'
    calc.on_value_changed(2)
    assert calc.cmc_label.text() == '0.0001 V'
    assert calc.reported_coverage_label.text() == '3.00'
    dialog = CertificateDialog(window, 1)
    uncertainty_index = next(i for i, c in enumerate(dialog.row_columns, 1) if c['metric'] == 'U')
    assert dialog.rows.item(0, uncertainty_index).text() == '2.1'
    assert dialog.rows.item(0, uncertainty_index + 1).text() == '2'
    assert 'test-floor' in dialog.rows.item(0, uncertainty_index).toolTip()

    request = tmp_path / 'request.json'
    request.write_text(json.dumps(dict(template_cutp=project_path.name, output_dir='out',
                                      require_identity=True)), encoding='utf-8')
    assert run_cli(['run', str(request)]) == 0
    result = json.loads((tmp_path / 'out/calibration_result.json').read_text(encoding='utf-8'))
    assert result['certificate_cmc'] == audit
    assert [item['k_reported'] for item in result['points']] == [2, 2, 3]
    assert '2.1</td>' in (tmp_path / 'out/certificate.html').read_text(encoding='utf-8')

    master.unlink()
    with pytest.raises(ValueError, match='CMC master'):
        render_certificate(project, base_dir=tmp_path)
    draft = render_certificate(project, require_identity=False, base_dir=tmp_path)
    assert 'DRAFT' in draft and 'CMC master' in draft

    def turn_off(dialog):
        assert dialog.apply_cmc_checkbox.isChecked()
        dialog.apply_cmc_checkbox.setChecked(False)
        return SettingsDialog.Accepted

    monkeypatch.setattr(SettingsDialog, 'exec_', turn_off)
    monkeypatch.setattr(window.language_manager, 'load_language', lambda: None)
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: QMessageBox.Ok)
    window.open_settings_dialog()
    assert not ConfigLoader().is_cmc_enabled()
    assert calc.cmc_comparison_group.isHidden()
    assert 'Synthetic floor note.' not in render_certificate(project, base_dir=tmp_path)
    assert run_cli(['run', str(request)]) == 0
    disabled = json.loads((tmp_path / 'out/calibration_result.json').read_text(encoding='utf-8'))
    assert not disabled['certificate_cmc']
    assert all(point['cmc'] is None and point['k_reported'] == point['k'] == 3 for point in disabled['points'])


def test_generation_and_export_refresh_values_and_never_save_stale_html(window, monkeypatch):
    report = window.report_tab; report.document_type.setCurrentIndex(1)
    assert report._last_generated_html and 'DEMO-V-001' in report._last_generated_html
    window.variable_values['V_dut']['values'][0]['measurements'] = '1.1,1.1,1.1,1.1,1.1'
    assert report.certificate_html() != report._last_generated_html
    window.certificate['info']['certificate_number'] = ''
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: pytest.fail('Must not save incomplete certificate'))
    report.save_report()
    assert report._last_generated_html is None
    assert '証明書を生成できません' in report.report_display.toPlainText() or 'Cannot generate certificate' in report.report_display.toPlainText()
    report.document_type.setCurrentIndex(0)
    assert report._last_generated_html


def test_report_tab_shows_paginated_certificate_instead_of_screen_html(window):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtPdfWidgets import QPdfView

    report = window.report_tab
    window.tab_widget.setCurrentWidget(report)
    window.resize(1000, 800)
    window.show()
    preview = report.print_preview
    preview.set_html('<html><body>Superseded preview</body></html>')
    report.document_type.setCurrentIndex(1)
    wait_for_print_preview(preview)

    assert report.preview_stack.currentWidget() is preview
    assert preview.document.pageCount() >= 1
    for index in range(preview.document.pageCount()):
        size = preview.document.pagePointSize(index)
        assert size.width() == pytest.approx(595, abs=1)
        assert size.height() == pytest.approx(842, abs=1)
        text = preview.document.getAllText(index)
        assert f'{index+1} / {preview.document.pageCount()}' in text.text()
        assert 'Superseded preview' not in text.text()
        for bounds in text.bounds():
            rect = bounds.boundingRect()
            assert 10 < rect.top() <= rect.bottom() < size.height() - 10

    preview.zoom.setCurrentIndex(1)
    assert preview.view.zoomMode() == QPdfView.ZoomMode.FitToWidth

    def wheel(delta, modifiers):
        viewport = preview.view.viewport()
        pos = viewport.rect().center()
        event = QWheelEvent(QPointF(pos), QPointF(viewport.mapToGlobal(pos)), QPoint(), QPoint(0, delta),
                            Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(viewport, event)

    fit_scale = preview.view.effective_zoom()
    wheel(120, Qt.KeyboardModifier.ControlModifier)
    assert preview.view.zoomMode() == QPdfView.ZoomMode.Custom
    assert preview.view.zoomFactor() == pytest.approx(round(fit_scale * 110) / 100)
    assert preview.zoom.currentData() == QPdfView.ZoomMode.Custom
    preview.zoom_in.click()
    increased = preview.zoom_percent.value()
    preview.zoom_out.click()
    assert preview.zoom_percent.value() < increased

    editor = preview.zoom_percent.lineEdit()
    editor.selectAll()
    QTest.keyClicks(editor, '200')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert preview.view.zoomFactor() == 2
    scroll = preview.view.verticalScrollBar()
    scroll.setValue(0)
    wheel(-120, Qt.KeyboardModifier.NoModifier)
    assert scroll.value() > 0
    assert preview.zoom_percent.value() == 200

    report.document_type.setCurrentIndex(0)
    assert report.preview_stack.currentWidget() is report.report_display
    assert preview.document.pageCount() == 0


def test_css_is_loaded_at_render_time_and_not_saved(window, monkeypatch):
    from src.utils import certificate
    original = certificate.default_templates
    def changed():
        result = original(); result['css'] += '\n.results { color: #123456; }'; return result
    before = window.get_save_data()
    monkeypatch.setattr(certificate, 'default_templates', changed)
    assert '#123456' in render_certificate(before)
    assert window.get_save_data() == before
    assert 'templates' not in before['certificate']


def test_cover_places_fixed_issue_details_and_common_conditions(window):
    data = window.get_save_data()
    info = data['certificate']['info']
    info.update(certificate_number='DEMO & 42', conditions='室温24 °C')
    data['certificate']['sections'][0]['conditions'] = 'レンジ10 V'
    markup = render_certificate(data)
    cover, results = markup.split('<main class="result-pages">', 1)
    assert '<dd class="certificate-number">DEMO &amp; 42</dd>' in cover
    assert cover.index('室温24 °C') < cover.index('校正日')
    assert 'レンジ10 V' not in cover
    assert 'レンジ10 V' in results and '室温24 °C' not in results
    assert info['certificate_number'] == 'DEMO & 42'

    info['certificate_number'] = ''
    draft = render_certificate(data, require_identity=False)
    assert '<dd class="certificate-number"></dd>' in draft
    assert '下書き / DRAFT' in draft


def test_output_pair_and_manual_coverage_are_checked(window):
    data = window.get_save_data()
    data['certificate']['sections'][0]['columns'] = [c for c in data['certificate']['sections'][0]['columns'] if c['metric'] != 'U']
    with pytest.raises(ValueError, match='拡張不確かさ'): render_certificate(data)
    data = window.get_save_data()
    data['variable_values']['V']['coverage'] = {'method': 'manual', 'k': '2', 'note': '試験用の指定'}
    with pytest.raises(ValueError, match='信頼の水準'): render_certificate(data)
    markup = render_certificate(data, require_identity=False)
    assert 'DRAFT' in markup and '未設定' in markup
    assert '95%' not in markup


def test_column_edit_keeps_output_uncertainty_units_and_readonly_values(window, monkeypatch):
    dialog = CertificateDialog(window, 1)
    def edit(editor):
        editor.heading.setText('Error')
        editor.unit.setCurrentIndex(editor.unit.findData(['V', '1']))
        editor.save()
        return editor.result()
    monkeypatch.setattr(ColumnDialog, 'exec', edit)
    dialog.rows.setCurrentCell(0, 3)
    dialog.edit_column()
    dialog.save()
    columns = window.certificate['sections'][0]['columns']
    assert columns[2]['unit'] == columns[3]['unit'] == 'V'
    assert columns[2]['scale'] == columns[3]['scale'] == '1'
    assert '>0.00009</td>' in render_certificate(window.get_save_data())


def test_obsolete_certificate_format_is_rejected_without_conversion(window, tmp_path):
    data = window.get_save_data()
    data['certificate'].update(version=1, templates={'document': '<html>old</html>', 'css': '@page {}'}, html='old rendered HTML')
    for suffix in ('json', 'cutp'):
        path = tmp_path / ('old.' + suffix)
        with pytest.raises(ValueError, match='unsupported version'): write_project(path, data)
        assert not path.exists()


def test_certificate_labels_are_translated(window):
    from PySide6.QtCore import QCoreApplication, QTranslator
    from src.utils.certificate import FIELDS
    from src.i18n.workflow_translations import WORKFLOW_EN
    assert all(labels[0] in WORKFLOW_EN for labels in FIELDS.values())
    translator = QTranslator()
    assert translator.load(str(Path(__file__).resolve().parents[1] / 'src/i18n/en.qm'))
    app = QCoreApplication.instance(); app.installTranslator(translator)
    try:
        dialog = CertificateDialog(window, 1)
        assert dialog.tabs.tabText(1) == 'Result tables'
        editor = ColumnDialog(dialog)
        assert editor.windowTitle() == 'Report column'
        editor.heading.clear()
        editor.save()
        assert editor.error.text() == 'Enter a column heading.'
        editor.heading.setText('Comment'); editor.save()
        assert editor.result() == editor.DialogCode.Accepted
        assert editor.column['unit'] == ''
        dialog.reject()
    finally:
        app.removeTranslator(translator)


def test_coverage_factor_column_order_italic_and_confidence_footer(window):
    import re
    data = window.get_save_data()
    data['variable_values']['V']['coverage'] = {'method': 'manual', 'k': '3', 'probability': .95, 'note': 'Internal rationale'}
    markup = render_certificate(data)
    headings = re.findall(r'<th>(.*?)</th>', markup, re.S)
    uncertainty = next(i for i,h in enumerate(headings) if '拡張不確かさ' in h)
    assert '<var class="math-symbol" style="font-style:italic">k</var>' in headings[uncertainty+1]
    assert '>3</td>' in markup
    assert '<div class="coverage">信頼の水準：95%</div>' in markup
    assert 'Internal rationale' not in markup and 'Test coverage statement' not in markup
    data['certificate']['language'] = 'en'
    markup = render_certificate(data)
    assert 'Coverage factor<br><var' in markup
    assert '<div class="coverage">Level of confidence: 95%</div>' in markup
