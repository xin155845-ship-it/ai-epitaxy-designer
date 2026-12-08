"""A focused entry point for creating and calculating a new structure."""
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W


class SentenceStructureDialog(W.QDialog):
    def __init__(self, panel):
        super().__init__(panel.window)
        self.panel = panel
        self.busy = False
        self.setWindowTitle('一句话搭建结构')
        self.resize(500, 260)
        self.prompt = W.QPlainTextEdit()
        self.prompt.setAccessibleName('结构描述')
        self.prompt.setPlaceholderText('例如：设计目标1310nm的DFB激光器\n或：10个周期的InAs/GaSb超晶格')
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        self.generate_button = W.QPushButton('搭建并计算')
        self.generate_button.setProperty('role', 'primary')
        self.generate_button.clicked.connect(self.submit)
        self.generate_button.setToolTip('Ctrl+Enter')
        self.close_button = W.QPushButton('关闭')
        self.close_button.clicked.connect(self.reject)
        actions = W.QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.close_button)
        actions.addWidget(self.generate_button)
        layout = W.QVBoxLayout(self)
        layout.addWidget(W.QLabel('描述材料、结构或器件目标'))
        layout.addWidget(self.prompt, 1)
        layout.addWidget(self.status)
        layout.addLayout(actions)
        self.shortcut = G.QShortcut(G.QKeySequence('Ctrl+Return'), self)
        self.shortcut.setContext(C.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.shortcut.activated.connect(self.submit)

    def open_input(self):
        if not self.busy:
            self.set_busy(False, '将建立独立项目页并计算能带，缺项以可编辑的候选参数补齐。')
        self.show()
        self.raise_()
        self.activateWindow()
        self.prompt.setFocus()

    def submit(self):
        if self.busy:
            return
        self.panel.request('create', sentence=self.prompt.toPlainText().strip())

    def set_busy(self, busy, message):
        self.busy = busy
        self.prompt.setReadOnly(busy)
        self.generate_button.setEnabled(not busy)
        self.close_button.setText('取消请求' if busy else '关闭')
        self.status.setText(message)

    def reject(self):
        if self.busy:
            self.panel.cancel()
        super().reject()
