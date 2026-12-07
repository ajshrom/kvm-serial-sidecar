"""Qt sidebar and background worker for explicit cloud vision requests."""

from typing import Callable, Optional

from PyQt5.QtCore import QEvent, QThread, Qt, pyqtSignal
from PyQt5.QtGui import QFont, QImage, QKeySequence, QPixmap
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QShortcut,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from kvm_serial.ai import (
    AIProviderConfig,
    AIProviderError,
    Conversation,
    OpenAICompatibleProvider,
)
from kvm_serial.ai_config import load_ai_config, save_ai_config
from kvm_serial.capture import CaptureAttachment


class AIWorker(QThread):
    chunk_received = pyqtSignal(str)
    request_completed = pyqtSignal(str)
    request_failed = pyqtSignal(str)

    def __init__(self, provider, messages):
        super().__init__()
        self.provider = provider
        self.messages = messages
        self.response_parts: list[str] = []

    def run(self):
        try:
            for chunk in self.provider.stream(
                self.messages,
                cancelled=self.isInterruptionRequested,
            ):
                self.response_parts.append(chunk)
                self.chunk_received.emit(chunk)
            if self.isInterruptionRequested():
                return
            self.request_completed.emit("".join(self.response_parts))
        except Exception as e:
            if not self.isInterruptionRequested():
                self.request_failed.emit(str(e))


class AISidebar(QWidget):
    def __init__(
        self,
        parent=None,
        provider_factory: Optional[Callable] = None,
    ):
        super().__init__(parent)
        self.provider_factory = provider_factory or self._default_provider
        config = load_ai_config()
        save_ai_config(config["system_prompt"])
        self.conversation = Conversation(system_prompt=config["system_prompt"])
        self.worker: Optional[AIWorker] = None
        self.response_text = ""
        self.chat_font_size = 11
        self.setMinimumWidth(320)

        layout = QVBoxLayout(self)

        header = QLabel("AI sidecar", self)
        header.setStyleSheet("font-weight: 600; font-size: 16px;")
        layout.addWidget(header)

        layout.addWidget(QLabel("System prompt (saved locally)", self))
        self.system_prompt = QTextEdit(self)
        self.system_prompt.setMaximumHeight(120)
        self.system_prompt.setPlainText(config["system_prompt"])
        self.system_prompt.textChanged.connect(self._save_system_prompt)
        layout.addWidget(self.system_prompt)

        self.chat_scroll = QScrollArea(self)
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chat_container = QWidget(self.chat_scroll)
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(0, 0, 0, 0)
        self.chat_layout.setSpacing(8)
        self.chat_layout.addStretch()
        self.chat_scroll.setWidget(self.chat_container)
        self.chat_scroll.installEventFilter(self)
        self.chat_scroll.viewport().installEventFilter(self)
        layout.addWidget(self.chat_scroll, 1)

        self.prompt = QTextEdit(self)
        self.prompt.setPlaceholderText("Ask a follow-up question...")
        self.prompt.setMaximumHeight(100)
        layout.addWidget(self.prompt)

        self.send_button = QPushButton("Send to Cloud", self)
        self.send_button.clicked.connect(self.submit)
        self.cancel_button = QPushButton("Cancel", self)
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setEnabled(False)
        controls = QHBoxLayout()
        controls.addWidget(self.send_button)
        controls.addWidget(self.cancel_button)
        layout.addLayout(controls)

        self.status = QLabel(
            "Captures and messages remain local until Send to Cloud is pressed.", self
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        footer = QHBoxLayout()
        clear_button = QPushButton("Clear", self)
        clear_button.clicked.connect(self.clear)
        new_button = QPushButton("New Conversation", self)
        new_button.clicked.connect(self.new_conversation)
        footer.addWidget(clear_button)
        footer.addWidget(new_button)
        layout.addLayout(footer)

        layout.addWidget(
            QLabel(
                "Research: unavailable for the configured provider in this build.",
                self,
            )
        )
        self._install_zoom_shortcuts()

    def _default_provider(self):
        return OpenAICompatibleProvider(AIProviderConfig.from_environment())

    def set_attachment(self, attachment: CaptureAttachment):
        capture_time = attachment.captured_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        self.conversation.add_user(
            f"Captured image ({attachment.image.width()}x{attachment.image.height()}) "
            f"at {capture_time}.",
            attachment.to_png_bytes(),
        )
        self._render_chat()
        self.status.setText("Capture added inline. It has not been transmitted.")

    def submit(self):
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, "AI", "Enter a message before sending.")
            return
        if self.worker is not None and self.worker.isRunning():
            return

        self.conversation.add_user(prompt)
        self._save_system_prompt()
        self._render_chat()
        self.prompt.clear()
        try:
            provider = self.provider_factory()
        except AIProviderError as e:
            QMessageBox.warning(self, "AI Configuration", str(e))
            self.conversation.messages.pop()
            self._render_chat()
            return

        self.response_text = ""
        self.worker = AIWorker(provider, self.conversation.api_messages())
        self.worker.chunk_received.connect(self._append_chunk)
        self.worker.request_completed.connect(self._completed)
        self.worker.request_failed.connect(self._failed)
        self.worker.finished.connect(self._thread_finished)
        self.worker.start()

        self.send_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText("Sending the inline conversation and captured images...")

    def _append_chunk(self, chunk):
        self.response_text += chunk
        self._render_chat(self.response_text)

    def _completed(self, text):
        if text:
            self.conversation.add_assistant(text)
            self.response_text = ""
            self._render_chat()
        self.status.setText("Response complete. Follow up, or attach a fresh capture.")

    def _failed(self, message):
        self.status.setText("The request failed.")
        QMessageBox.warning(self, "AI Request", message)

    def _thread_finished(self):
        self.send_button.setEnabled(True)
        self.cancel_button.setEnabled(False)

    def cancel(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
            self.status.setText("Cancelling; no automatic retry will be made.")
            self.cancel_button.setEnabled(False)

    def clear(self):
        self.prompt.clear()
        self.response_text = ""
        self.status.setText("Message editor cleared; conversation remains in memory.")

    def new_conversation(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
        self.conversation.clear()
        self._render_chat()
        self.prompt.clear()
        self.response_text = ""
        self.status.setText("New conversation. No history is retained.")

    def _save_system_prompt(self):
        prompt = self.system_prompt.toPlainText()
        self.conversation.system_prompt = prompt
        try:
            save_ai_config(prompt)
        except OSError as e:
            self.status.setText(f"Could not save local system prompt: {e}")

    def _render_chat(self, pending_response: str = ""):
        self._clear_chat_layout()
        for index, message in enumerate(self.conversation.messages):
            self.chat_layout.addWidget(self._create_message_card(index, message))

        if pending_response:
            self.chat_layout.addWidget(
                self._create_text_card("Assistant", pending_response, image=None)
            )
        self.chat_layout.addStretch()
        self.chat_scroll.verticalScrollBar().setValue(
            self.chat_scroll.verticalScrollBar().maximum()
        )

    def _clear_chat_layout(self):
        while self.chat_layout.count():
            item = self.chat_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _create_message_card(self, index, message):
        image = QImage.fromData(message.image_png) if message.image_png else None
        card = self._create_text_card(
            "You" if message.role == "user" else "Assistant",
            message.text,
            image,
        )
        if image is not None:
            actions = QHBoxLayout()
            up_button = QPushButton("Move up", card)
            up_button.clicked.connect(lambda _checked=False, i=index: self._move_image(i, -1))
            down_button = QPushButton("Move down", card)
            down_button.clicked.connect(lambda _checked=False, i=index: self._move_image(i, 1))
            delete_button = QPushButton("Delete", card)
            delete_button.clicked.connect(lambda _checked=False, i=index: self._delete_image(i))
            actions.addWidget(up_button)
            actions.addWidget(down_button)
            actions.addStretch()
            actions.addWidget(delete_button)
            card.layout().addLayout(actions)
        return card

    def _create_text_card(self, label: str, text: str, image):
        card = QFrame(self.chat_container)
        card.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(card)
        author = QLabel(label, card)
        author.setStyleSheet("font-weight: 600;")
        layout.addWidget(author)
        if text:
            body = QLabel(text, card)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            body.setTextFormat(Qt.PlainText)
            layout.addWidget(body)
        if image is not None and not image.isNull():
            preview = QLabel(card)
            pixmap = QPixmap.fromImage(image).scaledToWidth(
                360,
                Qt.TransformationMode.SmoothTransformation,
            )
            preview.setPixmap(pixmap)
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(preview)
        self._apply_chat_font(card)
        return card

    def _move_image(self, message_index: int, direction: int):
        if self.worker is not None and self.worker.isRunning():
            return
        self.conversation.move_image(message_index, direction)
        self._render_chat()
        self.status.setText("Capture order updated. It has not been transmitted.")

    def _delete_image(self, message_index: int):
        if self.worker is not None and self.worker.isRunning():
            return
        self.conversation.delete_image(message_index)
        self._render_chat()
        self.status.setText("Capture deleted from the pending conversation.")

    def _install_zoom_shortcuts(self):
        for sequence in ("Ctrl++", "Ctrl+="):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda delta=1: self._change_chat_font(delta))
        shortcut = QShortcut(QKeySequence("Ctrl+-"), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(lambda: self._change_chat_font(-1))

    def eventFilter(self, watched, event):
        if (
            event.type() == QEvent.Type.Wheel
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self._change_chat_font(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return True
        return False

    def _change_chat_font(self, delta: int):
        self.chat_font_size = min(24, max(9, self.chat_font_size + delta))
        self._apply_chat_font(self.chat_container)
        self._apply_chat_font(self.prompt)
        self._apply_chat_font(self.system_prompt)
        self.status.setText(f"Chat font size: {self.chat_font_size} pt")

    def _apply_chat_font(self, widget):
        font = widget.font() or QFont()
        font.setPointSize(self.chat_font_size)
        widget.setFont(font)
        for child in widget.findChildren(QLabel):
            child_font = child.font()
            child_font.setPointSize(self.chat_font_size)
            child.setFont(child_font)
