"""Выбрать способ импорта Civitai и подготовить черновик для редактора."""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...browser_helper import write_helper_page
from ...civitai import ImportedPrompt, image_link, parse_import, read_import_file
from ...paths import app_data_dir
from ..civitai_loader import CivitaiLoader
from ..utils import theme_qss


class MetadataPasteEdit(QPlainTextEdit):
    """Сохранить скрытый JSON из HTML Copy All вместе с видимым текстом."""

    def __init__(self):
        super().__init__()
        self.metadata_html = ""
        self.textChanged.connect(self._edited)

    def _edited(self):
        self.metadata_html = ""

    def insertFromMimeData(self, source):
        # HTML относится ко всему Copy All, поэтому вставка заменяет старое содержимое.
        self.setPlainText(source.text())
        self.metadata_html = source.html() if source.hasHtml() else ""


class CivitaiImportDialog(QDialog):
    """Загрузить данные без автоматического сохранения и изменения коллекции."""

    def __init__(self, icon, theme, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.setWindowTitle("Импорт с Civitai")
        self.setWindowIcon(icon)
        self.setStyleSheet(theme_qss(theme))
        self.resize(680, 520)
        self.draft: ImportedPrompt | None = None
        layout = QVBoxLayout(self)
        hint = QLabel(
            "Вставьте JSON из помощника или откройте файл. Проверьте заполненную форму перед сохранением."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.tabs = QTabWidget()
        link_page, copy_page = QWidget(), QWidget()
        link_layout, copy_layout = QVBoxLayout(link_page), QVBoxLayout(copy_page)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://civitai.red/images/123")
        self.include_preview = QCheckBox("Загрузить превью вместе с метаданными")
        self.include_preview.setChecked(True)
        link_layout.addWidget(QLabel("Ссылка на изображение:"))
        link_layout.addWidget(self.url)
        link_layout.addWidget(self.include_preview)
        self.use_session = QCheckBox("Войти в Civitai и импортировать через сессию приложения")
        self.use_session.setChecked(False)
        link_layout.addWidget(self.use_session)
        access_hint = QLabel(
            "Публичный API не требует входа. Вход через приложение включается отдельно; для JSON он не нужен."
        )
        access_hint.setWordWrap(True)
        link_layout.addWidget(access_hint)
        link_layout.addStretch()
        self.paste = QPushButton("Вставить из буфера обмена")
        self.open_file = QPushButton("Открыть JSON-файл")
        self.open_file.clicked.connect(self.choose_json_file)
        self.text = MetadataPasteEdit()
        self.text.setPlaceholderText(
            "На сайте: Generation data → Copy All. Здесь: Ctrl+V или кнопка выше."
        )
        self.paste.clicked.connect(
            lambda: self.text.insertFromMimeData(QApplication.clipboard().mimeData())
        )
        self.copy_url = QLineEdit()
        self.copy_url.setPlaceholderText("Ссылка на источник · необязательно")
        self.resolve_names = QCheckBox("Уточнить названия моделей и LoRA через API")
        self.resolve_names.setChecked(True)
        self.copy_preview = QCheckBox("Загрузить превью, если источник передал ссылку на картинку")
        self.copy_preview.setChecked(True)
        import_buttons = QHBoxLayout()
        import_buttons.addWidget(self.paste)
        import_buttons.addWidget(self.open_file)
        copy_layout.addLayout(import_buttons)
        copy_layout.addWidget(self.text)
        copy_layout.addWidget(self.copy_url)
        copy_layout.addWidget(self.resolve_names)
        copy_layout.addWidget(self.copy_preview)
        copy_hint = QLabel(
            "COPY ALL может не включать модель и LoRA. Для полного переноса ресурсов используйте помощник ниже."
        )
        copy_hint.setWordWrap(True)
        copy_layout.addWidget(copy_hint)
        self.helper_button = QPushButton("Помощник для браузера · модель и LoRA")
        self.helper_button.clicked.connect(self.open_browser_helper)
        copy_layout.addWidget(self.helper_button)
        self.tabs.addTab(link_page, "По ссылке")
        self.tabs.addTab(copy_page, "Copy All / JSON")
        self.tabs.setCurrentIndex(1)
        layout.addWidget(self.tabs)
        self.status = QLabel("")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Заполнить форму")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        self.buttons.accepted.connect(self.prepare)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.loader = CivitaiLoader(self)
        self.loader.loaded.connect(self._loaded)
        self.loader.failed.connect(self._failed)
        self.loader.progress.connect(self.status.setText)

    def prepare(self):
        """Загрузить ссылку или локально разобрать вставленные данные."""
        try:
            if self.tabs.currentIndex() == 0:
                source_url, _ = image_link(self.url.text())
                if self.use_session.isChecked():
                    from .civitai_browser import CivitaiBrowserDialog

                    browser = CivitaiBrowserDialog(source_url, self.theme, self)
                    try:
                        if browser.exec() == QDialog.Accepted and browser.draft is not None:
                            self._busy(True)
                            self.loader.start_paste(
                                browser.draft, include_preview=self.include_preview.isChecked()
                            )
                    finally:
                        browser.deleteLater()
                    return
                self._busy(True)
                self.loader.start(self.url.text(), self.include_preview.isChecked())
            else:
                result = parse_import(
                    self.text.toPlainText(),
                    html=self.text.metadata_html,
                    source_url=self.copy_url.text(),
                )
                if self.resolve_names.isChecked() or (
                    self.copy_preview.isChecked() and result.preview_url
                ):
                    self._busy(True)
                    self.loader.start_paste(
                        result,
                        include_preview=self.copy_preview.isChecked(),
                        resolve_names=self.resolve_names.isChecked(),
                    )
                else:
                    self._loaded(result)
        except ValueError as exc:
            self._failed(str(exc))

    def _busy(self, busy):
        self.tabs.setEnabled(not busy)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not busy)

    def choose_json_file(self):
        """Загрузить файл в форму; отмена или ошибка сохраняет текущий ввод."""
        path, _ = QFileDialog.getOpenFileName(self, "Открыть данные арта", "", "JSON (*.json)")
        if not path:
            return
        try:
            text = read_import_file(path)
        except (OSError, ValueError) as exc:
            self.status.setText("Не удалось открыть JSON: " + str(exc))
            return
        self.text.setPlainText(text)
        self.copy_url.clear()
        self.status.setText(f"Файл «{Path(path).name}» загружен. Нажмите «Заполнить форму».")

    def open_browser_helper(self):
        """Открыть локальную страницу установки закладки по явному нажатию кнопки."""
        try:
            path = write_helper_page(app_data_dir())
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
                raise OSError("Не удалось открыть браузер. Страница помощника: " + str(path))
        except OSError as exc:
            QMessageBox.warning(self, "Помощник для браузера", str(exc))

    def _loaded(self, result):
        self.draft = result
        self._busy(False)
        self.accept()

    def _failed(self, message):
        self.status.setText(message)
        self._busy(False)

    def reject(self):
        self.loader.cancel()
        super().reject()
