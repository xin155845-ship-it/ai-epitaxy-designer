"""Native AI dock: scoped requests, reviewable proposals and local computation."""
from pathlib import Path
from dataclasses import asdict
from copy import deepcopy
from uuid import uuid4
import json
from PySide6 import QtCore,QtWidgets as W
from backend.app.ai.settings import AISettingsStore
from backend.app.ai.providers import AIClient
from backend.app.ai.assistant import Assistant
from backend.app.ai.proposals import compile_proposal,apply_proposal,check_project
from backend.app.ai.recipes import build_recipe,parse_layer_table
from backend.app.ai.knowledge import KnowledgeStore
from backend.app.fingerprints import TaskContext,design_key,digest
from backend.app.ai.audit import AuditStore
from backend.app.schemas import now
from backend.app.runtime import user_data_dir
from native_app.workers import Work


def display(value):
    if value is None:return '未指定'
    if isinstance(value,(dict,list)):return json.dumps(value,ensure_ascii=False)
    return str(value)


class AIPanel(W.QDockWidget):
    def __init__(self,window,settings=None):
        super().__init__('AI外延结构助手',window)
        self.window=window;self.setObjectName('aiStructureDock')
        self.setAllowedAreas(QtCore.Qt.DockWidgetArea.LeftDockWidgetArea|QtCore.Qt.DockWidgetArea.RightDockWidgetArea)
        self.startup_warnings=[]
        self.settings=settings or self.optional_store(AISettingsStore,'settings.json')
        self.knowledge=self.optional_store(KnowledgeStore,'knowledge.sqlite3')
        self.client=AIClient(self.settings);self.assistant=Assistant(self.client)
        from backend.app.ai.events import RunEventStore
        from native_app.run_controller import RunController
        self.run_controller=RunController(self.optional_store(lambda path=None:RunEventStore(path or user_data_dir()/'ai'/'runs.sqlite3'),'runs.sqlite3'),self)
        self.run_monitor=None;self._run_id=None
        self.pool=QtCore.QThreadPool(self);self.pool.setMaxThreadCount(1)
        self.work=None;self.pending=None;self.sources=[];self.images=[];self.explanation='';self.explanation_context=None;self.explanation_sources=[]
        self.pending_blueprint=None;self.blueprint_context=None;self.pending_generation=None;self.generation_context=None
        self.sentence_dialog=None
        self._sentence_request=False
        self.audit=self.optional_store(AuditStore,'audit.sqlite3');self.history=[];self._request_context=None;self._retired=[];self._document_session_id=window.doc.session_id
        body=W.QWidget();layout=W.QVBoxLayout(body);self.setWidget(body)
        bar=W.QHBoxLayout();self.profiles=W.QComboBox();self.profiles.setMinimumWidth(120);bar.addWidget(self.profiles,1)
        button=W.QPushButton('API设置…');button.clicked.connect(self.open_settings);bar.addWidget(button);layout.addLayout(bar)
        self.scope=W.QComboBox();self.scope.addItem('发送当前结构与仿真参数','structure');self.scope.addItem('发送所选层及模型条件','selected');self.scope.addItem('发送结构摘要','summary');layout.addWidget(self.scope)
        self.level=W.QComboBox();self.level.addItem('L1 生成草案，预览后一次采用','L1');self.level.addItem('L0 仅问答与解释','L0');layout.addWidget(self.level)
        self.generation_target=W.QComboBox()
        for label,value in [('完整候选：结构＋参数，缺项允许估算（推荐）','auto'),('传统数值提案（GaAs/AlGaAs）','numerical'),('严格通用蓝图（未知值留空）','blueprint')]:self.generation_target.addItem(label,value)
        self.generation_target.setAccessibleName('一键生成的结构类型')
        self.generation_target.setToolTip('推荐模式一次生成结构、层参数、材料候选及仿真设置，未提供的值采用明确标记的估算/默认假设；确认后即可运行。')
        layout.addWidget(self.generation_target)
        self.prompt=W.QPlainTextEdit();self.prompt.setPlaceholderText('例如：生成3个GaAs量子阱，阱宽8nm，阱间势垒3nm，两侧20nm，Al组分0.3。\n或：只把选中层厚度改为9nm，保留其余参数。');self.prompt.setMaximumHeight(130);layout.addWidget(self.prompt)
        primary=W.QHBoxLayout();self.generate_structure=W.QPushButton('AI一键生成结构与参数');self.fill_parameters=W.QPushButton('AI一键填写参数',body);self.fill_parameters.hide()
        self.generate_structure.setToolTip('只描述目标即可；结构、参数与假设一起预览，确认后导入并运行。未配置API或返回异常时提供明确标记的本地候选。')
        self.fill_parameters.setToolTip('仅修改当前数值项目的参数；完整新建请使用上方统一按钮。')
        self.generate_structure.clicked.connect(lambda:self.request('create'));self.fill_parameters.clicked.connect(lambda:self.request('fill'))
        primary.addWidget(self.generate_structure,1)
        local=W.QPushButton('本地候选');local.clicked.connect(lambda:self.safe(self.local_candidate));local.setToolTip('不调用API，生成明确标注默认值的候选；复杂约束需自行编辑。');primary.addWidget(local);layout.addLayout(primary)
        self.tasks=W.QComboBox()
        for label,task in [('修改选中层或界面','edit'),('仅补充当前数值结构参数','fill'),('解释当前计算结果','explain'),('诊断当前计算问题','diagnose'),('知识问答与资料对照','knowledge'),('按描述设置扫描或优化','plan'),('摘录所选资料中的材料参数','parameters')]:self.tasks.addItem(label,task)
        row=W.QHBoxLayout();row.addWidget(self.tasks,1);b=W.QPushButton('发送');b.clicked.connect(lambda:self.request(self.tasks.currentData()));row.addWidget(b)
        self.cancel_button=W.QPushButton('取消请求');self.cancel_button.setEnabled(False);self.cancel_button.clicked.connect(self.cancel);row.addWidget(self.cancel_button);layout.addLayout(row)
        tools=W.QHBoxLayout()
        for label,fn in [('模板…',self.template_dialog),('粘贴层表…',self.table_dialog),('资料与约束…',self.sources_dialog)]:
            b=W.QPushButton(label);b.clicked.connect(lambda checked=False,f=fn:self.safe(f));tools.addWidget(b)
        layout.addLayout(tools)
        self.source_note=W.QLabel('资料：未选择。只有本次选中的资料会发送。');self.source_note.setWordWrap(True);layout.addWidget(self.source_note)
        self.context_note=W.QLabel('AI提案采用后可一次撤销；数值结果由本机计算。');self.context_note.setWordWrap(True);layout.addWidget(self.context_note)
        self.use_memory=W.QCheckBox('使用本项目已保存的约束');layout.addWidget(self.use_memory)
        self.retrieve_sources=W.QCheckBox('按问题检索本项目已导入资料');layout.addWidget(self.retrieve_sources)
        self.output=W.QPlainTextEdit();self.output.setReadOnly(True);self.output.setMinimumHeight(120);layout.addWidget(self.output,1)
        self.diff=W.QTableWidget(0,4);self.diff.setHorizontalHeaderLabels(['对象／字段','原值','建议值','来源']);self.diff.horizontalHeader().setStretchLastSection(True);self.diff.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);self.diff.setMaximumHeight(180);layout.addWidget(self.diff)
        row=W.QHBoxLayout();self.adopt=W.QPushButton('一次采用全部参数');self.adopt.setEnabled(False);self.adopt.clicked.connect(lambda:self.safe(self.apply_pending));row.addWidget(self.adopt)
        edit=W.QPushButton('编辑／补全草案…');edit.clicked.connect(lambda:self.safe(self.edit_pending));row.addWidget(edit)
        discard=W.QPushButton('放弃草案');discard.clicked.connect(self.discard);row.addWidget(discard);layout.addLayout(row)
        self.blueprint_button=W.QPushButton('编辑／保存通用结构蓝图…');self.blueprint_button.setEnabled(False)
        self.blueprint_button.hide()
        self.blueprint_button.clicked.connect(lambda:self.safe(self.open_generation_editor if self.pending_generation and self.pending_generation.exploration is not None else self.open_blueprint));layout.addWidget(self.blueprint_button)
        self.run_candidate=W.QPushButton('确认候选参数，导入并运行');self.run_candidate.setEnabled(False)
        self.run_candidate.setToolTip('点击即表示确认本次估算与默认假设；候选在主工作区显示、编辑和计算。')
        self.run_candidate.clicked.connect(lambda:self.safe(self.confirm_run));layout.addWidget(self.run_candidate)
        row=W.QHBoxLayout()
        for label,fn in [('检查与计算',self.check_and_calculate),('扫描与优化…',self.research_dialog),('导出报告…',self.export_report)]:
            b=W.QPushButton(label);b.clicked.connect(lambda checked=False,f=fn:self.safe(f));row.addWidget(b)
        layout.addLayout(row)
        row=W.QHBoxLayout()
        for label,fn in [('批量变体与队列…',self.batch_dialog),('能带图辅助录入…',self.band_dialog),('采纳历史…',self.history_dialog)]:
            b=W.QPushButton(label);b.clicked.connect(lambda checked=False,f=fn:self.safe(f));row.addWidget(b)
        layout.addLayout(row)
        self.setMinimumWidth(370);self.reload_profiles()
        if self.startup_warnings:self.output.setPlainText('\n'.join(self.startup_warnings))

    def optional_store(self,factory,filename):
        try:return factory()
        except Exception:
            self.startup_warnings.append(filename+'无法读取，原文件已保留；使用独立恢复文件，原生编辑与计算可继续。')
            original=Path(filename);root=user_data_dir()/'ai'
            recovery=root/(original.stem+'-recovery'+original.suffix)
            try:return factory(path=recovery)
            except Exception:return factory(path=root/(original.stem+'-recovery-'+uuid4().hex+original.suffix))

    def safe(self,fn):
        try:
            if self.window.active_exploration() and getattr(fn,'__name__','') in {'research_dialog','batch_dialog','band_dialog','compare_dialog','export_report','sources_dialog','table_dialog','template_dialog','history_dialog'}:
                raise ValueError('此工具适用于GaAs/AlGaAs项目页。当前通用材料页可直接编辑层表、材料与仿真参数；性能分析请点击能带图旁圆形AI按钮。')
            return fn()
        except Exception as e:self.output.setPlainText('操作未完成：'+str(e))

    def reload_profiles(self):
        old=self.profiles.currentData();self.profiles.clear();self.profiles.addItem('按任务使用已设置的默认配置','__auto__')
        for p in self.settings.profiles:self.profiles.addItem(p.name+' · '+p.model,p.id)
        index=self.profiles.findData(old or '__auto__')
        if index>=0:self.profiles.setCurrentIndex(index)
        if not self.settings.profiles:self.profiles.setItemText(0,'请先配置商用API或本地模型')

    def open_settings(self):
        def run():
            from native_app.dialogs.ai_quick_setup import AIQuickSetupDialog
            AIQuickSetupDialog(self.window,self.settings).exec();self.reload_profiles()
        self.safe(run)

    def selected_ids(self):
        rows={i.row() for i in self.window.layers.selectionModel().selectedRows()}
        return [l.id for i,l in enumerate(self.window.doc.project.structure.layers) if i in rows]

    def show_run_monitor(self):
        from native_app.run_monitor import RunMonitorWindow
        if self.run_monitor is None:self.run_monitor=RunMonitorWindow(self.window,controller=self.run_controller)
        if self.run_controller.latest:self.run_monitor.bind(self.run_controller.latest)
        self.run_monitor.show();self.run_monitor.raise_()

    def observe_run(self):
        if hasattr(self.window,'task_center'):self.window.task_center.show()
        else:self.show_run_monitor()

    def profile_for(self,role='structure'):
        chosen=self.profiles.currentData()
        if chosen=='__auto__':chosen=self.settings.role_defaults.get(role) or self.settings.role_defaults.get('structure') or (self.settings.profiles[0].id if self.settings.profiles else None)
        return next((p for p in self.settings.profiles if p.id==chosen),None)

    def open_sentence(self):
        from native_app.dialogs.sentence_structure import SentenceStructureDialog
        if self.sentence_dialog is None:
            self.sentence_dialog=SentenceStructureDialog(self)
        self.sentence_dialog.open_input()

    def open_advanced_input(self):
        self.show();self.raise_();self.prompt.setFocus()

    def request(self,task,*,sentence=None):
        quick=sentence is not None
        if self.work:
            message='已有生成请求正在运行，请先取消或等待完成。'
            if quick:self.sentence_dialog.set_busy(False,message)
            else:self.output.setPlainText(message)
            return
        self._sentence_request=quick
        try:
            if not quick and task in ('create','fill','edit','plan','parameters') and self.level.currentData()=='L0':raise ValueError('L0仅问答；请切换为L1后生成草案或任务计划')
            self._request_complete=task=='create' and (quick or self.generation_target.currentData()=='auto')
            page=self.window.active_exploration()
            if page and not self._request_complete:
                raise ValueError('当前为通用材料项目。新建结构请使用推荐的完整候选模式；性能预测和结果分析请点击能带图旁的圆形AI按钮。')
            role='vision' if self.images and not quick else 'explain' if task in ('explain','diagnose','knowledge') else 'research' if task=='plan' else 'structure'
            profile=self.profile_for(role)
            text=sentence if quick else self.prompt.toPlainText().strip()
            if not text and self._request_complete:text='生成一个用于初步计算的量子阱结构，未指定项目用默认候选并标注。'
            if quick:self.sentence_dialog.set_busy(True,'正在准备结构与仿真参数…')
            if profile is None and self._request_complete:
                if quick:
                    from backend.app.ai.complete import fallback_generation
                    return self.deliver_generation(fallback_generation(text,'未配置可用API'),text)
                return self.local_candidate('未配置可用API')
            if profile is None:raise ValueError('请先在API设置中配置服务地址、模型和密钥；也可先使用本地模板或粘贴层表')
            if self.images and not quick and not profile.vision:
                alternate=self.settings.role_defaults.get('vision')
                if alternate and alternate!=profile.id:raise ValueError('当前配置未启用图像能力，请选择已配置的视觉模型；不会自动转发到其他服务')
            if not text:raise ValueError('请描述目标结构、要填写的参数或要解释的问题')
            from backend.app.ai.blueprints import needs_blueprint
            target='auto' if quick else self.generation_target.currentData()
            generic=task=='create' and target=='blueprint'
            if task=='create' and target=='numerical' and needs_blueprint(text):
                raise ValueError('请求包含当前求解器未支持的材料，请改选“通用材料蓝图”或“自动识别”后生成')
            p=self.window.doc.project.model_copy(deep=True);session=self.window.doc.session_id
            active_context=self.window.performance_context() if page and not quick else None
            self._request_active_context=active_context
            if quick:
                from native_app.analysis_regions import workspace_revision
                self._archive_input={'request':text}
                self._sentence_revision=workspace_revision(self.window)
            else:
                self._archive_input=page.read_value().model_dump(mode='json') if page else p.model_dump(mode='json')
                self._request_active_fingerprint=self.window.performance_context()['fingerprint']
            context=TaskContext.create(p,session);scope='summary' if quick else self.scope.currentData();selected=[] if quick else self.selected_ids()
            if task=='create' and scope=='selected':raise ValueError('生成完整结构需选择当前结构范围；修改所选层请使用编辑任务')
            sources=[] if quick else list(self.sources);images=() if quick else tuple(self.images)
            knowledge_id=page.workspace_id if page else p.id
            if not quick and self.retrieve_sources.isChecked():
                found=self.knowledge.search(text,project_id=knowledge_id,limit=8)
                ids={getattr(s,'id',None) if not isinstance(s,dict) else s.get('id') for s in sources}
                sources.extend(s for s in found if s.id not in ids)
            memory={k:v for k,v in self.knowledge.get_memory(knowledge_id).items() if not k.startswith('_')} if not quick and self.use_memory.isChecked() else {}
            result=None if quick else self.window.current_result()
            result=self.window.doc.result if result else None
            if task=='diagnose':result=getattr(self.window,'last_diagnostic',None) or result
            self._request_context=context;self._request_sources=deepcopy(sources);self._request_profile=(profile.id,profile.model);self.adopt.setEnabled(False)
            self._complete_prompt=text
            self.pending_generation=None;self.generation_context=None;self.run_candidate.setEnabled(False)
            self.pending=None;self.pending_blueprint=None;self.blueprint_context=None;self.blueprint_button.setEnabled(False);self.blueprint_button.hide();self.diff.setRowCount(0)
            def call(progress,cancel):
                if self._request_complete:
                    extra={'current_context':{}} if quick else {'current_context':active_context} if active_context else {}
                    return self.assistant.generate_complete(profile,p,text,scope=scope,selected_ids=selected,sources=sources,images=images,memory=memory,cancel=cancel,**extra)
                if generic:
                    return self.assistant.create_blueprint(profile,p,text,scope=scope,selected_ids=selected,sources=sources,images=images,memory=memory,cancel=cancel)
                if task in ('create','fill','edit'):
                    return self.assistant.propose(profile,p,session,task,text,scope=scope,selected_ids=selected,sources=sources,images=images,memory=memory,cancel=cancel)
                if task=='plan':return self.assistant.plan(profile,p,text,scope=scope,selected_ids=selected,sources=sources,images=images,memory=memory,cancel=cancel)
                if task=='parameters':return self.assistant.extract_parameters(profile,p,text,scope=scope,selected_ids=selected,sources=sources,images=images,cancel=cancel)
                return self.assistant.explain(profile,p,text,result=result,task=task,scope=scope,selected_ids=selected,sources=sources,images=images,memory=memory,cancel=cancel)
            work=Work('AI '+task,call,profile.timeout_seconds+1);self.work=work
            self._run_id=self.run_controller.begin('AI '+task,cancel=work.cancelled.set,context=context,model=profile.model,provider_id=profile.id)
            run_id=self._run_id
            work.signals.event.connect(lambda event,r=run_id:self.run_controller.receive(r,event))
            from backend.app.ai.relay import PublicEventRelay
            self.client.event_callback=PublicEventRelay(work.signals.event.emit)
            work.signals.finished.connect(self._finished);work.signals.failed.connect(self._failed)
            self.cancel_button.setEnabled(True);self.output.setPlainText('正在请求 '+profile.name+' / '+profile.model+'。草案完成并通过本地检查前不会改变项目。')
            if generic:self.output.appendPlainText('生成目标：通用结构蓝图。保留周期和未知参数，可编辑、保存与导出；不会直接替换数值计算项目。')
            if self._request_complete:self.output.appendPlainText('结构与参数一起生成；缺项提供候选估算，完成后请核对假设并点击“确认候选参数，导入并运行”。')
            self.pool.start(work)
            if quick:self.sentence_dialog.set_busy(True,'正在通过'+profile.name+'生成结构，完成后将在主窗口计算能带。')
            else:self.observe_run()
        except Exception as e:
            message='请求未发出：'+str(e)
            self.output.setPlainText(message)
            if quick:self.finish_sentence(message)

    def _finished(self,kind,value):
        work=self.work;self.work=None;self.cancel_button.setEnabled(False)
        self.client.event_callback=None
        if work is not None:self._retired.append(work)
        if work is None or work.cancelled.is_set():
            self.run_controller.finish(self._run_id,'cancelled');self.output.setPlainText('请求已取消，项目未改变');self.finish_sentence('请求已取消。');return
        if not self.active_request_fresh():
            self.archive_output(value);self.run_controller.finish(self._run_id,'stale');self.output.setPlainText('当前项目已改变，过期AI候选未采用；可在任务中心查看只读旧快照。');self.finish_sentence('当前项目已改变。可重新点击搭建并计算。');return
        if not self._request_context.matches(self.window.doc.project,self.window.doc.session_id):
            self.run_controller.finish(self._run_id,'stale')
            self.archive_output(value);self.output.setPlainText('请求完成，但当前文档或参数已改变；旧输出未采用，可在任务中心查看只读记录。');self.finish_sentence('当前项目已改变。可重新点击搭建并计算。');return
        self.run_controller.finish(self._run_id,'completed')
        from backend.app.catalog.models import Blueprint
        from backend.app.ai.complete import GenerationResult
        if isinstance(value,GenerationResult):self.deliver_generation(value,self._complete_prompt)
        elif isinstance(value,Blueprint):self.preview_blueprint(value)
        elif hasattr(value,'candidate'):self.preview_compiled(value)
        elif kind=='AI plan':self.safe(lambda:self.research_dialog(value))
        elif kind=='AI parameters':
            for record in value:self.knowledge.add_parameter_candidate(record)
            self.output.setPlainText(f'已整理{len(value)}条材料参数候选，全部保留为待核验。可在资料与约束的材料候选页审阅；尚未用于计算。')
        else:
            self.explanation=str(value);self.explanation_context=self._request_context;self.explanation_sources=deepcopy(getattr(self,'_request_sources',[]))
            self.output.setPlainText('AI说明（依据本次输入，仍需核对）\n'+self.explanation)

    def archive_output(self,value):
        from native_app.stale_archive import StaleOutputArchive
        return StaleOutputArchive().try_add('AI结构建议',getattr(self,'_archive_input',{}),value)

    def _failed(self,state,error):
        cancelled=bool(self.work and self.work.cancelled.is_set())
        self.client.event_callback=None
        if self._run_id:
            wire=self.run_controller.runs[self._run_id].get('wire_status')
            self.run_controller.finish(self._run_id,wire if wire in {'cancelled','timed_out'} else state)
        if self.work:self._retired.append(self.work)
        self.work=None;self.cancel_button.setEnabled(False)
        if getattr(self,'_request_complete',False) and not cancelled and state!='cancelled' and self._request_context and self._request_context.matches(self.window.doc.project,self.window.doc.session_id) and self.active_request_fresh():
            from backend.app.ai.complete import fallback_generation
            text=getattr(self,'_complete_prompt',self.prompt.toPlainText())
            self.deliver_generation(fallback_generation(text,'AI请求未完成：'+error),text)
            return
        label={'failed':'失败','cancelled':'已取消','timed_out':'超时'}.get(state,state)
        self.output.setPlainText('AI任务'+label+'：'+error)
        self.finish_sentence(self.output.toPlainText())

    def finish_sentence(self,message):
        if self._sentence_request:
            self._sentence_request=False
            self.sentence_dialog.set_busy(False,message)

    def deliver_generation(self,value,text):
        if not self._sentence_request:
            return self.preview_generation(value)
        if value.exploration is None:
            self._request_context=TaskContext.create(self.window.doc.project,self.window.doc.session_id)
            self.preview_generation(value)
            self.finish_sentence(value.notice or '结构已保留为蓝图，请在高级助手中调整后计算。')
            self.show();self.raise_()
            return
        try:
            page=self.window.show_exploration(value.exploration,candidate=True)
            page.set_generation_details(text,value)
            page.start()
            message=f'已搭建{len(value.exploration.layers)}层结构 · {value.blueprint.name}'
            self.output.setPlainText(message+'\n'+value.notice)
            self.window.statusBar().showMessage(message,6500)
            self.finish_sentence(message)
            self.sentence_dialog.accept()
        except Exception as error:
            self.finish_sentence('搭建遇到问题：'+str(error))

    def active_request_fresh(self):
        if self._sentence_request:
            from native_app.analysis_regions import workspace_revision
            return self._sentence_revision==workspace_revision(self.window)
        fingerprint=getattr(self,'_request_active_fingerprint',None)
        if fingerprint is None:return True
        try:return fingerprint==self.window.performance_context()['fingerprint']
        except ValueError:return False

    def cancel(self):
        if self.work:
            self.work.cancelled.set();self.output.setPlainText('已请求取消。正在进行的网络读取将在读取超时或返回后结束，输出不会应用。')

    def local_candidate(self,reason='用户选择本地默认候选'):
        if self.work:raise ValueError('请等待或取消当前请求后再生成候选')
        if self.level.currentData()=='L0':raise ValueError('请切换L1后生成候选')
        from backend.app.ai.complete import fallback_generation
        self._request_context=TaskContext.create(self.window.doc.project,self.window.doc.session_id)
        # Do not inherit the previous paid request's provider/source attribution.
        self._request_sources=[]
        if hasattr(self,'_request_profile'):del self._request_profile
        self.preview_generation(fallback_generation(self.prompt.toPlainText().strip() or '做一个量子阱',reason))

    def preview_generation(self,value):
        from backend.app.ai.complete import compile_numerical
        compiled=None;notice=value.notice
        if value.numerical_compatible and value.exploration is not None:
            try:compiled=compile_numerical(self.window.doc.project,value,self.window.doc.session_id)
            except ValueError as e:notice+='\n原项目保留；此候选可在主工作区新页运行：'+str(e)
        if compiled:self.preview_compiled(compiled)
        else:self.preview_blueprint(value.blueprint)
        self.pending_generation=value;self.generation_context=self._request_context;self._generation_editor=None
        self.run_candidate.setEnabled(value.exploration is not None)
        self.blueprint_button.setText('编辑结构、材料与仿真参数…' if value.exploration is not None else '编辑／保存超限结构蓝图…');self.blueprint_button.show();self.blueprint_button.setEnabled(True)
        rows=sum(b.repeat*len(b.layers) for b in value.blueprint.blocks)
        lines=[value.blueprint.name,f'结构与参数完整候选：{rows}层；未给定项目已用明确标记的估算/默认值补齐。',notice,
               '运行方式：确认后导入主项目并计算。' if compiled else '运行方式：在主工作区预览并编辑，确认后使用候选材料参数计算。',
               '参考依据：仅使用本次选中资料、AI通用知识或内置种子；未启用独立联网检索时不代表已完成在线调研。']
        for block in value.blueprint.blocks:
            lines.append(f'\n{block.label} × {block.repeat}周期')
            for l in block.layers:lines.append(f'  {l.material}：{l.thickness_nm:g}nm；ND={l.donors_cm3:g}、NA={l.acceptors_cm3:g}cm⁻³')
        if value.exploration:
            lines.append('\n材料候选依据（可编辑）：')
            for m in value.exploration.materials:lines.append(f'{m.material}：Ec={m.ec_ev:g}eV，Eg={m.gap_ev:g}eV，me={m.electron_mass:g}m₀，mh={m.hole_mass:g}m₀，ε={m.dielectric:g}\n  {m.basis}')
        lines+=['\n估算、默认假设及待确认项：']+value.assumptions
        self.output.setPlainText('\n'.join(line for line in lines if line))
        if compiled is None and value.exploration is not None:
            self._generation_editor=self.window.show_exploration(value.exploration,candidate=True)
            self.output.appendPlainText('\n候选已在主工作区预览：左侧层表、右侧能带。确认后在当前页计算和保存。')

    def make_exploration_dialog(self):
        if not self.pending_generation or self.pending_generation.exploration is None:raise ValueError('请先生成可运行的完整候选')
        previous=getattr(self,'_generation_editor',None)
        if previous is not None:
            if not getattr(previous,'_plots_closed',False):self.window.project_tabs.setCurrentWidget(previous);return previous
            self.pending_generation.exploration=previous.read_value()
        if not self.generation_context or not self.generation_context.matches(self.window.doc.project,self.window.doc.session_id):raise ValueError('候选已过期，请重新生成')
        dialog=self.window.show_exploration(self.pending_generation.exploration,candidate=True);self._generation_editor=dialog
        return dialog

    def open_generation_editor(self):
        dialog=self.make_exploration_dialog()
        # Editing provisional constants makes the exploration window authoritative;
        # an old validated proposal must not remain adoptable beside edited values.
        self.pending=None;self.adopt.setEnabled(False);self.diff.hide()
        self.output.appendPlainText('\n当前候选已在主工作区编辑；后续计算和保存使用当前页的最新参数。')
        dialog.show();return dialog

    def confirm_run(self):
        if not self.pending_generation:raise ValueError('请先一键生成结构与参数')
        editor=getattr(self,'_generation_editor',None)
        if editor is None or getattr(editor,'_plots_closed',False):
            if not self.generation_context or not self.generation_context.matches(self.window.doc.project,self.window.doc.session_id):raise ValueError('候选已过期，请重新生成')
        if self.pending and getattr(self,'_generation_editor',None) is None:
            self.window.project_tabs.setCurrentIndex(0);self.apply_pending();self.run_candidate.setEnabled(False);self.window.calculate()
        else:
            dialog=self.open_generation_editor();dialog.start()
            self.output.appendPlainText('\n已在主工作区采用当前结构并开始计算；工具栏保存和导出跟随当前项目页。')

    def open_exploration_project(self):
        path,_=W.QFileDialog.getOpenFileName(self.window,'打开探索项目','','探索项目 (*.epiexplore.json);;JSON (*.json)')
        if path:
            return self.window.open_project_path(path)

    def preview_payload(self,payload):
        compiled=compile_proposal(self.window.doc.project,payload,self.window.doc.session_id)
        self.preview_compiled(compiled);return compiled

    def preview_compiled(self,compiled):
        self.pending_generation=None;self.generation_context=None;self.run_candidate.setEnabled(False)
        self.pending_blueprint=None;self.blueprint_context=None;self.blueprint_button.setEnabled(False);self.blueprint_button.hide();self.diff.show()
        self.pending=compiled;self.diff.setRowCount(len(compiled.differences))
        for row,d in enumerate(compiled.differences):
            values=[str(d.get('object',''))[:20]+' / '+d.get('field',''),display(d.get('before')),display(d.get('after')),d.get('source','AI')]
            for col,value in enumerate(values):
                item=W.QTableWidgetItem(value[:120]);item.setToolTip(value);self.diff.setItem(row,col,item)
        self.diff.resizeColumnsToContents();self.diff.setColumnWidth(0,155);self.diff.setColumnWidth(1,95);self.diff.setColumnWidth(2,95)
        ls=compiled.candidate.structure.layers
        lines=[compiled.title,compiled.summary,f'拟采用结构：{len(ls)}层，总厚{sum(l.thickness_nm for l in ls):g}nm']
        for i,l in enumerate(ls):lines.append(f'{i+1}  {l.material}  x={l.al_fraction:g}  {l.thickness_nm:g}nm  ND={l.donors_cm3:g}cm⁻³  NA={l.acceptors_cm3:g}cm⁻³')
        for label,items in [('待填写／核对',compiled.questions),('建议假设',compiled.assumptions),('模型提醒',compiled.warnings)]:
            if items:lines.append(label+'：\n'+'\n'.join(items))
        self.output.setPlainText('\n'.join(lines));self.adopt.setEnabled(compiled.apply_allowed)

    def apply_pending(self):
        if self.pending is None:raise ValueError('没有可采用的草案')
        self.window.project_tabs.setCurrentIndex(0)
        before=self.window.doc.project.model_dump(mode='json');compiled=self.pending
        apply_proposal(self.window.doc,compiled)
        record={'event':'adopt','time':now(),'task':compiled.title,'base_snapshot_key':compiled.base_snapshot_key,
                'candidate_key':compiled.candidate_key,'adopted_key':digest(self.window.doc.project.model_dump()),
                'payload':compiled.payload,'input_snapshot':self.window.doc.project.model_dump(mode='json')}
        if hasattr(self,'_request_profile'):record.update(provider_id=self._request_profile[0],model=self._request_profile[1])
        self.history.append(record);self.history=self.history[-50:]
        # Accepted snapshots are project-local and never automatically sent as conversation history.
        try:self.audit.append(self.window.doc.project.id,record)
        except Exception:self.output.appendPlainText('提示：本次已采用，但历史写入失败，请保存项目。')
        self.window.refresh();self.adopt.setEnabled(False);self.output.appendPlainText('\n已一次采用全部更改，可使用Ctrl+Z撤销。请计算以获得实际能带。')

    def discard(self):
        self.pending_generation=None;self.generation_context=None;self.run_candidate.setEnabled(False)
        self.pending_blueprint=None;self.blueprint_context=None;self.blueprint_button.setEnabled(False);self.blueprint_button.hide();self.diff.show()
        self.pending=None;self.diff.setRowCount(0);self.adopt.setEnabled(False);self.output.setPlainText('草案已放弃，当前结构未改变。')

    def edit_pending(self):
        if self.pending_generation:return self.open_generation_editor() if self.pending_generation.exploration is not None else self.open_blueprint()
        if self.pending_blueprint is not None:return self.open_blueprint()
        if self.pending is None:raise ValueError('请先生成或导入草案')
        from native_app.dialogs.ai_proposal import AIProposalDialog
        dialog=AIProposalDialog(self.window,self.pending)
        if dialog.exec()==W.QDialog.DialogCode.Accepted:self.preview_compiled(dialog.value)

    def preview_blueprint(self,blueprint):
        self.blueprint_button.setText('编辑／保存通用结构蓝图…')
        self.pending_generation=None;self.generation_context=None;self.run_candidate.setEnabled(False)
        from backend.app.catalog.service import validate_blueprint
        self.pending_blueprint=validate_blueprint(blueprint);self.blueprint_context=self._request_context
        self.pending=None;self.adopt.setEnabled(False);self.diff.setRowCount(0);self.diff.hide();self.blueprint_button.setEnabled(True);self.blueprint_button.show()
        total=sum(b.repeat*len(b.layers) for b in blueprint.blocks)
        lines=[blueprint.name,f'通用结构蓝图：{len(blueprint.blocks)}个层块，展开共{total}层',blueprint.description,
               '当前数值项目未改变。请点击“编辑／保存通用结构蓝图”补全并保存，或导出JSON/CSV。',
               '层序沿生长+z；待填不等于0；此蓝图尚不能用于当前数值求解器。']
        for block in blueprint.blocks:
            lines.append(f'\n{block.label} × {block.repeat}周期')
            for layer in block.layers:
                thickness='待填' if layer.thickness_nm is None else f'{layer.thickness_nm:g}nm'
                lines.append(f'  {layer.material}  厚度={thickness}  ND={display(layer.donors_cm3)}  NA={display(layer.acceptors_cm3)}')
        if blueprint.assumptions:lines+=['\n建议假设：']+blueprint.assumptions
        lines+=['\n限制与待核对：']+blueprint.limitations
        self.output.setPlainText('\n'.join(lines))

    def make_blueprint_dialog(self):
        if self.pending_blueprint is None:raise ValueError('没有可编辑的通用蓝图')
        if not self.blueprint_context or not self.blueprint_context.matches(self.window.doc.project,self.window.doc.session_id):
            raise ValueError('蓝图已过期，请重新生成')
        from native_app.dialogs.structure_catalog import StructureCatalogDialog
        dialog=StructureCatalogDialog(self.window)
        identifier=self.pending_blueprint.blueprint_id
        saved=any(dialog.saved.item(i).data(QtCore.Qt.ItemDataRole.UserRole)==identifier for i in range(dialog.saved.count()))
        blueprint=dialog.store.load(identifier) if saved else self.pending_blueprint
        dialog.show_blueprint(blueprint,unsaved=not saved)
        return dialog

    def open_blueprint(self):
        dialog=self.make_blueprint_dialog()
        dialog.exec()
        identifier=self.pending_blueprint.blueprint_id
        if any(dialog.saved.item(i).data(QtCore.Qt.ItemDataRole.UserRole)==identifier for i in range(dialog.saved.count())):
            self.preview_blueprint(dialog.store.load(identifier))

    def preview_table(self,text,order='growth'):
        layers=parse_layer_table(text,order)
        return self.preview_payload({'title':'层表导入','summary':'请核对生长方向和单位','operations':[{'op':'create_structure','layers':layers,'substrate':self.window.doc.project.structure.substrate}],'questions':[],'assumptions':[],'sources':[]})

    def table_dialog(self):
        d=W.QDialog(self.window);d.setWindowTitle('粘贴外延层表');d.resize(700,500);layout=W.QVBoxLayout(d)
        layout.addWidget(W.QLabel('列名示例：material, al_fraction, thickness_nm。支持CSV或Excel复制的制表符文本。'))
        order=W.QComboBox();order.addItem('从衬底向表面（生长顺序）','growth');order.addItem('从表面向衬底','surface');layout.addWidget(order)
        edit=W.QPlainTextEdit();edit.setPlaceholderText('material,al_fraction,thickness_nm\nAlGaAs,0.3,20\nGaAs,0,8\nAlGaAs,0.3,20');layout.addWidget(edit)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);layout.addWidget(buttons);buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject)
        if d.exec()==W.QDialog.DialogCode.Accepted:self.preview_table(edit.toPlainText(),order.currentData())

    def template_dialog(self):
        from native_app.dialogs.ai_templates import AITemplatesDialog
        dialog=AITemplatesDialog(self.window)
        if dialog.exec()==W.QDialog.DialogCode.Accepted:self.preview_payload(dialog.value)

    def compare_dialog(self):
        from native_app.dialogs.ai_compare import AICompareDialog
        profile=self.profile_for('explain')
        if profile is None:raise ValueError('请先配置用于结果解释的API或本地模型')
        AICompareDialog(self.window,self.client,profile).exec()

    def sources_dialog(self):
        from native_app.dialogs.ai_sources import AISourcesDialog
        dialog=AISourcesDialog(self.window,project_id=self.window.doc.project.id,store=self.knowledge)
        extraction=[];dialog.parameter_extract_requested.connect(lambda chunks:extraction.append(chunks))
        if dialog.exec()==W.QDialog.DialogCode.Accepted:
            self.sources=list(dialog.selected_sources);self.images=list(dialog.selected_images)
            self.source_note.setText(f'本次选择：{len(self.sources)}段资料，{len(self.images)}张图像；未选择的文件不会发送。')
            if extraction:
                if not self.prompt.toPlainText().strip():self.prompt.setPlainText('提取所选资料中明确标注的材料参数，保留原文单位、条件和来源，未知值保持未知。')
                self.request('parameters')

    def research_dialog(self,plan=None):
        from native_app.dialogs.ai_research import AIResearchDialog
        dialog=AIResearchDialog(self.window)
        if plan is not None:dialog.load_plan(plan)
        dialog.exec()

    def batch_dialog(self):
        from native_app.dialogs.ai_batch import AIBatchDialog
        AIBatchDialog(self.window).exec()

    def band_dialog(self):
        from native_app.dialogs.ai_band import AIBandDialog
        profile=self.profile_for('vision')
        if profile is None:raise ValueError('请先配置具有图像输入能力的模型')
        dialog=AIBandDialog(self.window,self.client,profile)
        if dialog.exec()==W.QDialog.DialogCode.Accepted:
            value=dialog.value
            def apply(p):
                p['target'].update(points=value['points'],calibrated=True)
                p['sketch'].update(value['sketch'])
            self.window.doc.change(apply);self.window.refresh()

    def history_dialog(self):
        rows=self.audit.list(self.window.doc.project.id)
        d=W.QDialog(self.window);d.setWindowTitle('AI采纳历史与复现');d.resize(850,600);layout=W.QVBoxLayout(d)
        table=W.QListWidget();details=W.QPlainTextEdit();details.setReadOnly(True);layout.addWidget(table);layout.addWidget(details,1)
        for r in rows:table.addItem(r.get('time','')[:19]+' · '+r.get('task','结构提案'))
        table.currentRowChanged.connect(lambda i:details.setPlainText(json.dumps(rows[i],ensure_ascii=False,indent=2)) if i>=0 else None)
        if rows:table.setCurrentRow(len(rows)-1)
        b=W.QPushButton('导出完整采纳记录…');layout.addWidget(b)
        def save():
            path,_=W.QFileDialog.getSaveFileName(d,'导出采纳记录','AI采纳历史.json','JSON (*.json)')
            if path:Path(path).write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
        b.clicked.connect(lambda:self.safe(save));d.exec()

    def document_changed(self):
        p=self.window.doc.project;session=self.window.doc.session_id
        page=self.window.active_exploration()
        source_session=page.workspace_id if page else session
        if source_session!=self._document_session_id:
            self._document_session_id=source_session;self.sources=[];self.images=[];self.history=[]
            self.explanation='';self.explanation_context=None;self.explanation_sources=[];self.use_memory.setChecked(False);self.retrieve_sources.setChecked(False)
            self.source_note.setText('文档已切换，本次选中的资料已清空。')
        stale=self.pending is not None and not self.pending.context.matches(p,session)
        blueprint_stale=self.pending_blueprint is not None and (not self.blueprint_context or not self.blueprint_context.matches(p,session))
        generation_fresh=self.pending_generation is not None and self.generation_context is not None and self.generation_context.matches(p,session)
        editor=getattr(self,'_generation_editor',None)
        if self.pending_generation is not None and editor is not None and not getattr(editor,'_plots_closed',False):generation_fresh=True
        self.run_candidate.setEnabled(bool(generation_fresh and self.pending_generation.exploration is not None and (self.pending is None or self.pending.apply_allowed)))
        self.blueprint_button.setEnabled(bool(self.pending_blueprint and not blueprint_stale))
        self.adopt.setEnabled(bool(self.pending and self.pending.apply_allowed and not stale))
        self.context_note.setText('草案已过期，请重新生成。' if stale or blueprint_stale else 'AI说明对应旧输入，请重新生成。' if self.explanation_context and not self.explanation_context.matches(p,session) else 'AI提案采用后可一次撤销；数值结果由本机计算。')

    def check_and_calculate(self):
        if self.window.active_exploration():return self.window.calculate()
        if self.pending_generation:return self.confirm_run()
        issues=check_project(self.window.doc.project)
        self.output.setPlainText('\n'.join(i['message'] for i in issues) or '当前结构与材料能力检查通过，正在本机计算。')
        if any(i['severity'] in ('error','question') for i in issues):return
        self.window.calculate()

    def export_report(self):
        from backend.app.ai.reporting import export_report
        p=self.window.doc.project
        valid_explanation=self.explanation if self.explanation_context and self.explanation_context.matches(p,self.window.doc.session_id) else ''
        result=self.window.doc.result if self.window.current_result() else None
        research=getattr(self.window,'ai_research_result',None)
        if research:
            from backend.app.schemas import Project
            from backend.app.fingerprints import physics_key
            snap=Project.model_validate(research['input_snapshot'])
            if snap.id!=p.id or physics_key(snap)!=physics_key(p):research=None
        data=export_report(p,result,explanation=valid_explanation,sources=self.explanation_sources if valid_explanation else self.sources,history=self.audit.list(p.id),research=research)
        path,_=W.QFileDialog.getSaveFileName(self.window,'导出可编辑报告与复现数据',p.name+'-AI报告.zip','ZIP (*.zip)')
        if path:Path(path).write_bytes(data);self.output.appendPlainText('\n已导出报告、输入快照及原始数值数据。')

    def shutdown(self):
        if self.work:self.work.cancelled.set()
        return self.pool.activeThreadCount()==0
