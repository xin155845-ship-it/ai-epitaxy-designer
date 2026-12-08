"""Native, explicit provider settings; opening/saving never starts inference.

Integration: AISettingsDialog(parent=None, store=None). exec() returns Accepted
only after Save and close succeeds; Cancel returns Rejected, but already applied
profile saves/imports/deletes remain saved. `changed` records those operations.
Public save_profile()->bool and load_profile(id_or_index)->bool support callers.
The key field is intentionally blank on load: blank retains the protected key;
clear_key_check explicitly removes it. No secrets enter portable configuration.
"""
import copy
import base64
import io
import json
import math
import threading
from pathlib import Path

from PySide6 import QtCore as C, QtWidgets as W
from pydantic import ValidationError

from backend.app.ai.settings import AISettingsStore, ProviderConfig, provider_presets
from backend.app.ai.providers import AIClient, AIError


class _FormError(ValueError):
    """Only locally authored, secret-free messages belong here."""


class _ProbeSignals(C.QObject):
    finished = C.Signal(object, object)


class _Probe(C.QRunnable):
    def __init__(self, client, config, cancel, mode='text'):
        super().__init__()
        self.client, self.config, self.cancel = client, config, cancel
        self.mode = mode
        self.signals = _ProbeSignals()

    def run(self):
        result, error = None, None
        try:
            if self.mode == 'image':
                # Synthetic app fixture only: no user-selected or project image.
                from PIL import Image
                image = Image.new('RGB',(64,64),(255,0,0))
                buffer = io.BytesIO()
                image.save(buffer,format='PNG')
                encoded = 'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')
                result = self.client.generate(
                    self.config,'Identify the dominant color of the supplied image. Return only the requested JSON object.',{},
                    schema={'type':'object','properties':{'color':{'type':'string','enum':['red','green','blue']}},
                            'required':['color'],'additionalProperties':False},
                    images=(encoded,),cancel=self.cancel)
                if not isinstance(result.data,dict) or set(result.data) != {'color'} or type(result.data['color']) is not str or result.data['color'] != 'red':
                    raise AIError('Image capability test returned an incorrect color or object')
            elif self.mode == 'tool':
                result = self.client.probe_tools(self.config,cancel=self.cancel)
            else:
                result = self.client.generate(
                    self.config, 'Return only the JSON object {"ok":true}. This is a minimal capability test.',
                    {'test':'text and structured output; no project data'},
                    schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False},
                    cancel=self.cancel)
            if self.mode != 'image' and (not isinstance(result.data,dict) or set(result.data) != {'ok'} or result.data['ok'] is not True):
                raise AIError('Structured test returned an unexpected object')
        except Exception:
            # Remote transport/body/error text may contain secrets. Never expose it.
            error = '测试未通过。请核对协议、模型、认证、结构化模式、超时或预算；服务端原文未显示。'
        self.signals.finished.emit(result, error)


class AISettingsDialog(W.QDialog):
    ROLES = {'structure':'结构建议','vision':'图片识别','explain':'结果解释','research':'研究建议'}
    _STATE = ('profiles','role_defaults','budgets','_secrets','_secret_origins','_header_origins')

    def __init__(self, parent=None, store=None):
        super().__init__(parent)
        self.store = store if store is not None else AISettingsStore()
        self.changed = False
        self.testing = False
        self._loading = False
        self._current = None
        self._pending_close = None
        self.client_factory = AIClient
        self._pool = C.QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._cancel = threading.Event()
        self._drain_timer = C.QTimer(self)
        self._drain_timer.setInterval(20)
        self._drain_timer.timeout.connect(self._finish_close)
        self.setWindowTitle('AI连接与默认角色')
        self.setMinimumSize(800, 650)
        self.resize(900, 760)
        layout = W.QVBoxLayout(self)
        note = W.QLabel('保存配置不会调用模型。测试按钮会向所选服务发送最小测试请求，可能产生费用。密钥及自定义请求头仅由当前Windows用户保护保存。')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.editor = W.QWidget()
        body = W.QHBoxLayout(self.editor)
        body.setContentsMargins(0, 0, 0, 0)
        left = W.QVBoxLayout()
        self.profile_list = W.QListWidget()
        self.profile_list.setAccessibleName('AI连接配置列表')
        self.profile_list.setMinimumWidth(170)
        self.profile_list.setMaximumWidth(230)
        left.addWidget(self.profile_list)
        self.preset_combo = W.QComboBox()
        self.preset_combo.addItems([p.name for p in provider_presets()])
        self.preset_combo.setAccessibleName('新增配置预设')
        left.addWidget(self.preset_combo)
        add = W.QPushButton('从预设新增')
        add.clicked.connect(lambda: self.add_profile(self.preset_combo.currentText()))
        left.addWidget(add)
        delete = W.QPushButton('删除当前配置')
        delete.clicked.connect(self.delete_profile)
        left.addWidget(delete)
        body.addLayout(left)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(W.QFrame.Shape.NoFrame)
        content = W.QWidget()
        form = W.QFormLayout(content)
        form.setFieldGrowthPolicy(W.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(9)
        self.name_edit = self._line(form, '配置名称')
        self.protocol_combo = self._combo(form, '协议', ['responses','chat','anthropic','gemini'])
        self.base_url_edit = self._line(form, '服务地址（Base URL）')
        self.model_edit = self._line(form, '模型名称')
        self.auth_combo = self._combo(form, '认证方式', ['bearer','api-key','x-api-key','gemini','none'])
        self.key_edit = self._line(form, 'API密钥')
        self.key_edit.setEchoMode(W.QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText('留空保留已有密钥；更换地址须重新填写或明确清除')
        self.clear_key_check = W.QCheckBox('清除已保存密钥')
        form.addRow('', self.clear_key_check)
        self.output_combo = self._combo(form, '输出模式', ['json_schema','json_object','text'])
        self.vision_check = W.QCheckBox('启用图片输入（用户声明；请使用独立图片测试核验）')
        form.addRow('', self.vision_check)
        advanced = W.QGroupBox('高级连接、价格与预算')
        af = W.QFormLayout(advanced)
        self.proxy_edit = self._line(af, '代理地址（可留空）')
        self.timeout_edit = self._line(af, '总超时（秒）')
        self.connect_timeout_edit = self._line(af, '连接超时（秒）')
        self.read_timeout_edit = self._line(af, '读取超时（秒）')
        self.max_tokens_edit = self._line(af, '最大输出token数')
        self.retries_edit = self._line(af, '最大重试次数（0–2）')
        self.input_price_edit = self._line(af, '输入价格／100万token')
        self.output_price_edit = self._line(af, '输出价格／100万token')
        self.input_price_edit.setPlaceholderText('留空表示未知；货币单位须与服务报价一致')
        self.output_price_edit.setPlaceholderText('留空表示未知')
        self.max_calls_edit = self._line(af, '累计调用上限（可留空）')
        self.max_cost_edit = self._line(af, '累计估算费用上限（可留空）')
        limits = W.QLabel('预算按本机全部配置累计检查，已发送的重试、失败与取消尝试均计数；未知费用保留预算。费用预算需要输入、输出价格，价格与费用采用同一货币单位。')
        limits.setWordWrap(True)
        af.addRow(limits)
        self.headers_edit = W.QPlainTextEdit()
        self.headers_edit.setMaximumHeight(95)
        self.headers_edit.setAccessibleName('受保护的自定义请求头JSON')
        self.headers_edit.setPlaceholderText('{"X-Custom":"value"}；全部值受保护，不导出')
        af.addRow('自定义请求头（JSON）', self.headers_edit)
        self.headers_edit.textChanged.connect(self._headers_changed)
        form.addRow(advanced)
        roles = W.QGroupBox('各任务默认配置')
        rf = W.QFormLayout(roles)
        self.role_combos = {role:self._combo(rf, label, []) for role,label in self.ROLES.items()}
        form.addRow(roles)
        scroll.setWidget(content)
        body.addWidget(scroll, 1)
        layout.addWidget(self.editor, 1)
        self.status_label = W.QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setAccessibleName('保存与测试状态')
        self.status_label.setTextInteractionFlags(C.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status_label)
        probe_row = W.QHBoxLayout()
        probe_label = W.QLabel('测试项目')
        probe_row.addWidget(probe_label)
        self.probe_mode_combo = W.QComboBox()
        self.probe_mode = self.probe_mode_combo
        self.probe_mode_combo.setAccessibleName('测试项目')
        probe_label.setBuddy(self.probe_mode_combo)
        for label,value in [('文本与结构化输出','text'),('图片识别','image'),('工具调用','tool')]:
            self.probe_mode_combo.addItem(label,value)
        probe_row.addWidget(self.probe_mode_combo)
        self.probe_note = W.QLabel()
        self.probe_note.setWordWrap(True)
        probe_row.addWidget(self.probe_note,1)
        layout.addLayout(probe_row)
        tools = W.QHBoxLayout()
        self.test_button = W.QPushButton('测试文本与结构化输出')
        self.test_button.clicked.connect(self.test_connection)
        tools.addWidget(self.test_button)
        self.cancel_test_button = W.QPushButton('取消测试')
        self.cancel_test_button.setEnabled(False)
        self.cancel_test_button.clicked.connect(self.cancel_test)
        tools.addWidget(self.cancel_test_button)
        tools.addStretch()
        self.export_button = W.QPushButton('导出配置…')
        self.export_button.clicked.connect(lambda: self.export_config())
        tools.addWidget(self.export_button)
        self.import_button = W.QPushButton('导入配置…')
        self.import_button.clicked.connect(lambda: self.import_config())
        tools.addWidget(self.import_button)
        layout.addLayout(tools)
        self.buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Save | W.QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(W.QDialogButtonBox.StandardButton.Save).setText('保存并关闭')
        self.buttons.button(W.QDialogButtonBox.StandardButton.Cancel).setText('关闭')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.profile_list.currentRowChanged.connect(self._select_row)
        self.probe_mode_combo.currentIndexChanged.connect(self._update_probe_controls)
        self.vision_check.toggled.connect(self._update_probe_controls)
        self._rebuild_list()
        if self.store.profiles:
            self.load_profile(0)
        else:
            self.add_profile('Custom')
        self._update_probe_controls()

    def _update_probe_controls(self, *_):
        mode = self.probe_mode_combo.currentData()
        image_enabled = self.vision_check.isChecked()
        self.probe_mode_combo.model().item(self.probe_mode_combo.findData('image')).setEnabled(image_enabled)
        self.probe_mode_combo.setEnabled(not self.testing)
        self.test_button.setEnabled(not self.testing and (mode != 'image' or image_enabled))
        self.test_button.setText({'text':'测试文本与结构化输出','image':'测试图片识别','tool':'测试工具调用'}[mode])
        self.probe_note.setText({
            'text':'仅验证最小文本与JSON对象；图片和工具需分别测试。',
            'image':'仅发送程序内置64×64色块，不发送用户图片；需先启用图片输入。',
            'tool':'仅请求无副作用的测试函数；不执行模型代码或外部操作。'}[mode])

    @staticmethod
    def _line(form, label):
        field = W.QLineEdit()
        field.setAccessibleName(label)
        form.addRow(label, field)
        return field

    @staticmethod
    def _combo(form, label, items):
        field = W.QComboBox()
        field.addItems(items)
        field.setAccessibleName(label)
        form.addRow(label, field)
        return field

    def _headers_changed(self):
        if not self._loading:
            self._headers_edited = True

    def _rebuild_list(self, selected=None):
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for p in self.store.profiles:
            self.profile_list.addItem(p.name)
        if selected is not None:
            for index,p in enumerate(self.store.profiles):
                if p.id == selected:
                    self.profile_list.setCurrentRow(index)
        self.profile_list.blockSignals(False)
        self._fill_roles()

    def _fill_roles(self):
        for role,combo in self.role_combos.items():
            selected = combo.currentData() if combo.count() else self.store.role_defaults.get(role)
            combo.clear()
            combo.addItem('未指定', None)
            for p in self.store.profiles:
                combo.addItem(p.name, p.id)
            index = combo.findData(selected)
            combo.setCurrentIndex(max(0,index))

    def _select_row(self, index):
        if self._loading or index < 0:
            return
        previous = self._current.id if self._current else None
        # Save before changing selection so edits are never silently discarded.
        if self._current and not self.save_profile():
            self._rebuild_list(previous)
            return
        self.load_profile(index)

    def load_profile(self, id_or_index):
        if self.testing:
            return False
        if isinstance(id_or_index, int):
            if not 0 <= id_or_index < len(self.store.profiles):
                return False
            profile = self.store.profiles[id_or_index]
        else:
            profile = next((p for p in self.store.profiles if p.id == id_or_index), None)
            if profile is None:
                return False
        self._load_fields(profile)
        self._rebuild_list(profile.id)
        return True

    def _load_fields(self, profile):
        self._loading = True
        self._current = profile.model_copy(deep=True)
        for field,value in [(self.name_edit,profile.name),(self.base_url_edit,profile.base_url),
                            (self.model_edit,profile.model),(self.proxy_edit,profile.proxy or ''),
                            (self.timeout_edit,profile.timeout_seconds),(self.connect_timeout_edit,profile.connect_timeout_seconds),
                            (self.read_timeout_edit,profile.read_timeout_seconds),(self.max_tokens_edit,profile.max_output_tokens),
                            (self.retries_edit,profile.max_retries),
                            (self.input_price_edit,'' if profile.input_token_price is None else repr(profile.input_token_price*1_000_000)),
                            (self.output_price_edit,'' if profile.output_token_price is None else repr(profile.output_token_price*1_000_000)),
                            (self.max_calls_edit,self.store.budgets.get('max_calls','')),
                            (self.max_cost_edit,self.store.budgets.get('max_estimated_cost',''))]:
            field.setText(str(value))
        self._numeric_initial = {field:field.text() for field in self._numeric_fields()}
        self.protocol_combo.setCurrentText(profile.protocol)
        self.auth_combo.setCurrentText(profile.auth_kind)
        self.output_combo.setCurrentText(profile.output_mode)
        self.vision_check.setChecked(profile.vision)
        self.key_edit.clear()
        self.clear_key_check.setChecked(False)
        self.headers_edit.setPlainText(json.dumps(profile.extra_headers,ensure_ascii=False,indent=2))
        self._headers_edited = False
        self._fill_roles()
        self._loading = False

    def _numeric_fields(self):
        return (self.timeout_edit,self.connect_timeout_edit,self.read_timeout_edit,self.max_tokens_edit,
                self.retries_edit,self.input_price_edit,self.output_price_edit,self.max_calls_edit,self.max_cost_edit)

    def add_profile(self, preset_name='Custom'):
        if self.testing:
            return False
        if self._current and not self.save_profile():
            return False
        preset = next((p for p in provider_presets() if p.name == preset_name),None)
        if preset is None:
            self.status_label.setText('未找到所选预设。')
            return False
        self._load_fields(preset)
        self.profile_list.blockSignals(True)
        self.profile_list.setCurrentRow(-1)
        self.profile_list.blockSignals(False)
        self.status_label.setText('新增配置待保存。预设能力取决于实际模型，请自行测试。')
        return True

    def _number(self, field, *, integer=False, optional=False):
        text = field.text().strip()
        if optional and not text:
            return None
        try:
            result = int(text) if integer else float(text)
            if not math.isfinite(result):
                raise ValueError()
            return result
        except (ValueError, OverflowError):
            raise _FormError(field.accessibleName()+'必须为有效有限数值。') from None

    def _candidate(self):
        original = self._current
        if original is None:
            raise _FormError('请先新增连接配置。')
        row = original.model_dump()
        row.update(name=self.name_edit.text().strip(), base_url=self.base_url_edit.text().strip(),
                   model=self.model_edit.text().strip(), protocol=self.protocol_combo.currentText(),
                   auth_kind=self.auth_combo.currentText(), output_mode=self.output_combo.currentText(),
                   vision=self.vision_check.isChecked(), proxy=self.proxy_edit.text().strip() or None)
        for field,key,integer in [(self.timeout_edit,'timeout_seconds',False),
                                  (self.connect_timeout_edit,'connect_timeout_seconds',False),
                                  (self.read_timeout_edit,'read_timeout_seconds',False),
                                  (self.max_tokens_edit,'max_output_tokens',True),(self.retries_edit,'max_retries',True)]:
            if field.text() != self._numeric_initial[field]:
                row[key] = self._number(field,integer=integer)
        for field,key in [(self.input_price_edit,'input_token_price'),(self.output_price_edit,'output_token_price')]:
            if field.text() != self._numeric_initial[field]:
                value = self._number(field,optional=True)
                row[key] = None if value is None else value/1_000_000
        if len(self.headers_edit.toPlainText()) > 280_000:
            raise _FormError('请求头JSON超出大小限制。')
        try:
            headers = json.loads(self.headers_edit.toPlainText() or '{}')
        except ValueError:
            raise _FormError('自定义请求头必须是JSON对象。') from None
        if not isinstance(headers,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in headers.items()):
            raise _FormError('自定义请求头必须为名称和字符串值组成的JSON对象。')
        row['extra_headers'] = headers
        config = ProviderConfig.model_validate(row)
        changed_url = config.base_url != original.base_url
        if changed_url:
            if original.extra_headers and (not self._headers_edited or headers == original.extra_headers):
                raise _FormError('服务地址已变化，请先清空自定义请求头，再按新服务要求重新填写。')
            if not self.key_edit.text() and not self.clear_key_check.isChecked() and (config.auth_kind != 'none' or self.store.get_secret(original.id)):
                raise _FormError('服务地址已变化，请重新输入密钥，或勾选清除密钥。')
        if self.clear_key_check.isChecked() and self.key_edit.text():
            raise _FormError('请在重新输入密钥和清除密钥之间选择一项。')
        key = self.key_edit.text()
        if key and (not key.isascii() or any(ord(c)<32 or ord(c)==127 for c in key)):
            raise _FormError('密钥包含无效字符。')
        budgets = dict(self.store.budgets)
        for field,key,integer in [(self.max_calls_edit,'max_calls',True),(self.max_cost_edit,'max_estimated_cost',False)]:
            if field.text() == self._numeric_initial[field]:
                continue
            value = self._number(field,integer=integer,optional=True)
            if value is None:
                budgets.pop(key,None)
            elif value < 0:
                raise _FormError(field.accessibleName()+'不能为负数。')
            else:
                budgets[key] = value
        roles = {role:combo.currentData() for role,combo in self.role_combos.items() if combo.currentData()}
        return config,budgets,roles

    def _transaction(self, change):
        snapshot = {key:copy.deepcopy(getattr(self.store,key)) for key in self._STATE}
        try:
            change()
            self.store.save()
        except Exception:
            for key,value in snapshot.items():
                setattr(self.store,key,value)
            self.status_label.setText('保存未完成，原有配置已保留。请检查Windows凭据保护、文件权限或磁盘空间。')
            return False
        self.changed = True
        return True

    def save_profile(self):
        if self.testing:
            return False
        try:
            config,budgets,roles = self._candidate()
        except _FormError as exc:
            self.status_label.setText(str(exc))
            return False
        except ValidationError as exc:
            fields = ', '.join(str(e['loc'][0]) for e in exc.errors(include_input=False))
            self.status_label.setText('配置校验未通过：'+fields+'。请检查地址、范围与请求头格式。')
            return False
        except Exception:
            self.status_label.setText('无法校验配置，原有配置已保留。')
            return False
        def change():
            found = next((i for i,p in enumerate(self.store.profiles) if p.id == config.id),None)
            if found is None:
                self.store.profiles.append(config)
            else:
                self.store.profiles[found] = config
            if config.base_url != self._current.base_url:
                self.store.set_secret(config.id,'')
                self.store._header_origins.pop(config.id,None)
            if self.clear_key_check.isChecked():
                self.store.set_secret(config.id,'')
            elif self.key_edit.text():
                self.store.set_secret(config.id,self.key_edit.text())
            self.store.budgets = budgets
            self.store.role_defaults = roles
        if not self._transaction(change):
            return False
        self._load_fields(config)
        self._rebuild_list(config.id)
        self.status_label.setText('配置已保存；未调用模型。')
        return True

    def delete_profile(self):
        if self.testing or self._current is None:
            return False
        provider_id = self._current.id
        def change():
            self.store.profiles = [p for p in self.store.profiles if p.id != provider_id]
            self.store.role_defaults = {r:v for r,v in self.store.role_defaults.items() if v != provider_id}
            for key in ('_secrets','_secret_origins','_header_origins'):
                getattr(self.store,key).pop(provider_id,None)
        if not self._transaction(change):
            return False
        self._current = None
        # Defaults must be rebuilt from the new persisted mapping.
        for combo in self.role_combos.values():
            combo.clear()
        self._rebuild_list()
        if self.store.profiles:
            self.load_profile(0)
        else:
            self.add_profile('Custom')
        self.status_label.setText('配置及对应凭据已删除。')
        return True

    def export_config(self, path=None):
        if self.testing or not self.save_profile():
            return False
        if path is None:
            path,_ = W.QFileDialog.getSaveFileName(self,'导出无密钥配置','ai-config.json','JSON（*.json）')
            if not path:
                return False
        try:
            target = Path(path)
            if target.resolve() == self.store.path.resolve():
                raise _FormError('导出文件不能覆盖当前配置存储。')
            target.write_text(json.dumps(self.store.export_config(),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        except _FormError as exc:
            self.status_label.setText(str(exc))
            return False
        except Exception:
            self.status_label.setText('导出失败，请检查文件权限。')
            return False
        self.status_label.setText('已导出配置；密钥和自定义请求头未导出。')
        return True

    def import_config(self, path=None):
        if self.testing:
            return False
        if path is None:
            path,_ = W.QFileDialog.getOpenFileName(self,'导入配置（替换现有配置及凭据）','','JSON（*.json）')
            if not path:
                return False
            if W.QMessageBox.question(self,'替换连接配置','导入将替换当前全部连接配置并清除已有密钥。继续？') != W.QMessageBox.StandardButton.Yes:
                return False
        try:
            source = Path(path)
            if source.stat().st_size > 4_000_000:
                raise ValueError()
            payload = json.loads(source.read_text(encoding='utf-8'))
            if not isinstance(payload,dict) or set(payload)-{'version','profiles','role_defaults','budgets'} or payload.get('version') != 1:
                raise ValueError()
            rows = payload['profiles']
            if not isinstance(rows,list) or len(rows)>100:
                raise ValueError()
            if any(not isinstance(row,dict) or 'extra_headers' in row for row in rows):
                raise ValueError()
            profiles = [ProviderConfig.model_validate(row) for row in rows]
            ids = {p.id for p in profiles}
            roles = payload.get('role_defaults',{})
            budgets = payload.get('budgets',{})
            if len(ids)!=len(profiles) or not isinstance(roles,dict) or any(r not in self.ROLES or v not in ids for r,v in roles.items()):
                raise ValueError()
            if not isinstance(budgets,dict) or set(budgets)-{'max_calls','max_estimated_cost'}:
                raise ValueError()
            for key,value in budgets.items():
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0 or (key=='max_calls' and not isinstance(value,int)):
                    raise ValueError()
        except Exception:
            self.status_label.setText('导入未通过校验，原有配置已保留。仅支持无密钥配置JSON，且角色、预算和配置ID必须有效。')
            return False
        def change():
            self.store.profiles = profiles
            self.store.role_defaults = roles
            self.store.budgets = budgets
            self.store._secrets = {}
            self.store._secret_origins = {}
            self.store._header_origins = {}
        if not self._transaction(change):
            return False
        self._current = None
        for combo in self.role_combos.values():
            combo.clear()
        self._rebuild_list()
        if profiles:
            self.load_profile(0)
        else:
            self.add_profile('Custom')
        self.status_label.setText('配置已导入；请重新填写各服务的密钥和自定义请求头。')
        return True

    def test_connection(self):
        if self.testing:
            return False
        mode = self.probe_mode_combo.currentData()
        if mode == 'image' and not self.vision_check.isChecked():
            self.status_label.setText('图片测试未启动：请先启用当前配置的图片输入。')
            return False
        if not self.save_profile():
            return False
        self._cancel = threading.Event()
        self._active_probe_mode = mode
        self._probe = _Probe(self.client_factory(self.store),self._current.model_copy(deep=True),self._cancel,mode)
        self._probe.signals.finished.connect(self._probe_finished)
        self.testing = True
        self._update_probe_controls()
        self.editor.setEnabled(False)
        self.test_button.setEnabled(False)
        self.import_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.buttons.button(W.QDialogButtonBox.StandardButton.Save).setEnabled(False)
        self.cancel_test_button.setEnabled(True)
        self.status_label.setText({'text':'正在请求最小文本与JSON测试；不发送项目内容。图片与工具能力不在此次测试范围内。',
                                  'image':'正在识别程序内置色块；不发送项目内容或用户图片。工具能力不在此次测试范围内。',
                                  'tool':'正在请求无副作用的工具测试调用；不发送项目内容，不执行外部操作。图片能力不在此次测试范围内。'}[mode])
        self._pool.start(self._probe)
        return True

    def cancel_test(self):
        self._cancel.set()
        self.status_label.setText('已请求取消，等待当前网络读取结束或达到读取／总超时。')
        self.cancel_test_button.setEnabled(False)

    @C.Slot(object,object)
    def _probe_finished(self, result, error):
        cancelled = self._cancel.is_set()
        self.testing = False
        self._update_probe_controls()
        self.editor.setEnabled(True)
        self.test_button.setEnabled(True)
        self.import_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.buttons.button(W.QDialogButtonBox.StandardButton.Save).setEnabled(True)
        self.cancel_test_button.setEnabled(False)
        if cancelled:
            self.status_label.setText('测试已取消。')
        elif error:
            self.status_label.setText(error)
        else:
            usage = result.usage
            input_count = '未知' if usage.input_tokens is None else str(usage.input_tokens)
            output_count = '未知' if usage.output_tokens is None else str(usage.output_tokens)
            counts = f'输入{input_count}、输出{output_count}token'
            cfg = self._current
            cost = '估算费用未知'
            if type(usage.input_tokens) is int and type(usage.output_tokens) is int and cfg.input_token_price is not None and cfg.output_token_price is not None:
                cost = f'估算费用{usage.input_tokens*cfg.input_token_price+usage.output_tokens*cfg.output_token_price:.8g}（配置货币单位）'
            kind = {'text':'文本与JSON对象测试通过','image':'图片识别测试通过','tool':'工具调用测试通过'}[self._active_probe_mode]
            unverified = {'text':'本次图片能力未验证，工具能力未验证。',
                          'image':'本次工具能力未验证；识别能力仅核验了此配置的内置色块。',
                          'tool':'本次图片能力未验证；仅核验了无副作用的测试函数。'}[self._active_probe_mode]
            self.status_label.setText(f'{kind}；模型{result.model}；{counts}；{cost}。{unverified}')
        if self._pending_close is not None:
            self._drain_timer.start()

    def _finish_close(self):
        if self.testing or self._pool.activeThreadCount():
            return
        self._drain_timer.stop()
        result = self._pending_close
        self._pending_close = None
        if result is not None:
            super().done(result)

    def done(self, result):
        if self.testing or self._pool.activeThreadCount():
            self._pending_close = result
            self.cancel_test()
            self._drain_timer.start()
            return
        super().done(result)

    def accept(self):
        if not self.testing and self.save_profile():
            self.done(W.QDialog.DialogCode.Accepted)

    def reject(self):
        self.done(W.QDialog.DialogCode.Rejected)

    def closeEvent(self, event):
        if self.testing or self._pool.activeThreadCount():
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)
