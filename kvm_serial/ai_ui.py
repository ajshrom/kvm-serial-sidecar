"""Qt sidebar and background worker for explicit cloud vision requests."""

from typing import Callable, Optional
from pathlib import Path

from PyQt5.QtCore import QEvent, QThread, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QFont, QImage, QKeySequence, QPixmap, QTextCursor
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QFileDialog,
    QScrollArea,
    QShortcut,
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
from kvm_serial.ai_session import (
    load_session,
    save_html,
    save_session,
    session_path,
    snapshot_messages,
)
from kvm_serial.capture import CaptureAttachment


class AIWorker(QThread):
    chunk_received = pyqtSignal(str)
    request_completed = pyqtSignal(str)
    request_failed = pyqtSignal(str)

    def __init__(self, provider, conversation):
        super().__init__()
        self.provider = provider
        self.conversation = conversation
        self.response_parts: list[str] = []

    def run(self):
        try:
            for chunk in self.provider.stream(
                self.conversation.api_messages(),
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


class SessionSaveWorker(QThread):
    save_completed = pyqtSignal(str)
    save_failed = pyqtSignal(str)

    def __init__(
        self,
        path: Path,
        system_prompt: str,
        messages,
        partial_response: str = "",
        export_html: bool = False,
    ):
        super().__init__()
        self.path = path
        self.system_prompt = system_prompt
        self.messages = snapshot_messages(messages)
        self.partial_response = partial_response
        self.export_html = export_html

    def run(self):
        try:
            if self.export_html:
                save_html(
                    self.path,
                    self.system_prompt,
                    self.messages,
                    self.partial_response,
                )
            else:
                save_session(
                    self.path,
                    self.system_prompt,
                    self.messages,
                    self.partial_response,
                )
            self.save_completed.emit(str(self.path))
        except Exception as e:
            self.save_failed.emit(str(e))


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
        self.session_file = session_path()
        try:
            restored = load_session(self.session_file)
        except (OSError, ValueError):
            restored = None
        self.conversation = restored or Conversation(system_prompt=config["system_prompt"])
        self.worker: Optional[AIWorker] = None
        self.response_text = ""
        self.chat_font_size = 11
        self.streaming_browser: Optional[QTextBrowser] = None
        self.cancel_requested = False
        self.response_completed = False
        self.new_conversation_pending = False
        self._autosave_worker: Optional[SessionSaveWorker] = None
        self._autosave_dirty = False
        self._export_worker: Optional[SessionSaveWorker] = None
        self.stream_update_timer = QTimer(self)
        self.stream_update_timer.setSingleShot(True)
        self.stream_update_timer.setInterval(40)
        self.stream_update_timer.timeout.connect(self._render_streaming_response)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(1500)
        self.autosave_timer.timeout.connect(self._save_session_now)
        self.setMinimumWidth(320)

        layout = QVBoxLayout(self)

        header = QLabel("AI sidecar", self)
        header.setStyleSheet("font-weight: 600; font-size: 16px;")
        layout.addWidget(header)

        layout.addWidget(QLabel("System prompt (saved locally)", self))
        self.system_prompt = QTextEdit(self)
        self.system_prompt.setMaximumHeight(120)
        self.system_prompt.setPlainText(self.conversation.system_prompt)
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
        self.follow_output = True
        self.chat_scroll.verticalScrollBar().valueChanged.connect(self._on_chat_scroll)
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
        save_button = QPushButton("Save Chat", self)
        save_button.clicked.connect(self.export_chat)
        new_button = QPushButton("New Conversation", self)
        new_button.clicked.connect(self.new_conversation)
        footer.addWidget(save_button)
        footer.addWidget(new_button)
        layout.addLayout(footer)

        jump_button = QPushButton("↓ Latest", self)
        jump_button.clicked.connect(self.scroll_to_bottom)
        layout.addWidget(jump_button)

        layout.addWidget(
            QLabel(
                "Research: unavailable for the configured provider in this build.",
                self,
            )
        )
        self._install_zoom_shortcuts()
        self._render_chat()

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
        self._schedule_autosave()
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
        response_snapshot = Conversation(
            system_prompt=self.conversation.system_prompt,
            max_messages=self.conversation.max_messages,
            max_text_characters=self.conversation.max_text_characters,
            max_images=self.conversation.max_images,
            messages=snapshot_messages(self.conversation.messages),
        )
        self.cancel_requested = False
        self.response_completed = False
        self.worker = AIWorker(provider, response_snapshot)
        self.worker.chunk_received.connect(self._append_chunk)
        self.worker.request_completed.connect(self._completed)
        self.worker.request_failed.connect(self._failed)
        self.worker.finished.connect(self._thread_finished)
        self.worker.start()

        self.send_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText("Sending the inline conversation and captured images...")
        self._render_chat()
        self._schedule_autosave()

    def _append_chunk(self, chunk):
        self.response_text += chunk
        if not self.stream_update_timer.isActive():
            self.stream_update_timer.start()

    def _completed(self, text):
        self.stream_update_timer.stop()
        if text:
            self.conversation.add_assistant(text)
            self.response_text = ""
            self._finalize_stream_card(text)
        self.response_completed = True
        self._schedule_autosave()
        self.status.setText("Response complete. Follow up, or attach a fresh capture.")

    def _failed(self, message):
        self.status.setText("The request failed.")
        QMessageBox.warning(self, "AI Request", message)

    def _thread_finished(self):
        self.send_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if not self.response_completed and self.response_text:
            self.conversation.add_assistant(self.response_text)
            partial = self.response_text
            self.response_text = ""
            self._finalize_stream_card(partial)
            self.status.setText("Partial response retained. Add a follow-up or edit the request.")
            self._schedule_autosave()
        if self.new_conversation_pending:
            self.new_conversation_pending = False
            self._clear_conversation()

    def cancel(self):
        if self.worker is not None and self.worker.isRunning():
            self.cancel_requested = True
            self.worker.requestInterruption()
            self.status.setText("Cancelling; no automatic retry will be made.")
            self.cancel_button.setEnabled(False)

    def new_conversation(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
            self.cancel_requested = True
            self.new_conversation_pending = True
            self.status.setText("Stopping the response, then starting a new conversation...")
            return
        self._clear_conversation()

    def _clear_conversation(self):
        self.conversation.clear()
        self._render_chat()
        self.prompt.clear()
        self.response_text = ""
        self.streaming_browser = None
        self.status.setText("New conversation. No history is retained.")
        self._schedule_autosave()

    def _save_system_prompt(self):
        prompt = self.system_prompt.toPlainText()
        self.conversation.system_prompt = prompt
        try:
            save_ai_config(prompt)
            self._schedule_autosave()
        except OSError as e:
            self.status.setText(f"Could not save local system prompt: {e}")

    def _render_chat(self, pending_response: str = ""):
        self._clear_chat_layout()
        for index, message in enumerate(self.conversation.messages):
            self.chat_layout.addWidget(self._create_message_card(index, message))

        if pending_response or (self.worker is not None and self.worker.isRunning()):
            card = self._create_text_card("Assistant", "", image=None)
            self.streaming_browser = card.body_browser
            self.chat_layout.addWidget(card)
            self.rendered_response_length = 0
            if pending_response:
                self.streaming_browser.setPlainText(pending_response)
                self.rendered_response_length = len(pending_response)
        else:
            self.streaming_browser = None
        self.chat_layout.addStretch()
        self.scroll_to_bottom()

    def _render_streaming_response(self):
        if self.streaming_browser is None:
            self._render_chat(self.response_text)
            return
        new_text = self.response_text[self.rendered_response_length :]
        cursor = self.streaming_browser.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(new_text)
        self.rendered_response_length = len(self.response_text)
        self._resize_text_browser(self.streaming_browser)
        if self.follow_output:
            self.scroll_to_bottom()
        self._schedule_autosave()

    def _finalize_stream_card(self, text):
        if self.streaming_browser is None:
            self._render_chat(text)
            return
        self.streaming_browser.setMarkdown(text)
        self._resize_text_browser(self.streaming_browser)
        self.streaming_browser = None
        if self.follow_output:
            self.scroll_to_bottom()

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
            body = self._create_text_browser(text, markdown=label == "Assistant", parent=card)
            layout.addWidget(body)
            card.body_browser = body
        else:
            card.body_browser = self._create_text_browser(
                "", markdown=label == "Assistant", parent=card
            )
            layout.addWidget(card.body_browser)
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

    def _create_text_browser(self, text, markdown, parent):
        body = QTextBrowser(parent)
        body.setOpenExternalLinks(False)
        body.setOpenLinks(False)
        body.setFrameShape(QFrame.Shape.NoFrame)
        body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body.document().setDefaultStyleSheet(
            "pre, code { font-family: monospace; } pre { white-space: pre-wrap; }"
        )
        if markdown:
            body.setMarkdown(text)
        else:
            body.setPlainText(text)
        body.document().documentLayout().documentSizeChanged.connect(
            lambda *_args, browser=body: self._resize_text_browser(browser)
        )
        self._resize_text_browser(body)
        return body

    def _resize_text_browser(self, browser):
        document_layout = browser.document().documentLayout()
        document_layout.blockSignals(True)
        try:
            browser.document().adjustSize()
            height = int(browser.document().size().height()) + 12
            target = max(28, height)
            if browser.height() != target:
                browser.setFixedHeight(target)
        finally:
            document_layout.blockSignals(False)

    def _move_image(self, message_index: int, direction: int):
        if self.worker is not None and self.worker.isRunning():
            return
        self.conversation.move_image(message_index, direction)
        self._render_chat()
        self._schedule_autosave()
        self.status.setText("Capture order updated. It has not been transmitted.")

    def _delete_image(self, message_index: int):
        if self.worker is not None and self.worker.isRunning():
            return
        self.conversation.delete_image(message_index)
        self._render_chat()
        self._schedule_autosave()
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
        for child in widget.findChildren((QLabel, QTextBrowser)):
            child_font = child.font()
            child_font.setPointSize(self.chat_font_size)
            child.setFont(child_font)

    def scroll_to_bottom(self):
        self.follow_output = True
        scrollbar = self.chat_scroll.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _on_chat_scroll(self):
        scrollbar = self.chat_scroll.verticalScrollBar()
        self.follow_output = scrollbar.value() >= scrollbar.maximum() - 16

    def export_chat(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Chat",
            "kvm-sidecar-chat.html",
            "HTML Chat Archive (*.html)",
        )
        if not path:
            return
        if not path.lower().endswith(".html"):
            path += ".html"
        self.status.setText("Saving chat archive...")
        self._export_worker = SessionSaveWorker(
            Path(path),
            self.conversation.system_prompt,
            self.conversation.messages,
            self.response_text,
            export_html=True,
        )
        self._export_worker.save_completed.connect(
            lambda saved: self.status.setText(f"Chat saved to {saved}")
        )
        self._export_worker.save_failed.connect(self._save_failed)
        self._export_worker.start()

    def _schedule_autosave(self):
        if not self.autosave_timer.isActive():
            self.autosave_timer.start()

    def _save_session_now(self):
        if self._autosave_worker is not None and self._autosave_worker.isRunning():
            self._autosave_dirty = True
            return
        self._autosave_worker = SessionSaveWorker(
            self.session_file,
            self.conversation.system_prompt,
            self.conversation.messages,
            self.response_text,
        )
        self._autosave_worker.save_failed.connect(self._save_failed)
        self._autosave_worker.finished.connect(self._autosave_finished)
        self._autosave_worker.start()

    def _autosave_finished(self):
        if self._autosave_dirty:
            self._autosave_dirty = False
            self._save_session_now()

    def _save_failed(self, message):
        self.status.setText(f"Could not save chat: {message}")

    def flush_session(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
            self.worker.wait(3000)
        if self._autosave_worker is not None and self._autosave_worker.isRunning():
            self._autosave_worker.wait()
        save_session(
            self.session_file,
            self.conversation.system_prompt,
            self.conversation.messages,
            self.response_text,
        )
