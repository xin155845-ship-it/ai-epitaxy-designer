"""Three-step native setup. Opening this dialog never sends a request."""
from PySide6 import QtCore as C, QtWidgets as W
from backend.app.ai.settings import AISettingsStore, ProviderConfig
from backend.app.ai.presets import load_presets, create_profile
from backend.app.ai.discovery import discover_models
from native_app.workers import Work


class AIQuickSetupDialog(W.QDialog):
    def __init__(self,parent=None,store=None):
        super().__init__(parent);self.store=store if store is not None else AISettingsStore();self.value=None
        self.setWindowTitle('AI快速配置');self.resize(630,460)
        self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1);self._work=None;self._retired=[]
        self._drain=C.QTimer(self);self._drain.setInterval(30);self._drain.timeout.connect(self._finish_close);self._closing=False
        layout=W.QVBoxLayout(self)
        intro=W.QLabel('选择服务商 → 粘贴API Key → 保存。已有连接和默认角色会保留。');intro.setWordWrap(True);layout.addWidget(intro)
        form=W.QFormLayout();layout.addLayout(form)
        self.preset=W.QComboBox();self.presets=load_presets()
        for p in self.presets:self.preset.addItem(p.provider+' · '+p.region,p.preset_id)
        form.addRow('1. 服务商与地区',self.preset)
        self.key=W.QLineEdit();self.key.setEchoMode(W.QLineEdit.EchoMode.Password);self.key.setPlaceholderText('仅保存在当前Windows用户的受保护凭据中');form.addRow('2. API Key',self.key)
        self.model=W.QComboBox();self.model.setEditable(True);form.addRow('3. 模型（可修改）',self.model)
        self.endpoint=W.QLineEdit();form.addRow('服务地址',self.endpoint)
        self.note=W.QLabel();self.note.setWordWrap(True);layout.addWidget(self.note)
        self.discovery_button=W.QPushButton('查询可用模型（仅所选服务商）');self.discovery_button.clicked.connect(self.query_models);layout.addWidget(self.discovery_button)
        self.status=W.QLabel('保存不产生推理调用。模型能力可在高级设置中显式测试。');self.status.setWordWrap(True);layout.addWidget(self.status)
        advanced=W.QPushButton('高级连接设置、能力测试与预算…');advanced.clicked.connect(self.open_advanced);layout.addWidget(advanced)
        layout.addStretch();buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Save|W.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(lambda:self.accept() if self.save_profile() else None);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.preset.currentIndexChanged.connect(self.select_preset);self.select_preset()

    def select_preset(self):
        p=self.presets[self.preset.currentIndex()];self.key.clear();self.model.clear();self.model.addItem(p.config.model)
        self.endpoint.setText('' if p.requires_endpoint else p.config.base_url);self.endpoint.setReadOnly(not p.requires_endpoint)
        self.key.setEnabled(p.config.auth_kind!='none')
        self.note.setText('预设核查：'+p.verified_at+'。模型名称仅为可编辑候选，以账号权限为准。\n通义千问内地/新加坡Key与地址独立；Coding Plan或Azure部署请使用高级设置。')

    def config(self):
        p=self.presets[self.preset.currentIndex()]
        return ProviderConfig(**(p.config.model_dump()|{'base_url':self.endpoint.text().strip(),'model':self.model.currentText().strip()}))

    def save_profile(self):
        if self._work:self.status.setText('请等待模型查询结束后保存');return False
        try:
            self.value=create_profile(self.store,self.preset.currentData(),self.key.text(),model_id=self.model.currentText(),base_url=self.endpoint.text())
            self.status.setText('已保存连接。可在AI助手选择并开始任务。');return True
        except Exception as error:self.status.setText(str(error));return False

    def query_models(self):
        if self._work:return
        try:config=self.config()
        except ValueError:self.status.setText('请填写有效地址和模型候选');return
        secret=self.key.text();self.status.setText('正在查询模型元数据；不会发送项目或执行推理。')
        self.preset.setEnabled(False);self.discovery_button.setEnabled(False)
        self._work=Work('models',lambda progress,cancel:discover_models(config,cancel,key=secret),35)
        self._work.signals.finished.connect(self._models);self._work.signals.failed.connect(self._failure);self._pool.start(self._work)

    def _models(self,kind,result):
        self._retired.append(self._work);self._work=None;self.preset.setEnabled(True);self.discovery_button.setEnabled(True)
        old=self.model.currentText();self.model.clear();self.model.addItems(result.model_ids);self.model.setCurrentText(old)
        self.status.setText(result.message+('（列表已截断，仍可手填）' if result.truncated else ''))

    def _failure(self,*args):
        self._retired.append(self._work);self._work=None;self.preset.setEnabled(True);self.discovery_button.setEnabled(True)
        self.status.setText('模型查询未完成，请手填模型或在高级设置测试。')

    def open_advanced(self):
        if self._work:return
        from .ai_settings import AISettingsDialog
        AISettingsDialog(self,self.store).exec()

    def done(self,result):
        if self._pool.activeThreadCount():
            self._closing=result
            if self._work:self._work.cancelled.set()
            self._drain.start();return
        super().done(result)

    def _finish_close(self):
        if not self._pool.activeThreadCount():
            self._drain.stop();super().done(int(self._closing))
