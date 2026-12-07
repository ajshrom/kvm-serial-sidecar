"""Qt sidebar and background worker for explicit cloud vision requests."""

import html
from typing import Callable, Optional

from PyQt5.QtCore import QThread, QUrl, pyqtSignal
from PyQt5.QtGui import QImage, QTextCursor, QTextDocument, QTextImageFormat
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextBrowser,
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

        self.response = QTextBrowser(self)
        self.response.setOpenExternalLinks(False)
        self.response.setOpenLinks(False)
        self.response.setPlaceholderText(
            "Captured images and conversation messages will appear here."
        )
        layout.addWidget(self.response, 1)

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
        self.response.clear()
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
        self.response.clear()
        cursor = self.response.textCursor()
        document = self.response.document()

        for index, message in enumerate(self.conversation.messages):
            label = "You" if message.role == "user" else "Assistant"
            cursor.insertHtml(
                f"<p><b>{html.escape(label)}</b>"
                f"<br>{html.escape(message.text).replace(chr(10), '<br>')}</p>"
            )
            if message.image_png is not None:
                resource_name = QUrl(f"sidecar://capture/{index}")
                image = QImage.fromData(message.image_png)
                document.addResource(
                    QTextDocument.ResourceType.ImageResource,
                    resource_name,
                    image,
                )
                image_format = QTextImageFormat()
                image_format.setName(resource_name.toString())
                display_width = min(420, image.width()) if not image.isNull() else 420
                image_format.setWidth(display_width)
                if not image.isNull() and image.width() > 0:
                    image_format.setHeight(display_width * image.height() / image.width())
                cursor.insertBlock()
                cursor.insertImage(image_format)
                cursor.insertBlock()

        if pending_response:
            cursor.insertHtml(
                "<p><b>Assistant</b><br>"
                f"{html.escape(pending_response).replace(chr(10), '<br>')}</p>"
            )
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.response.setTextCursor(cursor)
        self.response.ensureCursorVisible()
