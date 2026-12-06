"""Qt sidebar and background worker for explicit cloud vision requests."""

from typing import Callable, Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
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
    QUICK_PROMPTS = {
        "Custom question": "",
        "Explain": "Explain what is visible and highlight anything important.",
        "Troubleshoot": "Identify the likely problem and suggest safe diagnostic steps.",
        "Suggest next steps": "Suggest clear next steps based only on the visible evidence.",
    }

    def __init__(
        self,
        parent=None,
        provider_factory: Optional[Callable] = None,
    ):
        super().__init__(parent)
        self.provider_factory = provider_factory or self._default_provider
        self.conversation = Conversation()
        self.attachment: Optional[CaptureAttachment] = None
        self.worker: Optional[AIWorker] = None
        self.response_text = ""
        self.setMinimumWidth(320)

        layout = QVBoxLayout(self)

        header = QLabel("AI sidecar", self)
        header.setStyleSheet("font-weight: 600; font-size: 16px;")
        layout.addWidget(header)

        self.capture_preview = QLabel("No capture attached", self)
        self.capture_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.capture_preview.setMinimumHeight(140)
        self.capture_preview.setStyleSheet("border: 1px solid palette(mid); background: black;")
        layout.addWidget(self.capture_preview)

        self.capture_status = QLabel("Capture only an explicitly selected image.", self)
        self.capture_status.setWordWrap(True)
        layout.addWidget(self.capture_status)

        self.include_capture = QCheckBox("Include this capture on the next send", self)
        self.include_capture.setEnabled(False)
        layout.addWidget(self.include_capture)

        self.quick_prompt = QComboBox(self)
        self.quick_prompt.addItems(list(self.QUICK_PROMPTS))
        layout.addWidget(self.quick_prompt)

        self.prompt = QTextEdit(self)
        self.prompt.setPlaceholderText("Ask a question about the selected capture...")
        self.prompt.setMaximumHeight(120)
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

        self.response = QTextBrowser(self)
        self.response.setOpenExternalLinks(False)
        self.response.setOpenLinks(False)
        self.response.setPlaceholderText("The streamed model response will appear here.")
        layout.addWidget(self.response, 1)

        self.status = QLabel("Nothing has been transmitted.", self)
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
        self.attachment = attachment
        preview = attachment.image.scaled(
            520,
            180,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.capture_preview.setPixmap(preview)
        self.capture_status.setText(
            "Captured "
            f"{attachment.captured_at.astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')} "
            f"at {attachment.image.width()}x{attachment.image.height()} pixels. "
            "The image is local until Send is pressed."
        )
        self.include_capture.setEnabled(True)
        self.include_capture.setChecked(True)

    def submit(self):
        prompt = self.prompt.toPlainText().strip()
        quick_prompt = self.QUICK_PROMPTS[self.quick_prompt.currentText()]
        if quick_prompt:
            prompt = f"{quick_prompt}\n\n{prompt}".strip()
        if not prompt and not self.conversation.messages:
            QMessageBox.warning(self, "AI", "Enter a question before sending.")
            return
        if self.worker is not None and self.worker.isRunning():
            return

        image_png = None
        if self.attachment is not None and self.include_capture.isChecked():
            try:
                image_png = self.attachment.to_png_bytes()
            except ValueError as e:
                QMessageBox.warning(self, "AI", str(e))
                return

        self.conversation.add_user(prompt, image_png)
        try:
            provider = self.provider_factory()
        except AIProviderError as e:
            QMessageBox.warning(self, "AI Configuration", str(e))
            self.conversation.messages.pop()
            return

        self.response_text = ""
        self.response.clear()
        self.worker = AIWorker(provider, self.conversation.api_messages())
        self.worker.chunk_received.connect(self._append_chunk)
        self.worker.request_completed.connect(self._completed)
        self.worker.request_failed.connect(self._failed)
        self.worker.finished.connect(self._thread_finished)
        self.worker.start()

        self.send_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.include_capture.setChecked(False)
        self.status.setText("Sending the explicitly selected image and prompt...")

    def _append_chunk(self, chunk):
        self.response_text += chunk
        self.response.setMarkdown(self.response_text)

    def _completed(self, text):
        if text:
            self.conversation.add_assistant(text)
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
        self.response.clear()
        self.response_text = ""
        self.status.setText("Editor and response cleared; conversation remains in memory.")

    def new_conversation(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
        self.conversation.clear()
        self.clear()
        self.status.setText("New conversation. No history is retained.")
