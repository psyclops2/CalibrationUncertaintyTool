import re

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QImage, QTextDocument
from PySide6.QtWidgets import QInputDialog, QFileDialog

from src.utils.image_assets import (
    collect_referenced_image_ids,
    embed_report_images,
    import_image,
    prune_unreferenced_image_assets,
)
from src.utils.markdown_renderer import render_markdown_to_html
from src.utils.project_io import read_project
from tests.test_project_safety import window


def picture():
    image = QImage(100, 60, QImage.Format_RGB32)
    image.fill(0x44aacc)
    return image


def test_paste_save_reload_and_render(window, tmp_path, monkeypatch):
    project = {'variables':['Y','x'],'result_variables':['Y'],'last_equation':'Y = x',
        'value_names':['P1'],'value_count':1,'variable_values':{
            'Y':{'type':'result','unit':'V','values':[{}]},
            'x':{'type':'fixed','unit':'V','definition':'共通説明','values':[{'central_value':'1','description':'点の説明'}]}}}
    assert window.load_data(project,show_message=False)
    handlers = window.variables_tab.handlers
    handlers.current_variable = 'x'
    editor = window.variables_tab.definition_input
    editor.setPlainText('共通説明')
    monkeypatch.setattr(QInputDialog,'getText',lambda *a: ('独自図 [測定配置]','yes'))
    mime = QMimeData(); mime.setImageData(picture())
    assert editor.canInsertFromMimeData(mime)
    editor.insertFromMimeData(mime)
    text = editor.toPlainText()
    assert 'asset:' in text
    assert window.variable_values['x']['definition'] == text
    # Reusing identical pixels stores just one image payload.
    editor.insertFromMimeData(mime)
    assert len(window.image_assets) == 1
    path = tmp_path/'with-image.cutp'
    window._write_save_data_to_path(path)
    assert window.load_data(read_project(path),show_message=False)
    markup = window.report_tab.generate_report_html('Y = x')
    assert 'data:image/png;base64,' in markup
    assert 'src="asset:' not in markup
    assert '独自図 [測定配置]' in markup
    # Images from common definitions must not stretch the variable list table.
    assert not re.search(r'<td[^>]*>[^<]*<p><img src="data:image',markup)
    document = QTextDocument(); document.setHtml(markup)
    urls = re.findall(r'src="(data:image/png;base64,[^"]+)"',markup)
    resource = document.resource(QTextDocument.ImageResource,QUrl(urls[0]))
    assert resource is not None and not resource.isNull()


def test_cancel_paste_leaves_project_unchanged(window, monkeypatch):
    editor = window.variables_tab.definition_input
    before = window.get_save_data()
    monkeypatch.setattr(QInputDialog,'getText',lambda *a: ('',False))
    mime = QMimeData(); mime.setImageData(picture())
    editor.insertFromMimeData(mime)
    assert window.get_save_data() == before


def test_visible_insert_button_opens_file_picker(window, tmp_path, monkeypatch):
    editor = window.variables_tab.definition_input
    window.variables_tab.settings_group.setEnabled(True)
    path = tmp_path / 'figure.png'
    assert picture().save(str(path))
    selections = []
    def choose(*args):
        selections.append(args)
        return str(path), 'Images (*.png *.jpg *.jpeg)'
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', choose)
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a: ('測定図', True))
    editor.resize(400,100)
    assert not editor.insert_image_button.isHidden()
    assert editor.insert_image_button.geometry().bottom() < editor.viewportMargins().top()
    editor.insert_image_button.click()
    assert len(selections) == 1
    assert '![測定図](asset:' in editor.toPlainText()
    assert len(window.image_assets) == 1


def test_missing_asset_is_visible_and_caption_is_escaped(window):
    ident = 'a'*64
    missing = embed_report_images(render_markdown_to_html(f'![図](asset:{ident})'),{})
    assert '添付画像が見つかりません' in missing
    assets = {}
    ident = import_image(assets,picture())
    caption = '&lt;script&gt; &quot;証明書&quot;'
    markup = embed_report_images(f'<img alt="{caption}" src="asset:{ident}" />',assets)
    assert '<script>' not in markup
    assert caption in markup


def test_collect_and_prune_unreferenced_image_assets():
    id_a = 'a' * 64
    id_b = 'b' * 64
    id_c = 'c' * 64
    data = {
        'document_info': {'description_markdown': f'doc ![A](asset:{id_a})'},
        'variable_values': {
            'x': {
                'definition': 'no ref',
                'values': [{'description': f'point ![B](asset:{id_b})'}],
            }
        },
        'image_assets': {
            id_a: {'media_type': 'image/png', 'data': 'AAA'},
            id_b: {'media_type': 'image/png', 'data': 'BBB'},
            id_c: {'media_type': 'image/png', 'data': 'CCC'},
        },
    }

    assert collect_referenced_image_ids(data) == {id_a, id_b}
    removed = prune_unreferenced_image_assets(data)
    assert removed == [id_c]
    assert set(data['image_assets']) == {id_a, id_b}

    data['document_info']['description_markdown'] = ''
    data['variable_values']['x']['values'][0]['description'] = ''
    removed_all = prune_unreferenced_image_assets(data)
    assert sorted(removed_all) == [id_a, id_b]
    assert 'image_assets' not in data


def test_save_prunes_unreferenced_image_assets_from_archive_and_memory(window, tmp_path):
    import json
    import zipfile

    assets = {}
    img_a = QImage(20, 20, QImage.Format_RGB32)
    img_a.fill(0x112233)
    img_b = QImage(20, 20, QImage.Format_RGB32)
    img_b.fill(0x445566)
    id_a = import_image(assets, img_a)
    id_b = import_image(assets, img_b)

    project = {
        'variables': ['Y', 'x'],
        'result_variables': ['Y'],
        'last_equation': 'Y = x',
        'value_names': ['P1'],
        'value_count': 1,
        'variable_values': {
            'Y': {'type': 'result', 'unit': 'V', 'values': [{}]},
            'x': {
                'type': 'fixed',
                'unit': 'V',
                'definition': f'![A](asset:{id_a})',
                'values': [{'central_value': '1', 'description': f'![B](asset:{id_b})'}],
            },
        },
        'image_assets': assets,
    }
    assert window.load_data(project, show_message=False)

    path = tmp_path / 'pruned.cutp'
    window._write_save_data_to_path(path)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        assert f'images/{id_a}.png' in names
        assert f'images/{id_b}.png' in names
    assert set(window.image_assets) == {id_a, id_b}

    # Remove reference to B; before saving, in-memory image_assets stays intact.
    window.variable_values['x']['values'][0]['description'] = 'removed B'
    assert set(window.image_assets) == {id_a, id_b}

    window._write_save_data_to_path(path)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        assert f'images/{id_a}.png' in names
        assert f'images/{id_b}.png' not in names
        saved_json = json.loads(archive.read('project.json'))
        assert set(saved_json['image_assets']) == {id_a}
    assert list(window.image_assets) == [id_a]
    assert not window._check_modified()

    # Remove reference to A as well and save again.
    window.variable_values['x']['definition'] = 'removed A'
    window._write_save_data_to_path(path)
    with zipfile.ZipFile(path) as archive:
        assert not any(name.startswith('images/') for name in archive.namelist())
    assert 'image_assets' not in read_project(path)
    assert window.image_assets == {}
    assert not window._check_modified()
