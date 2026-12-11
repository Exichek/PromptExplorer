"""Настройка поставляемого вместе с приложением расширения Chrome."""

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QVBoxLayout

from ...browser_bridge import register_chrome_host
from ...paths import app_data_dir
from ..utils import theme_qss


class ChromeSetupDialog(QDialog):
    def __init__(self, theme, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Расширение Chrome")
        self.setStyleSheet(theme_qss(theme))
        self.resize(600, 440)
        self.bundle = (
            Path(sys.executable).parent
            if getattr(sys, "frozen", False)
            else Path(__file__).parents[4] / "dist/PromptExplorer"
        )
        layout = QVBoxLayout(self)
        hint = QLabel(
            "1. Нажмите «Настроить связь» — компонент уже включён в готовую сборку.\n\n2. Откройте chrome://extensions, включите «Режим разработчика» и нажмите «Загрузить распакованное расширение».\n\n3. Выберите папку chrome, которую откроет кнопка ниже. Закрепите расширение через значок пазла.\n\nЗатем на странице арта нажмите расширение → «Передать арт в приложение»."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.status = QLabel(
            "Связь настраивается только для текущего пользователя, без прав администратора."
        )
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.connect_button = QPushButton("Настроить связь с Chrome")
        self.connect_button.clicked.connect(self.configure)
        layout.addWidget(self.connect_button)
        folder = QPushButton("Открыть папку расширения")
        folder.clicked.connect(self.open_folder)
        layout.addWidget(folder)
        copy = QPushButton("Скопировать адрес chrome://extensions")
        copy.clicked.connect(lambda: QApplication.clipboard().setText("chrome://extensions"))
        layout.addWidget(copy)
        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        layout.addWidget(close)

    def configure(self):
        """Зарегистрировать собственный host в HKCU после нажатия пользователя."""
        try:
            register_chrome_host(self.bundle, app_data_dir())
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.status.setText("Не удалось настроить связь: " + str(exc))
            return
        self.status.setText(
            "Связь настроена. Теперь загрузите папку chrome на странице chrome://extensions."
        )

    def open_folder(self):
        folder = self.bundle / "browser-extension/chrome"
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))
        else:
            self.status.setText(
                "Папка расширения отсутствует. Нужен готовый архив приложения, распакованный целиком."
            )
