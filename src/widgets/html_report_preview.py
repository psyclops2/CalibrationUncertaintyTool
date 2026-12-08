"""HTML report preview widget backed by Chromium (QWebEngineView) with QTextEdit fallback."""
import html as html_lib
from pathlib import Path

from PySide6.QtCore import QTemporaryDir, QUrl
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QTextEdit, QVBoxLayout, QWidget

try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    _WEB_ENGINE_AVAILABLE = True
except ImportError:
    QWebEnginePage = None
    QWebEngineSettings = None
    QWebEngineView = None
    _WEB_ENGINE_AVAILABLE = False


if _WEB_ENGINE_AVAILABLE:
    class _PreviewPage(QWebEnginePage):
        """Locked-down QWebEnginePage that renders local report HTML without navigation."""

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class HtmlReportPreview(QWidget):
    """Display report HTML using Chromium so tab preview matches browser-exported HTML."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._html = ""
        self._plain_text = ""
        self._revision = 0
        self._directory = None
        self._html_path = None
        self._page = None
        self.web_view = None
        self._fallback_edit = None

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)

    @property
    def is_web_engine_active(self):
        return self.web_view is not None

    def _ensure_view(self):
        if self.web_view is not None or self._fallback_edit is not None:
            return

        if _WEB_ENGINE_AVAILABLE:
            directory = QTemporaryDir()
            if directory.isValid():
                self._directory = directory
                self._html_path = Path(directory.path()) / "report.html"
                view = QWebEngineView(self)
                page = _PreviewPage(view)
                for option in (
                    "JavascriptEnabled",
                    "LocalContentCanAccessRemoteUrls",
                    "LocalContentCanAccessFileUrls",
                ):
                    page.settings().setAttribute(
                        getattr(QWebEngineSettings.WebAttribute, option),
                        False,
                    )
                view.setPage(page)
                self._page = page
                self.web_view = view
                self._layout.addWidget(view)
                return

        edit = QTextEdit(self)
        edit.setReadOnly(True)
        self._fallback_edit = edit
        self._layout.addWidget(edit)

    def _render_current_html(self):
        self._ensure_view()
        if self.web_view is not None and self._html_path is not None:
            if not self._html:
                self.web_view.setUrl(QUrl("about:blank"))
                return
            try:
                self._html_path.write_text(self._html, encoding="utf-8")
            except OSError:
                self.web_view.setHtml(self._html)
                return
            self._revision += 1
            url = QUrl.fromLocalFile(str(self._html_path))
            url.setQuery(f"revision={self._revision}")
            self.web_view.setUrl(url)
        elif self._fallback_edit is not None:
            if self._plain_text is not None and not self._html:
                self._fallback_edit.setPlainText(self._plain_text)
            else:
                self._fallback_edit.setHtml(self._html)

    def setHtml(self, markup):
        self._html = markup or ""
        self._plain_text = None
        self._render_current_html()

    def setPlainText(self, text):
        text = text or ""
        self._plain_text = text
        escaped = html_lib.escape(text)
        self._html = (
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            f"<body><pre style=\"white-space:pre-wrap;font-family:sans-serif;\">{escaped}</pre></body></html>"
        ) if text else ""
        self._render_current_html()

    def clear(self):
        self._html = ""
        self._plain_text = ""
        if self.web_view is not None:
            self.web_view.setUrl(QUrl("about:blank"))
        elif self._fallback_edit is not None:
            self._fallback_edit.clear()

    def toHtml(self):
        return self._html

    def toPlainText(self):
        if self._plain_text is not None:
            return self._plain_text
        doc = QTextDocument()
        doc.setHtml(self._html)
        return doc.toPlainText()

    def setReadOnly(self, readonly):
        if self._fallback_edit is not None:
            self._fallback_edit.setReadOnly(readonly)
