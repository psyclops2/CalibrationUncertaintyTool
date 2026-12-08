"""Show the pages produced by the HTML print engine in the report tab."""
from pathlib import Path

from PySide6.QtCore import (QBuffer, QEvent, QIODevice, QMarginsF, QPointF, QSignalBlocker,
                            QTemporaryDir, Qt, QUrl, Signal)
from PySide6.QtGui import QGuiApplication, QPageLayout, QPageSize
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QSpinBox, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from src.utils.ui_translation import tr_ui


class ZoomablePdfView(QPdfView):
    zoom_requested = Signal(float, QPointF)
    viewport_resized = Signal()

    def effective_zoom(self):
        mode = self.zoomMode()
        if mode == QPdfView.ZoomMode.Custom or not self.document().pageCount():
            return self.zoomFactor()
        # In fit modes QPdfView computes a scale without changing zoomFactor().
        page = max(0, min(self.document().pageCount() - 1, self.pageNavigator().currentPage()))
        page_size = self.document().pagePointSize(page)
        pixels_per_point = QGuiApplication.primaryScreen().logicalDotsPerInch() / 72
        viewport = self.viewport().size()
        margins = self.documentMargins()
        width = (viewport.width() - margins.left() - margins.right()) / (page_size.width() * pixels_per_point)
        if mode == QPdfView.ZoomMode.FitToWidth:
            return width
        height = (viewport.height() - self.pageSpacing()) / (page_size.height() * pixels_per_point)
        return min(width, height)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = event.angleDelta().y() / 120
            if not steps:
                steps = event.pixelDelta().y() / 120
            if steps and self.document().pageCount():
                self.zoom_requested.emit(1.1 ** steps, event.position())
            event.accept()
            return
        super().wheelEvent(event)

    def viewportEvent(self, event):
        handled = super().viewportEvent(event)
        if event.type() == QEvent.Type.Resize:
            self.viewport_resized.emit()
        return handled


class PrintPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._requested_html = None
        self._active_html = None
        self._revision = 0
        self._page = None
        self.document = QPdfDocument(self)
        self._pdf_data = QBuffer(self)
        self.view = ZoomablePdfView(self)
        self.view.setDocument(self.document)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView)

        self.zoom = QComboBox()
        self.zoom.addItem('', QPdfView.ZoomMode.FitInView)
        self.zoom.addItem('', QPdfView.ZoomMode.FitToWidth)
        self.zoom.addItem('', QPdfView.ZoomMode.Custom)
        self.zoom.currentIndexChanged.connect(self._change_zoom_mode)
        self.zoom_percent = QSpinBox()
        self.zoom_percent.setRange(10, 400)
        self.zoom_percent.setSuffix('%')
        self.zoom_percent.setValue(100)
        self.zoom_percent.setKeyboardTracking(False)
        self.zoom_percent.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.zoom_percent.valueChanged.connect(self._set_zoom_percent)
        self.zoom_out = QToolButton(text='−')
        self.zoom_in = QToolButton(text='+')
        self.zoom_out.clicked.connect(lambda: self._step_zoom(1 / 1.1))
        self.zoom_in.clicked.connect(lambda: self._step_zoom(1.1))
        self.view.zoom_requested.connect(self._step_zoom)
        self.view.viewport_resized.connect(self._update_zoom_percent)
        self._set_zoom_enabled(False)
        tools = QHBoxLayout()
        for widget in (self.zoom, self.zoom_out, self.zoom_percent, self.zoom_in):
            tools.addWidget(widget)
        tools.addStretch()
        self._status = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self._status.setWordWrap(True)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._status)
        self._stack.addWidget(self.view)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(tools)
        layout.addWidget(self._stack)
        self.retranslate_ui()

    def retranslate_ui(self):
        self.zoom.setItemText(0, tr_ui('ページ全体'))
        self.zoom.setItemText(1, tr_ui('ページ幅に合わせる'))
        self.zoom.setItemText(2, tr_ui('自由倍率'))
        self.zoom_percent.setAccessibleName(tr_ui('プレビューの倍率'))
        self.zoom_out.setToolTip(tr_ui('縮小'))
        self.zoom_in.setToolTip(tr_ui('拡大'))
        self.zoom_out.setAccessibleName(self.zoom_out.toolTip())
        self.zoom_in.setAccessibleName(self.zoom_in.toolTip())

    def _set_zoom_enabled(self, enabled):
        for widget in (self.zoom, self.zoom_out, self.zoom_percent, self.zoom_in):
            widget.setEnabled(enabled)

    def _change_zoom_mode(self):
        mode = self.zoom.currentData()
        if mode == QPdfView.ZoomMode.Custom:
            self._set_zoom_percent(round(self.view.effective_zoom() * 100))
        else:
            self.view.setZoomMode(mode)
            self._update_zoom_percent()

    def _update_zoom_percent(self):
        if self.document.pageCount():
            with QSignalBlocker(self.zoom_percent):
                self.zoom_percent.setValue(round(self.view.effective_zoom() * 100))

    def _step_zoom(self, multiplier, anchor=None):
        self._set_zoom_percent(round(self.view.effective_zoom() * multiplier * 100), anchor)

    def _set_zoom_percent(self, percent, anchor=None):
        if not self.document.pageCount():
            return
        percent = min(self.zoom_percent.maximum(), max(self.zoom_percent.minimum(), percent))
        previous = self.view.effective_zoom()
        anchor = anchor if anchor is not None else self.view.viewport().rect().center()
        scroller = self.view.verticalScrollBar()
        position = scroller.value() + anchor.y()
        with QSignalBlocker(self.zoom):
            self.zoom.setCurrentIndex(self.zoom.findData(QPdfView.ZoomMode.Custom))
        self.view.setZoomFactor(percent / 100)
        self.view.setZoomMode(QPdfView.ZoomMode.Custom)
        if previous > 0:
            scroller.setValue(round(position * (percent / 100) / previous - anchor.y()))
        self._update_zoom_percent()

    def set_html(self, markup):
        if self._requested_html == markup:
            return
        self._requested_html = markup
        self.document.close()
        self._show_status('印刷プレビューを生成中…')
        if self._active_html is None:
            self._start()

    def clear(self):
        self._requested_html = None
        self.document.close()
        self._show_status('')

    def _show_status(self, message):
        self._status.setText(tr_ui(message) if message else '')
        self._stack.setCurrentWidget(self._status)
        self._set_zoom_enabled(False)

    def _start(self):
        if self._page is None:
            self._directory = QTemporaryDir()
            if not self._directory.isValid():
                self._requested_html = None
                self._show_status('印刷プレビューを生成できません。')
                return
            folder = Path(self._directory.path())
            self._html_path = folder / 'preview.html'
            self._pdf_path = folder / 'preview.pdf'
            self._page = QWebEnginePage(self)
            for option in ('JavascriptEnabled', 'LocalContentCanAccessRemoteUrls', 'LocalContentCanAccessFileUrls'):
                self._page.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute, option), False)
            self._page.loadFinished.connect(self._html_loaded)
            self._page.pdfPrintingFinished.connect(self._pdf_printed)
        self._active_html = self._requested_html
        try:
            self._html_path.write_text(self._active_html, encoding='utf-8')
        except OSError:
            self._finish(False)
            return
        self._revision += 1
        url = QUrl.fromLocalFile(str(self._html_path))
        url.setQuery(f'revision={self._revision}')
        self._page.load(url)

    def _html_loaded(self, success):
        if success and self._active_html == self._requested_html:
            # Match the certificate's default @page margins for the print engine.
            layout = QPageLayout(QPageSize(QPageSize.PageSizeId.A4),
                                 QPageLayout.Orientation.Portrait, QMarginsF(17, 17, 17, 18),
                                 QPageLayout.Unit.Millimeter)
            self._page.printToPdf(str(self._pdf_path), layout)
        else:
            self._finish(False)

    def _pdf_printed(self, _path, success):
        self._finish(success)

    def _finish(self, success):
        completed = self._active_html
        self._active_html = None
        if self._requested_html is None:
            return
        if completed != self._requested_html:
            self._start()
            return
        if success:
            try:
                self._pdf_data.close()
                self._pdf_data.setData(self._pdf_path.read_bytes())
                self._pdf_data.open(QIODevice.OpenModeFlag.ReadOnly)
                self.document.load(self._pdf_data)
            except OSError:
                success = False
        if success and self.document.status() == QPdfDocument.Status.Ready:
            self._stack.setCurrentWidget(self.view)
            self._set_zoom_enabled(True)
            self._update_zoom_percent()
        else:
            self._requested_html = None
            self._show_status('印刷プレビューを生成できません。')
