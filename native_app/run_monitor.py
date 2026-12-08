"""Reopenable live run window. Hiding the window never stops a task."""
from PySide6 import QtCore as C, QtWidgets as W


class RunMonitorWindow(W.QMainWindow):
    def __init__(self,parent=None,*,controller):
        super().__init__(parent);self.controller=controller;self.run_id=None;self.after=0;self._pending=False
        self.setWindowTitle('AI运行中心');self.resize(920,650)
        body=W.QWidget();self.setCentralWidget(body);layout=W.QVBoxLayout(body)
        row=W.QHBoxLayout();self.runs=W.QComboBox();self.runs.setMinimumWidth(300);row.addWidget(self.runs,1)
        cancel=W.QPushButton('取消当前任务');cancel.clicked.connect(lambda:self.controller.cancel(self.run_id));row.addWidget(cancel);layout.addLayout(row)
        self.state=W.QLabel('等待任务');self.state.setWordWrap(True);layout.addWidget(self.state)
        split=W.QSplitter();layout.addWidget(split,1)
        self.timeline=W.QPlainTextEdit();self.timeline.setReadOnly(True);self.timeline.setMaximumBlockCount(500);split.addWidget(self.timeline)
        self.text=W.QPlainTextEdit();self.text.setReadOnly(True);split.addWidget(self.text);split.setSizes([280,600])
        self.usage=W.QLabel('用量与费用：尚未返回；未知值不按0计算');layout.addWidget(self.usage)
        note=W.QLabel('实时内容是待校验草稿。关闭此窗口不会取消任务；完成校验后在原窗口预览和采用。');note.setWordWrap(True);layout.addWidget(note)
        self.timer=C.QTimer(self);self.timer.setInterval(34);self.timer.timeout.connect(self.flush);self.timer.start()
        controller.changed.connect(self._changed);self.runs.currentIndexChanged.connect(self._selected)
        for run in reversed(controller.store.recent_runs()):self._changed(run)

    def _changed(self,run):
        if self.runs.findData(run)<0:
            blocked=self.runs.blockSignals(True);self.runs.addItem(run[:12],run);self.runs.blockSignals(blocked)
        if run==self.run_id:self._pending=True

    def _selected(self):
        run=self.runs.currentData()
        if run:self.bind(run)

    def bind(self,run):
        if not run:return
        self._changed(run);self.run_id=run;self.after=0;self.text.clear();self.timeline.clear()
        self.state.setText('正在恢复任务…');self.usage.setText('用量与费用：未知')
        blocked=self.runs.blockSignals(True);self.runs.setCurrentIndex(self.runs.findData(run));self.runs.blockSignals(blocked)
        self._pending=True;self.flush()

    def flush(self):
        if not self._pending or not self.run_id:return
        self._pending=False;chunks=[]
        events=self.controller.subscribe(self.run_id,self.after)
        if len(events)>=10000:self._pending=True
        for event in events:
            self.after=event.seq;p=event.payload
            if event.kind=='text_delta':chunks.append(p.get('text',''))
            elif event.kind=='usage':
                inp=p.get('input_tokens');out=p.get('output_tokens')
                self.usage.setText(f'输入token：{inp if inp is not None else "未知"}  输出token：{out if out is not None else "未知"}；费用请见连接用量记录')
            else:
                message=p.get('message') or p.get('title') or p.get('status') or event.stage
                self.timeline.appendPlainText(f'{event.monotonic_elapsed_s:.2f}s  {event.kind}  {message}')
                self.state.setText(str(message))
        if chunks:
            value=self.text.toPlainText()+''.join(chunks)
            if len(value)>200000:value='[显示已截断，仅保留末尾内容]\n'+value[-200000:]
            self.text.setPlainText(value);bar=self.text.verticalScrollBar();bar.setValue(bar.maximum())
