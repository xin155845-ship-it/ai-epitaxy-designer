"""Context-bound performance estimates with public streaming and cancellation."""
import json
from pathlib import Path
from PySide6 import QtCore as C,QtWidgets as W
from backend.app.ai.providers import AIClient
from backend.app.ai.relay import PublicEventRelay
from backend.app.performance.device_prediction import DeviceReport,DEVICE_TYPES,render_report
from backend.app.performance.analysis_service import AnalysisResult,analyze,local_report
from native_app.workers import Work


class DevicePredictionDialog(W.QDialog):
    def __init__(self,owner,context_provider=None):
        super().__init__(owner);self.owner=owner;self._context_provider=context_provider or owner.performance_context;self.context=self._context_provider();self.report=None
        self._revision = getattr(self._context_provider, "revision", None)
        self._local_materials = getattr(self._context_provider, "local_materials", lambda: [])
        if context_provider is None:
            from native_app.analysis_regions import workspace_revision, main_context_provider
            self._revision = lambda: workspace_revision(owner)
            self._local_materials = main_context_provider(owner, "project").local_materials
        self._observed_revision = None
        self.analysis=None;self._run=None;self._model_info={};self._request={}
        self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1);self._work=None;self._retired=[];self._closing=False
        self.setWindowTitle('综合分析（AI增强） · 当前结构与结果');self.resize(980,780)
        layout=W.QVBoxLayout(self)
        self.context_label=W.QLabel();self.context_label.setWordWrap(True);layout.addWidget(self.context_label)
        row=W.QHBoxLayout();self.device=W.QComboBox()
        for key,label in DEVICE_TYPES.items():self.device.addItem(label,key)
        row.addWidget(self.device);refresh=W.QPushButton('刷新当前结构与结果');refresh.clicked.connect(self.refresh_context);row.addWidget(refresh)
        settings=W.QPushButton('API设置…');settings.clicked.connect(owner.ai_panel.open_settings);row.addWidget(settings);layout.addLayout(row)
        self.prompt=W.QPlainTextEdit();self.prompt.setMaximumHeight(95);self.prompt.setPlaceholderText('可直接开始；也可描述目标，例如：估算该结构的发光波段，缺少的腔参数给出假设范围。');layout.addWidget(self.prompt)
        note=W.QLabel('按当前识别区域整理数据并分析。发送数据和提示词可在下方查看、随报告导出；云端未完成时保留本地结果并显示具体原因。');note.setWordWrap(True);layout.addWidget(note)
        row=W.QHBoxLayout();self.start_button=W.QPushButton('综合分析（AI增强）');self.start_button.clicked.connect(self.start);row.addWidget(self.start_button)
        self.cancel_button=W.QPushButton('取消');self.cancel_button.setEnabled(False);self.cancel_button.clicked.connect(self.cancel);row.addWidget(self.cancel_button)
        monitor=W.QPushButton('实时运行窗口');monitor.clicked.connect(owner.ai_panel.show_run_monitor);row.addWidget(monitor)
        self.export_button=W.QPushButton('导出预测与依据…');self.export_button.setEnabled(False);self.export_button.clicked.connect(self.export);row.addWidget(self.export_button);layout.addLayout(row)
        self.status=W.QLabel('就绪');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.stage_status=W.QLabel('公开运行阶段：本地报告就绪');self.stage_status.setWordWrap(True);layout.addWidget(self.stage_status)
        tabs=W.QTabWidget();layout.addWidget(tabs,1)
        self.output=W.QPlainTextEdit();self.output.setReadOnly(True);tabs.addTab(self.output,'综合分析')
        self.metrics=W.QTableWidget(0,5);self.metrics.setHorizontalHeaderLabels(['候选指标','估算值 / 单位','候选范围','依据','假设'])
        self.metrics.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);self.metrics.setWordWrap(True);self.metrics.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);tabs.addTab(self.metrics,'指标与假设')
        self.start_button.setProperty('role','primary')
        self.live=W.QPlainTextEdit();self.live.setReadOnly(True);self.live.setMaximumBlockCount(2000);tabs.addTab(self.live,'实时AI输出（待校验）')
        self.data=W.QPlainTextEdit();self.data.setReadOnly(True);tabs.addTab(self.data,'本次发送数据')
        self.instructions=W.QPlainTextEdit();self.instructions.setReadOnly(True);tabs.addTab(self.instructions,'本次提示词')
        from native_app.dialogs.prediction_evidence import EvidencePanel
        self.evidence = EvidencePanel()
        tabs.addTab(self.evidence, '数值核对与腔模')
        self.tabs=tabs;self.sent_request=None
        self.timer=C.QTimer(self);self.timer.setInterval(250);self.timer.timeout.connect(self.poll_revision);self.timer.start()
        self.display_context()

    def prepare_request(self):
        from backend.app.performance.region_context import build_analysis_request
        return build_analysis_request(self.context,self.device.currentData(),self.prompt.toPlainText().strip())

    def display_request(self,request):
        self.data.setPlainText(json.dumps(request['payload'],ensure_ascii=False,indent=2,allow_nan=False))
        self.instructions.setPlainText(request['system_prompt']+'\n\n用户目标：'+request['payload']['user_request'])

    def display_context(self):
        self._observed_revision = self._revision() if self._revision else None
        self._material_snapshot = self._local_materials()
        self.metrics.setRowCount(0)
        value=self.context['input'];layers=value.get('layers') or value.get('structure',{}).get('layers',[])
        label=(self.context.get('analysis_region') or {}).get('label','当前项目综合分析')
        summary='当前图表及引用数据' if self.context.get('kind')=='figure' else f"{value.get('name','')} · {len(layers)}层 · "+('含有效计算结果' if self.context.get('simulation') else '尚无有效仿真，按结构评估')
        self.context_label.setText(label+' · '+summary)
        self.sent_request=None;self.display_request(self.prepare_request())
        self._request={'device_type':self.device.currentData(),'user_request':self.prompt.toPlainText().strip()}
        self._model_info={};self._run=None
        self.display_analysis(AnalysisResult(local_report(self.context,self.device.currentData()),reason='local_ready'))
        self.status.setText('本地综合分析已就绪，可直接导出；点击开始可选用AI增强。')

    def display_analysis(self,analysis):
        self.analysis=analysis;self.report=analysis.report
        self.evidence.update_result(self.context,analysis,self._material_snapshot)
        text=render_report(self.report,analysis.source)
        if analysis.source=='cloud_structured':
            baseline=local_report(self.context,self._request.get('device_type',self.device.currentData()))
            text=render_report(baseline,'local')+'\n\n'+text
        if analysis.cloud_text:
            title='AI返回了部分正文 · 请求尚未完整结束' if analysis.source=='cloud_partial' else 'AI区域分析 · 数值与假设待核验'
            text=title+'\n\n'+analysis.cloud_text+'\n\n──────── 本地核对依据 ────────\n'+render_report(local_report(self.context,self._request.get('device_type','auto')),'local')
        self.output.setPlainText(text);self.export_button.setEnabled(self.is_current())
        self.metrics.setRowCount(len(self.report.metrics))
        for row,m in enumerate(self.report.metrics):
            values=[m.name,'定性评估' if m.value is None else f'{m.value:g}{m.unit}','未给出' if m.lower is None else f'{m.lower:g}～{m.upper:g}{m.unit}',m.basis,'；'.join(m.assumptions)]
            for col,value in enumerate(values):
                item=W.QTableWidgetItem(value);item.setToolTip(value);self.metrics.setItem(row,col,item)
        self.metrics.resizeRowsToContents()

    def is_current(self):
        try:return self.context['fingerprint']==self._context_provider()['fingerprint'] and self._material_snapshot==self._local_materials()
        except (ValueError,RuntimeError):return False

    def poll_revision(self):
        if self._revision:
            try:
                revision = self._revision()
            except (ValueError, RuntimeError):
                revision = ("unavailable",)
            if revision == self._observed_revision:
                return
            self._observed_revision = revision
        self.check_freshness()

    def check_freshness(self):
        if not self.is_current():
            self.status.setText('当前项目、结构或仿真结果已改变；请刷新后重新预测。旧输出仅为原快照记录。');self.export_button.setEnabled(False)
            self.start_button.setEnabled(False)
            if self._work:self._work.cancelled.set()

    def refresh_context(self):
        if self._work:return
        try:self.context=self._context_provider();self.display_context();self.live.clear();self.start_button.setEnabled(True)
        except ValueError as error:self.status.setText('请先修正当前输入：'+str(error))

    def start(self):
        if self._work:return
        try:
            if not self.is_current():raise ValueError('当前输入已改变，请先刷新')
            panel=self.owner.ai_panel
            payload={'current_project':self.context,'device_type':self.device.currentData(),'user_request':self.prompt.toPlainText().strip()}
            self._request=payload;self._model_info={};self._run=None;self.live.clear()
            self.sent_request=self.prepare_request();self.display_request(self.sent_request)
            self.display_analysis(AnalysisResult(local_report(self.context,self.device.currentData()),reason='local_ready'))
            profile=panel.profile_for('performance')
            if profile is None:
                self.display_analysis(AnalysisResult(self.report,reason='unconfigured'))
                self.status.setText('本地综合分析完成 · 未配置可用API，报告可读、可导出；可在API设置后增强。');return
            client=AIClient(panel.settings)
            def call(progress,cancel):
                return analyze(payload['current_project'],device_type=payload['device_type'],user_request=payload['user_request'],client=client,profile=profile,cancel=cancel)
            self._model_info={'provider_id':profile.id,'model':profile.model}
            from urllib.parse import urlsplit
            self._model_info.update(output_mode='text',thinking_mode='disabled' if profile.protocol=='chat' and urlsplit(profile.base_url).hostname=='api.deepseek.com' and profile.model in {'deepseek-flash','deepseek-v4-pro'} else 'provider_default')
            work=Work('综合分析（AI增强）',call,profile.timeout_seconds+1);self._work=work
            region=(self.context.get('analysis_region') or {}).get('label','当前项目')
            self._run=panel.run_controller.begin(region+' · AI分析',cancel=work.cancelled.set,model=profile.model,provider_id=profile.id)
            client.event_callback=PublicEventRelay(work.signals.event.emit)
            work.signals.event.connect(self.receive_event);work.signals.finished.connect(self.completed);work.signals.failed.connect(self.failed)
            self.start_button.setEnabled(False);self.device.setEnabled(False);self.prompt.setReadOnly(True);self.cancel_button.setEnabled(True);self.status.setText('正在调用 '+profile.name+' / '+profile.model+' · '+region+'；本地核对依据已就绪。')
            self.tabs.setCurrentWidget(self.live)
            self._pool.start(work);panel.observe_run()
        except Exception as error:
            if self.report and self.is_current():
                self.display_analysis(AnalysisResult(local_report(self.context,self.device.currentData()),reason='configuration_unavailable'))
            from backend.app.ai.diagnostics import safe_diagnostic
            self.status.setText('云端未完成；本地综合分析保留。'+safe_diagnostic(error)['message'])

    def receive_event(self,event):
        self.owner.ai_panel.run_controller.receive(self._run,event)
        if event.kind=='text_delta':
            self.live.moveCursor(self.live.textCursor().MoveOperation.End);self.live.insertPlainText(event.payload.get('text',''))
            if self.live.document().characterCount()>200000:self.live.setPlainText(self.live.toPlainText()[-180000:])
        elif event.kind=='stage_started':
            self.stage_status.setText('公开运行阶段：'+event.payload.get('message','处理中'))

    def retire(self):
        work=self._work;self._retired.append(work);self._work=None;self.cancel_button.setEnabled(False);self.device.setEnabled(True);self.prompt.setReadOnly(False);self.start_button.setEnabled(self.is_current());return work

    def completed(self,kind,report):
        work=self.retire();controller=self.owner.ai_panel.run_controller
        if self._closing or work.cancelled.is_set() or not self.is_current():
            if not self.is_current() and not self._closing:
                from native_app.stale_archive import StaleOutputArchive
                StaleOutputArchive().try_add('AI性能预测',self.context,report.report if isinstance(report,AnalysisResult) else report)
            self.report=None;self.export_button.setEnabled(False)
            controller.finish(self._run,'cancelled' if self._closing or self.is_current() else 'stale');self.status.setText('输入已改变或任务取消，未采用预测输出。');return
        if isinstance(report,DeviceReport):report=AnalysisResult(report,source='cloud_structured')
        self.display_analysis(report)
        wire=controller.runs[self._run].get('wire_status')
        if report.source in {'local','cloud_partial'}:
            reason=(report.diagnostic or {}).get('message') or {'unconfigured':'未配置可用API或密钥','invalid_response':'返回内容未通过格式/数值校验'}.get(report.reason,'请求超时' if wire=='timed_out' else '连接或服务异常')
            self.status.setText('本地综合分析已完成；云端未完成（'+reason+'）。报告可读、可导出。')
        elif report.source=='cloud_text':self.status.setText('综合分析完成 · 本地指标与云端原文分别保留；云端数值未经结构化校验。')
        else:self.status.setText('综合分析完成 · AI候选数值和假设供人工核验，未修改结构或物理计算结果。')
        cloud_succeeded=report.source in {'cloud_structured','cloud_text'}
        cloud_status='completed' if cloud_succeeded else 'not_configured' if report.reason=='unconfigured' else 'timed_out' if wire=='timed_out' else 'failed'
        if report.reason=='timeout':cloud_status='timed_out'
        self.tabs.setCurrentWidget(self.output)
        controller.finish(self._run,'completed' if cloud_succeeded else 'timed_out' if cloud_status=='timed_out' else 'failed',analysis_source=report.source,cloud_succeeded=cloud_succeeded,
                          cloud_status=cloud_status,report_available=True,diagnostic=report.diagnostic,message=self.status.text())

    def failed(self,state,error):
        work=self.retire();controller=self.owner.ai_panel.run_controller;wire=controller.runs[self._run].get('wire_status')
        final='stale' if not self.is_current() else 'cancelled' if work.cancelled.is_set() else wire if wire in {'cancelled','timed_out'} else state
        if final in {'cancelled','stale'} or self._closing:
            controller.finish(self._run,final,cloud_succeeded=False,report_available=False)
            self.report=None;self.export_button.setEnabled(False)
            self.status.setText('任务已取消或输入已改变，未采用云端结果；请刷新或重新开始。')
        else:
            self.display_analysis(AnalysisResult(local_report(self.context,self._request.get('device_type','auto')),reason='cloud_unavailable'))
            self.status.setText('本地综合分析已完成；云端未完成（'+('请求超时' if final=='timed_out' else '连接或服务异常')+'）。报告可读、可导出。')
            controller.finish(self._run,'timed_out' if final=='timed_out' else 'failed',analysis_source='local',cloud_succeeded=False,cloud_status=final,
                              report_available=True,message=self.status.text())

    def cancel(self):
        if self._work:self._work.cancelled.set();self.status.setText('正在取消AI请求…')

    def export_to(self,path):
        if not self.report or not self.is_current():raise ValueError('请先刷新并分析当前输入')
        payload={'format':'ai-device-estimate-1','classification':'综合分析；本地输入/结果整理与AI候选明确区分，未经实验校准','context':self.context,
            'request':{k:v for k,v in self._request.items() if k!='current_project'},'model':self._model_info,'run_id':self._run,'report':self.report.model_dump(mode='json')}
        payload['analysis']={'version':'unified-analysis-1','source':self.analysis.source,'reason':self.analysis.reason,'cloud_text':self.analysis.cloud_text,'snapshot_fingerprint':self.context['fingerprint']}
        payload['analysis']['diagnostic']=self.analysis.diagnostic
        payload['local_evidence'] = self.evidence.export()
        payload['sent_request']=self.sent_request
        payload['local_report']=local_report(self.context,self._request.get('device_type','auto')).model_dump(mode='json')
        Path(path).write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')

    def export(self):
        path,_=W.QFileDialog.getSaveFileName(self,'保存性能预测与输入快照','器件性能预测.json','JSON (*.json)')
        if path:
            try:self.export_to(path)
            except ValueError as error:self.status.setText(str(error))

    def done(self,result):
        if self._pool.activeThreadCount():self._closing=True;self.cancel();C.QTimer.singleShot(75,lambda:self.done(result));return
        self.timer.stop();super().done(result)

    def closeEvent(self,event):
        if self._pool.activeThreadCount():self._closing=True;self.cancel();event.ignore();C.QTimer.singleShot(75,self.close);return
        self.timer.stop();super().closeEvent(event)
