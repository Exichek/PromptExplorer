from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...civitai import ImportedPrompt
from ...metadata import GENERATION_FIELDS
from ...models import Prompt
from ..image_preview import ImagePreview
from ..utils import theme_qss


class PromptDialog(QDialog):
    """Редактор промта, в котором обязательно только название."""

    def __init__(
        self,
        types: list[str],
        icon: QIcon,
        theme: str,
        existing: Prompt | None = None,
        *,
        imported: ImportedPrompt | None = None,
    ):
        super().__init__()

        self.setWindowTitle("Редактировать промт" if existing else "Новый промт")
        self.setWindowIcon(icon)
        self.setStyleSheet(theme_qss(theme))

        self.type = QComboBox()
        self.type.setEditable(True)
        self.type.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.type.setMaxVisibleItems(12)
        self.type.addItems(types)
        self.type.setCurrentIndex(-1)

        completer = QCompleter(self.type.model(), self.type)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        self.type.setCompleter(completer)

        self.name = QLineEdit()
        self.model = QLineEdit()

        self.lora = QPlainTextEdit()
        self.description = QPlainTextEdit()
        self.positive = QPlainTextEdit()
        self.negative = QPlainTextEdit()

        self.lora.setMinimumHeight(90)
        self.description.setMinimumHeight(110)
        self.positive.setMinimumHeight(170)
        self.negative.setMinimumHeight(170)

        self.name.setPlaceholderText("Пример: Dragon")
        self.type.setPlaceholderText("Необязательно — Без категории")
        self.model.setPlaceholderText("Необязательно, например SDXL")

        self.lora.setPlaceholderText("Построчно или через запятую: style:0.4 или <lora:style:0.4>")
        self.description.setPlaceholderText("Описание: чтобы не запутаться, что это за промт")
        self.positive.setPlaceholderText("Positive: ключевые слова/теги, описание сцены")
        self.negative.setPlaceholderText("Negative: что исключить")

        form = QFormLayout()
        form.addRow("Название *:", self.name)
        form.addRow("Категория:", self.type)
        form.addRow("Модель:", self.model)
        form.addRow("LoRA:", self.lora)
        form.addRow("Описание:", self.description)
        form.addRow("Positive:", self.positive)
        form.addRow("Negative:", self.negative)
        metadata_group = QGroupBox("Параметры генерации · необязательно")
        metadata_group.setObjectName("MetadataEditor")
        metadata_grid = QGridLayout(metadata_group)
        self.metadata_inputs = {}
        for index, (key, caption, placeholder) in enumerate(GENERATION_FIELDS):
            field = QWidget()
            field_layout = QVBoxLayout(field)
            field_layout.setContentsMargins(0, 0, 0, 0)
            label = QLabel(caption)
            label.setObjectName("MetadataCaption")
            control = QLineEdit()
            control.setObjectName("MetadataInput")
            control.setPlaceholderText(placeholder)
            label.setBuddy(control)
            field_layout.addWidget(label)
            field_layout.addWidget(control)
            self.metadata_inputs[key] = control
            metadata_grid.addWidget(field, index // 2, index % 2)
        form.addRow(metadata_group)
        known = set(self.metadata_inputs)
        self._extra_metadata = (
            {k: v for k, v in existing.metadata.items() if k not in known} if existing else {}
        )

        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText("Сохранить")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        self.buttons.accepted.connect(self._validate_then_accept)
        self.buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        hint = QLabel("Обязательно только название. Остальное можно заполнить позже.")
        hint.setWordWrap(True)
        hint.setObjectName("Hint")
        root.addWidget(hint)
        fields = QWidget()
        fields.setLayout(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(fields)
        row = QHBoxLayout()
        row.addWidget(scroll, 1)
        self.preview_data = imported.preview if imported else None
        if imported:
            self.setWindowTitle("Проверить импорт с Civitai")
            self.import_preview = ImagePreview()
            self.import_preview.set_image(self.preview_data)
            self.import_preview.image_selected.connect(self._set_preview)
            self.import_preview.remove_requested.connect(lambda: self._set_preview(None))
            row.addWidget(self.import_preview)
            if imported.warnings:
                hint.setText("Проверьте импорт. " + " ".join(imported.warnings))
            else:
                hint.setText("Проверьте импорт. Запись появится в коллекции после сохранения.")
        root.addLayout(row)
        root.addWidget(self.buttons)
        self.setMinimumWidth(500)
        self.resize(700, 720)
        if imported:
            self.resize(940, 760)
        save_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        save_shortcut.activated.connect(self._validate_then_accept)

        self.prompt_id: int | None = None
        if existing:
            self.prompt_id = existing.id
            self.name.setText(existing.name)
            self.type.setCurrentText(existing.type)
            self.model.setText(existing.model)
            self.lora.setPlainText(existing.lora)
            self.description.setPlainText(existing.description)
            self.positive.setPlainText(existing.positive)
            self.negative.setPlainText(existing.negative)
            for key, control in self.metadata_inputs.items():
                control.setText(existing.metadata.get(key, ""))
        elif imported:
            self.name.setText(imported.name)
            self.model.setText(imported.model)
            self.lora.setPlainText(imported.lora)
            self.positive.setPlainText(imported.positive)
            self.negative.setPlainText(imported.negative)
            self._extra_metadata = {k: v for k, v in imported.metadata.items() if k not in known}
            for key, control in self.metadata_inputs.items():
                control.setText(imported.metadata.get(key, ""))
        self._initial_data = self.data()
        self._initial_preview = self.preview_data

    def _set_preview(self, data):
        self.preview_data = data
        self.import_preview.set_image(data)

    def reject(self) -> None:
        """Предупредить о потере несохранённых изменений при закрытии редактора."""
        if self.data() != self._initial_data or self.preview_data != self._initial_preview:
            answer = QMessageBox.question(
                self,
                "Несохранённые изменения",
                "Закрыть редактор без сохранения?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        super().reject()

    def _validate_then_accept(self) -> None:
        if not self.name.text().strip():
            QMessageBox.warning(self, "Проверьте поля", "Укажите название промта.")
            return
        self.accept()

    def data(self) -> dict[str, Any]:
        return {
            "type_name": self.type.currentText().strip(),
            "name": self.name.text().strip(),
            "model": self.model.text().strip(),
            "lora": self.lora.toPlainText().strip(),
            "description": self.description.toPlainText().strip(),
            "positive": self.positive.toPlainText().strip(),
            "negative": self.negative.toPlainText().strip(),
            "metadata": {
                **self._extra_metadata,
                **{
                    key: control.text().strip()
                    for key, control in self.metadata_inputs.items()
                    if control.text().strip()
                },
            },
        }
