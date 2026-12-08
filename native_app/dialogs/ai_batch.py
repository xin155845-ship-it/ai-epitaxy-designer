"""Explicit, finite local calculation variants with independently guarded adoption."""
from copy import deepcopy
from dataclasses import asdict
import json
import math
from pathlib import Path
from PySide6 import QtCore, QtWidgets as W
from backend.app.schemas import Project
from backend.app.fingerprints import digest, result_matches
from backend.app.ai.proposals import compile_proposal, apply_proposal
from backend.app.physics.core import simulate
from native_app.task_manager import TaskManager, TERMINAL


class AIBatchDialog(W.QDialog):
    fields = {'thickness_nm':'厚度（nm）', 'al_fraction':'Al组分x',
              'donors_cm3':'施主ND（cm⁻³）', 'acceptors_cm3':'受主NA（cm⁻³）'}

    def __init__(self, window):
        super().__init__(window)
        self.window=window
        self.manager=TaskManager(self,max_queue=32,current_context=lambda:(window.doc.project,window.doc.session_id))
        if hasattr(window,'task_center'):window.task_center.observe_manager(self.manager,'批量计算')
        self.records={};self.proposals={};self._closing=False;self._drained=False
        if not hasattr(window,'ai_batch_results'):window.ai_batch_results=[]
        self.setWindowTitle('有限参数变体与计算队列');self.resize(1060,720)
        layout=W.QVBoxLayout(self);layout.setSpacing(12)
        intro=W.QLabel('仅执行明确列出的本机计算；每批最多32项。保留当前全部电荷、边界和精度设置，结果须逐项选择采用。')
        intro.setWordWrap(True);layout.addWidget(intro)
        form=W.QFormLayout();self.layer_combo=W.QComboBox();self.field_combo=W.QComboBox()
        for layer in window.doc.project.structure.layers:
            self.layer_combo.addItem(f'{layer.material} · {layer.thickness_nm:g}nm · {layer.id}'+(' · 已锁定' if layer.locked else ''),layer.id)
        for key,label in self.fields.items():self.field_combo.addItem(label,key)
        self.lower=W.QLineEdit('6');self.upper=W.QLineEdit('10');self.count=W.QSpinBox();self.count.setRange(1,32);self.count.setValue(3)
        form.addRow('目标层（稳定ID）',self.layer_combo);form.addRow('单一变量',self.field_combo)
        limits=W.QHBoxLayout();limits.addWidget(W.QLabel('下限'));limits.addWidget(self.lower);limits.addWidget(W.QLabel('上限'));limits.addWidget(self.upper);limits.addWidget(W.QLabel('数量'));limits.addWidget(self.count)
        form.addRow('候选范围',limits);layout.addLayout(form)
        self.preview=W.QPlainTextEdit();self.preview.setReadOnly(True);self.preview.setMaximumHeight(110);layout.addWidget(self.preview)
        controls=W.QHBoxLayout()
        for label,handler in [('预览候选与预算',self.preview_variants),('确认候选并入队',self.enqueue_preview),('加入当前结构计算',self.add_calculation)]:
            b=W.QPushButton(label);b.clicked.connect(lambda checked=False,fn=handler:self._safe(fn));controls.addWidget(b)
        layout.addLayout(controls)
        self.queue_table=W.QTableWidget(0,5);self.queue_table.setHorizontalHeaderLabels(['任务/候选','状态','进度','计算参数','错误/提示'])
        self.queue_table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows);self.queue_table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.queue_table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue_table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);layout.addWidget(self.queue_table,1)
        buttons=W.QHBoxLayout()
        for label,handler in [('暂停后续任务',self.pause_queue),('继续队列',self.resume_queue),('取消选中',self.cancel_selected),('采用选中结果',self.apply_selected),('导出完整历史',self._export_dialog),('关闭',self.close)]:
            b=W.QPushButton(label);b.clicked.connect(lambda checked=False,fn=handler:self._safe(fn));buttons.addWidget(b)
        layout.addLayout(buttons)
        self.status=W.QLabel('就绪。暂停只影响尚未开始的任务。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self._preview=None
        self.manager.completed.connect(self._completed);self.manager.failed.connect(self._failed)
        self.manager.progressed.connect(self._progress);self.manager.state_changed.connect(self._state)
        self.timer=QtCore.QTimer(self);self.timer.setInterval(100);self.timer.timeout.connect(self._refresh);self.timer.start()

    def _safe(self,fn):
        try:fn()
        except (ValueError,TypeError,OSError) as error:self.status.setText(str(error))

    def _compile(self,base,session,layer_id,field,value):
        if field not in self.fields:raise ValueError('不支持的变体字段')
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):raise ValueError('候选值必须为有限数值')
        payload=dict(title='有限参数变体',summary=f'{layer_id}: {field}={value}',questions=[],assumptions=[],sources=[],operations=[dict(op='set_layer',layer_id=layer_id,changes={field:float(value)})])
        compiled=compile_proposal(base,payload,session)
        if not compiled.valid:raise ValueError('；'.join(compiled.questions))
        return compiled

    def _variants(self,layer_id,field,values):
        values=list(values)
        if not 1<=len(values)<=32:raise ValueError('每批必须包含1至32个候选')
        if self.manager.pending_count+len(values)>32:raise ValueError('队列预算最多32个待完成任务')
        base=self.window.doc.project.model_copy(deep=True);session=self.window.doc.session_id
        proposals=[self._compile(base,session,layer_id,field,value) for value in values]
        return base,session,proposals

    def queue_variants(self,layer_id,field,values):
        base,session,proposals=self._variants(layer_id,field,values)
        return [self._submit(base,session,p.candidate,p,{'layer_id':layer_id,'field':field,'value':getattr(next(l for l in p.candidate.structure.layers if l.id==layer_id),field)}) for p in proposals]

    def preview_variants(self):
        lo=float(self.lower.text());hi=float(self.upper.text());count=self.count.value()
        values=[lo] if count==1 else [lo+(hi-lo)*i/(count-1) for i in range(count)]
        lid=self.layer_combo.currentData();field=self.field_combo.currentData()
        base,session,proposals=self._variants(lid,field,values)
        self._preview=(lid,field,values,digest(base.model_dump()),session)
        self.preview.setPlainText(f'预算：{count}次完整计算；无AI调用。\n'+ '\n'.join(f'{i+1}. {p.summary}' for i,p in enumerate(proposals)))

    def enqueue_preview(self):
        if self._preview is None:raise ValueError('请先预览候选与预算')
        lid,field,values,snapshot,session=self._preview
        if snapshot!=digest(self.window.doc.project.model_dump()) or session!=self.window.doc.session_id:raise ValueError('预览已过期，请重新预览')
        self.queue_variants(lid,field,values);self._preview=None

    def add_calculation(self,project=None):
        if self.manager.pending_count>=32:raise ValueError('队列预算最多32个待完成任务')
        base=self.window.doc.project.model_copy(deep=True)
        candidate=Project.model_validate((project or base).model_dump())
        if candidate.model_dump()!=base.model_dump():raise ValueError('其他结构请通过明确的参数变体入队')
        return self._submit(base,self.window.doc.session_id,candidate,None,{'kind':'current_calculation'})

    def _submit(self,base,session,candidate,proposal,options):
        snapshot=candidate.model_copy(deep=True)
        options=deepcopy(dict(options,candidate=snapshot.model_dump(mode='json')))
        tid=self.manager.submit('变体计算' if proposal else '当前结构计算',base,options,document_session_id=session,fn=lambda progress,cancel,p=snapshot:simulate(p,progress=progress,cancel=cancel))
        record=dict(task_id=tid,state=self.manager.states[tid],context=asdict(self.manager.jobs[tid].context),base=base.model_dump(mode='json'),candidate=snapshot.model_dump(mode='json'),options=deepcopy(options),created_at=self.manager.jobs[tid].created_at,result=None,error='',progress=[0,0],applied=False,proposal=deepcopy(proposal.payload) if proposal else None,differences=deepcopy(proposal.differences) if proposal else [])
        self.records[tid]=record;self.proposals[tid]=proposal;self.window.ai_batch_results.append(record)
        self._refresh();return tid

    def pause_queue(self):
        self.manager.pause();self.status.setText('已暂停后续任务；正在运行的计算继续完成。')

    def resume_queue(self):
        self.manager.resume();self.status.setText('队列已继续。')

    def _selected(self):
        row=self.queue_table.currentRow()
        if row<0:raise ValueError('请先选择一个任务')
        return self.queue_table.item(row,0).data(QtCore.Qt.ItemDataRole.UserRole)

    def cancel_selected(self):self.manager.cancel(self._selected());self._refresh()

    def apply_selected(self):
        tid=self._selected();record=self.records[tid];doc=self.window.doc
        if record['state']!='succeeded' or record['applied']:raise ValueError('仅可采用未采用的成功结果')
        if doc.session_id!=record['context']['document_session_id'] or digest(doc.project.model_dump())!=digest(record['base']):raise ValueError('结果已过期，结构或文档已改变')
        candidate=Project.model_validate(record['candidate']);result=record['result']
        if not result_matches(candidate,result):raise ValueError('结果未通过预测有效性与输入一致性检查')
        proposal=self.proposals[tid]
        if proposal:
            if proposal.candidate.model_dump()!=candidate.model_dump():raise ValueError('候选已改变')
            apply_proposal(doc,proposal)
        if not result_matches(doc.project,result):raise ValueError('采用结果与当前输入不一致')
        doc.result=deepcopy(result);record['applied']=True
        if callable(getattr(self.window,'refresh',None)):self.window.refresh()
        self.status.setText('已采用结果；参数变更可一次撤销。');self._refresh()

    def _completed(self,context,kind,value):
        if context.task_id in self.records:self.records[context.task_id].update(result=deepcopy(value),state='succeeded')
        self._refresh()

    def _failed(self,context,state,error):
        if context.task_id in self.records:self.records[context.task_id].update(state=state,error=error)
        self._refresh()

    def _state(self,tid,state):
        if tid in self.records:self.records[tid]['state']=state

    def _progress(self,context,done,total):
        if context.task_id in self.records:self.records[context.task_id]['progress']=[done,total]

    def _refresh(self):
        row=self.queue_table.currentRow();self.queue_table.setRowCount(len(self.records))
        labels={'queued':'排队','running':'运行','succeeded':'成功','failed':'失败','cancelled':'已取消','cancelling':'取消中','timed_out':'超时','stale':'已过期'}
        for i,(tid,r) in enumerate(self.records.items()):
            r['state']=self.manager.states[tid]
            values=[tid[:10],labels.get(r['state'],r['state'])+(' · 已采用' if r['applied'] else ''),('完成' if r['state']=='succeeded' else '/'.join(map(str,r['progress']))),(self.fields.get(r['options'].get('field'),'当前结构')+(' = '+str(r['options']['value']) if 'value' in r['options'] else '')),r['error']]
            for j,value in enumerate(values):
                item=W.QTableWidgetItem(value);item.setToolTip(value);item.setData(QtCore.Qt.ItemDataRole.UserRole,tid);self.queue_table.setItem(i,j,item)
        if row>=0 and row<len(self.records):self.queue_table.selectRow(row)
        if self._closing and self.manager.pool.activeThreadCount()==0 and self.manager.pending_count==0:
            self._drained=True;self.close()

    def export_history(self,path):
        Path(path).write_text(json.dumps({'schema_version':1,'tasks':self.window.ai_batch_results},ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')

    def _export_dialog(self):
        path,_=W.QFileDialog.getSaveFileName(self,'导出完整任务历史','计算队列.json','JSON（*.json）')
        if path:self.export_history(path)

    def closeEvent(self,event):
        if not self._drained and self.manager.pending_count:
            self._closing=True;self.manager.pause()
            for tid in list(self.manager.jobs):self.manager.cancel(tid)
            self.hide();event.ignore();return
        self.timer.stop();super().closeEvent(event)
