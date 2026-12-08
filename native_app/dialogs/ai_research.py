"""Native, bounded scientific research on immutable project snapshots."""
import csv
import json
from copy import deepcopy
from pathlib import Path
from PySide6 import QtCore, QtWidgets as W
import pyqtgraph as pg
from backend.app.ai.research import evaluate_plan, _location
from backend.app.ai.research_types import ResearchPlan, METRIC_UNITS
from backend.app.ai.proposals import compile_proposal, apply_proposal
from backend.app.fingerprints import TaskContext, digest
from native_app.task_manager import TaskManager


FIELDS = {'layer': ['thickness_nm','al_fraction','donors_cm3','acceptors_cm3'],
          'interface': ['grading_width_nm','sheet_density_cm2'],
          'electrostatics': ['sheet_density_cm2','fermi_level_ev']}
UNITS = {'thickness_nm':'nm','al_fraction':'1','donors_cm3':'cm^-3',
         'acceptors_cm3':'cm^-3','grading_width_nm':'nm',
         'sheet_density_cm2':'cm^-2','fermi_level_ev':'eV'}


class AIResearchDialog(W.QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.result = None
        self.context = None
        self._task_id = None
        self._snapshot = None
        self._plan = None
        self._applied = False
        self._final_digest = None
        self.manager = TaskManager(self, current_context=lambda: (window.doc.project, window.doc.session_id))
        if hasattr(window,'task_center'):window.task_center.observe_manager(self.manager,'科研计划')
        self.manager.completed.connect(self._completed)
        self.manager.failed.connect(self._failed)
        self.manager.progressed.connect(self._progress)
        self.setWindowTitle('AI科研 · 有限预算结构与仿真研究')
        self.resize(1100, 760)
        layout = W.QVBoxLayout(self)
        note = W.QLabel('本地真实求解 · 不推断生长工艺。筛选点不等于验证结果；只有独立复算通过的最终候选可以采用。')
        note.setWordWrap(True); layout.addWidget(note)
        self.tabs = W.QTabWidget(); layout.addWidget(self.tabs)
        setup = W.QWidget(); form = W.QVBoxLayout(setup)
        settings = W.QHBoxLayout()
        self.mode = W.QComboBox()
        for text, key in [('目标搜索','search'),('灵敏度','sensitivity'),('不确定度','uncertainty'),('实测拟合','fit'),('下一采样点','next_point')]: self.mode.addItem(text,key)
        self.budget = W.QSpinBox(); self.budget.setRange(1,128); self.budget.setValue(12)
        self.seed = W.QLineEdit('0'); self.seed.setMaximumWidth(110)
        self.sampling = W.QComboBox(); self.sampling.addItems(['lhs','grid','random'])
        self.timeout = W.QLineEdit('120'); self.timeout.setMaximumWidth(80)
        for label, widget in [('模式',self.mode),('求解预算',self.budget),('随机种子',self.seed),('采样',self.sampling),('超时（s）',self.timeout)]:
            settings.addWidget(W.QLabel(label)); settings.addWidget(widget)
        form.addLayout(settings)
        self.variables = self._table(['对象（稳定ID绑定）','参数','下限','上限','单位','分布','分布来源','均值','标准差'])
        form.addWidget(self.variables)
        self._buttons(form, [('添加当前层',self.add_current_layer),('添加变量',self.add_variable),('删除变量',lambda:self._remove(self.variables))])
        self.objectives = self._table(['指标','目标','尺度','权重'])
        self.objectives.setMaximumHeight(145); form.addWidget(self.objectives)
        self._buttons(form,[('添加目标',self.add_objective),('删除目标',lambda:self._remove(self.objectives))])
        warning = W.QLabel('不确定度只按独立输入采样；相关性未知。未填写分布及其来源时仅为情景分析。正态分布须填写均值和标准差。预算包含最终复算及网格/区域检查。单任务运行中可取消，不提供虚假暂停。')
        warning.setWordWrap(True); form.addWidget(warning)
        self.correlation_source = W.QLineEdit(); self.correlation_source.setPlaceholderText('相关性依据/说明（采样仍采用独立输入假设）'); form.addWidget(self.correlation_source)
        self.tabs.addTab(setup,'研究计划')
        measurement_page = W.QWidget(); ml = W.QVBoxLayout(measurement_page)
        ml.addWidget(W.QLabel('实测数据必须注明单位、标准差和条件。单一快照仅接受当前温度；其他条件变化需独立计划。'))
        self.measurements = self._table(['metric','value','sigma','unit','conditions']); ml.addWidget(self.measurements)
        self._buttons(ml,[('导入实测CSV',self._import_csv),('导出CSV模板',self._template_csv),('添加实测行',self.add_measurement),('删除实测行',lambda:self._remove(self.measurements))])
        self.tabs.addTab(measurement_page,'实测数据')
        output = W.QWidget(); ol = W.QVBoxLayout(output)
        self.results = self._table(['计算','阶段','状态','得分','实际指标','Pareto','诊断'])
        self.results.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results.setMinimumHeight(200)
        self.results.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Interactive)
        for col,width in enumerate([70,90,80,130,310,65,180]):self.results.setColumnWidth(col,width)
        ol.addWidget(self.results)
        self.plot = pg.PlotWidget(background='w'); self.plot.setMinimumHeight(150)
        self.plot.setLabel('bottom','实际计算序号'); self.plot.setLabel('left','目标误差得分'); ol.addWidget(self.plot)
        from native_app.plots import compact_plot
        compact_plot(self.plot)
        self.details = W.QPlainTextEdit(); self.details.setReadOnly(True); self.details.setMaximumHeight(130); ol.addWidget(self.details)
        self.results.itemSelectionChanged.connect(self._show_diagnostics)
        self._buttons(ol,[('导出完整研究历史',self._export_json)])
        self.tabs.addTab(output,'结果与诊断')
        self.status = W.QLabel('尚未运行；请检查变量范围、目标与预算。'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.progress = W.QProgressBar(); self.progress.setRange(0,12); layout.addWidget(self.progress)
        controls = W.QHBoxLayout(); layout.addLayout(controls)
        self.run_button = W.QPushButton('运行有限预算研究'); self.run_button.clicked.connect(self._run_clicked)
        self.cancel_button = W.QPushButton('取消计算'); self.cancel_button.clicked.connect(self.cancel_run); self.cancel_button.setEnabled(False)
        self.apply_button = W.QPushButton('采用独立验证候选'); self.apply_button.clicked.connect(self._apply_clicked); self.apply_button.setEnabled(False)
        close = W.QPushButton('关闭'); close.clicked.connect(self.reject)
        for button in [self.run_button,self.cancel_button,self.apply_button,close]: controls.addWidget(button)
        self.add_current_layer(); self.add_objective()

    @staticmethod
    def _table(headers):
        table = W.QTableWidget(0,len(headers)); table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        return table

    @staticmethod
    def _buttons(layout, actions):
        row = W.QHBoxLayout()
        for label, callback in actions:
            button = W.QPushButton(label); button.clicked.connect(callback); row.addWidget(button)
        row.addStretch(); layout.addLayout(row)

    @staticmethod
    def _remove(table):
        for row in sorted({i.row() for i in table.selectedIndexes()},reverse=True): table.removeRow(row)

    def _objects(self):
        p = self.window.doc.project
        entries = [(f'层{i+1} · {l.material} · {l.id[:8]}' + ('（锁定）' if l.locked else ''),dict(scope='layer',layer_id=l.id)) for i,l in enumerate(p.structure.layers)]
        entries += [(f'界面 · {i.left_layer_id[:8]} → {i.right_layer_id[:8]}',dict(scope='interface',left_layer_id=i.left_layer_id,right_layer_id=i.right_layer_id)) for i in p.interfaces]
        return entries + [('静电约束 · Ns/EF',dict(scope='electrostatics'))]

    def add_current_layer(self):
        index = getattr(self.window,'layers',None)
        index = index.currentRow() if index is not None else 1
        index = max(0,min(index,len(self.window.doc.project.structure.layers)-1))
        self.add_variable(index)

    def add_variable(self, object_index=0):
        if self.variables.rowCount()>=12: raise ValueError('最多12个变量')
        row = self.variables.rowCount(); self.variables.insertRow(row)
        objects = W.QComboBox()
        for text,data in self._objects(): objects.addItem(text,data)
        objects.setCurrentIndex(int(object_index)); self.variables.setCellWidget(row,0,objects)
        fields = W.QComboBox(); self.variables.setCellWidget(row,1,fields)
        for col,value in [(2,'7'),(3,'9'),(4,'nm'),(6,''),(7,''),(8,'')]: self.variables.setItem(row,col,W.QTableWidgetItem(value))
        distribution = W.QComboBox(); distribution.addItems(['','uniform','normal']); self.variables.setCellWidget(row,5,distribution)
        def update_fields():
            fields.clear(); fields.addItems(FIELDS[objects.currentData()['scope']])
        def update_bounds():
            field = fields.currentText()
            if not field:return
            data = objects.currentData()
            # Use the immutable model property directly, retaining its full precision.
            if data['scope']=='layer': obj = next(l for l in self.window.doc.project.structure.layers if l.id==data['layer_id'])
            elif data['scope']=='interface': obj = next(i for i in self.window.doc.project.interfaces if i.left_layer_id==data['left_layer_id'] and i.right_layer_id==data['right_layer_id'])
            else: obj = self.window.doc.project.electrostatics
            value = getattr(obj,field) or 0
            if field=='thickness_nm': lo,hi=max(.2,value*.9),min(200,value*1.1)
            elif field=='al_fraction': lo,hi=max(0,value-.02),min(.35,value+.02)
            elif field=='grading_width_nm': lo,hi=0,max(.1,value*1.1)
            elif field=='fermi_level_ev': lo,hi=max(-10,value-.01),min(10,value+.01)
            else: lo,hi=0,max(1,value*1.1)
            for col,text in [(2,str(lo)),(3,str(hi)),(4,UNITS[field])]: self.variables.item(self._row_for(objects),col).setText(text)
        objects.currentIndexChanged.connect(update_fields); fields.currentIndexChanged.connect(update_bounds); update_fields()

    def _row_for(self, widget):
        return next(row for row in range(self.variables.rowCount()) if self.variables.cellWidget(row,0) is widget)

    def add_objective(self):
        if self.objectives.rowCount()>=12: raise ValueError('最多12个目标')
        row=self.objectives.rowCount(); self.objectives.insertRow(row)
        metric=W.QComboBox(); metric.addItems(list(METRIC_UNITS)); metric.setCurrentText('total_thickness_nm'); self.objectives.setCellWidget(row,0,metric)
        for col,value in [(1,str(sum(l.thickness_nm for l in self.window.doc.project.structure.layers))),(2,'1'),(3,'1')]: self.objectives.setItem(row,col,W.QTableWidgetItem(value))

    def add_measurement(self):
        row=self.measurements.rowCount(); self.measurements.insertRow(row)
        for col,value in enumerate(['total_thickness_nm','','','nm','300K']): self.measurements.setItem(row,col,W.QTableWidgetItem(value))

    @staticmethod
    def _text(table,row,col):
        item=table.item(row,col)
        return item.text().strip() if item else ''

    def load_plan(self, plan):
        """Preview a validated plan in editable controls without starting a solve."""
        if self.manager.pending_count:raise ValueError('研究任务运行中，不能加载新计划')
        plan=ResearchPlan.model_validate(plan.model_dump() if isinstance(plan,ResearchPlan) else plan)
        entries=self._objects()
        indices=[]
        # Validate every binding before changing any widget, including missing IDs/locks.
        for variable in plan.variables:
            _location(self.window.doc.project,variable)
            binding={'scope':variable.scope}
            if variable.scope=='layer':binding['layer_id']=variable.layer_id
            elif variable.scope=='interface':binding.update(left_layer_id=variable.left_layer_id,right_layer_id=variable.right_layer_id)
            try:indices.append(next(i for i,(_,data) in enumerate(entries) if data==binding))
            except StopIteration:raise ValueError('研究变量没有匹配的稳定对象') from None
        self.variables.setRowCount(0)
        for row,(variable,index) in enumerate(zip(plan.variables,indices)):
            self.add_variable(index)
            objects=self.variables.cellWidget(row,0)
            objects.setProperty('research_metadata',variable.model_dump())
            self.variables.cellWidget(row,1).setCurrentText(variable.field)
            self.variables.cellWidget(row,5).setCurrentText(variable.distribution or '')
            values={2:variable.lower,3:variable.upper,4:variable.unit,6:variable.distribution_source,7:variable.mean,8:variable.sigma}
            for col,value in values.items():self.variables.item(row,col).setText('' if value is None else str(value))
        self.objectives.setRowCount(0)
        for row,objective in enumerate(plan.objectives):
            self.add_objective()
            self.objectives.cellWidget(row,0).setCurrentText(objective.metric)
            for col,key in [(1,'target'),(2,'scale'),(3,'weight')]:self.objectives.item(row,col).setText(str(getattr(objective,key)))
        self.measurements.setRowCount(0)
        for row,observation in enumerate(plan.observations):
            self.add_measurement()
            for col,key in enumerate(['metric','value','sigma','unit','conditions']):self.measurements.item(row,col).setText(str(getattr(observation,key)))
        self.mode.setCurrentIndex(self.mode.findData(plan.mode))
        self.budget.setValue(plan.max_evaluations)
        self.seed.setText(str(plan.seed))
        self.sampling.setCurrentText(plan.sampling)
        self.timeout.setText(str(plan.timeout_seconds))
        self.correlation_source.setText(plan.correlation_source)
        self.result=None; self.context=None; self._final_digest=None
        self.apply_button.setEnabled(False)
        self.results.setRowCount(0); self.plot.clear(); self.details.clear()
        self.progress.setRange(0,plan.max_evaluations); self.progress.setValue(0)
        self.status.setText(f'计划已加载，请检查变量、目标及{plan.max_evaluations}次求解预算，然后运行。')
        self.tabs.setCurrentIndex(0)

    def build_plan(self):
        variables=[]
        for row in range(self.variables.rowCount()):
            objects=self.variables.cellWidget(row,0)
            data=dict(objects.property('research_metadata') or {})
            data.update(objects.currentData())
            data.update(key=data.get('key',f'v{row+1}'),field=self.variables.cellWidget(row,1).currentText(),lower=float(self._text(self.variables,row,2)),upper=float(self._text(self.variables,row,3)),unit=self._text(self.variables,row,4),distribution=self.variables.cellWidget(row,5).currentText() or None,distribution_source=self.variables.item(row,6).text(),mean=None,sigma=None)
            for col,key in [(7,'mean'),(8,'sigma')]:
                if self._text(self.variables,row,col):data[key]=float(self._text(self.variables,row,col))
            variables.append(data)
        objectives=[dict(metric=self.objectives.cellWidget(r,0).currentText(),**{key:float(self._text(self.objectives,r,c)) for c,key in [(1,'target'),(2,'scale'),(3,'weight')]}) for r in range(self.objectives.rowCount())]
        observations=[dict(zip(['metric','value','sigma','unit','conditions'],[self.measurements.item(r,c).text() if c==4 and self.measurements.item(r,c) else self._text(self.measurements,r,c) for c in range(5)])) for r in range(self.measurements.rowCount())]
        plan=ResearchPlan(mode=self.mode.currentData(),variables=variables,objectives=objectives,observations=observations,max_evaluations=self.budget.value(),seed=int(self.seed.text()),sampling=self.sampling.currentText(),timeout_seconds=float(self.timeout.text()),correlation_source=self.correlation_source.text())
        for v in plan.variables: _location(self.window.doc.project,v)
        return plan

    def run_plan(self, plan=None):
        if self.manager.pending_count: raise ValueError('已有研究任务运行中，请等待或取消')
        plan=self.build_plan() if plan is None else ResearchPlan.model_validate(plan)
        self._snapshot=self.window.doc.project.model_copy(deep=True)
        self._snapshot_digest=digest(self._snapshot.model_dump())
        self._plan=plan; self.result=None; self._applied=False
        self._final_digest=None
        self.context=TaskContext.create(self._snapshot,self.window.doc.session_id)
        self.run_button.setEnabled(False); self.apply_button.setEnabled(False); self.cancel_button.setEnabled(True)
        self.tabs.widget(0).setEnabled(False); self.tabs.widget(1).setEnabled(False)
        self.progress.setRange(0,plan.max_evaluations); self.progress.setValue(0)
        self.status.setText(f'本地求解运行中；最多{plan.max_evaluations}次，超时{plan.timeout_seconds}s。')
        snapshot=self._snapshot; frozen_plan=plan.model_copy(deep=True)
        self._task_id=self.manager.submit('AI科研',snapshot,fn=lambda progress,cancel:evaluate_plan(snapshot,frozen_plan,progress,cancel),document_session_id=self.window.doc.session_id,timeout=plan.timeout_seconds)
        return self._task_id

    def _run_clicked(self):
        try:self.run_plan()
        except (ValueError,TypeError) as e:self.status.setText('计划未通过：'+str(e))

    def _progress(self,context,done,total):
        self.progress.setRange(0,total); self.progress.setValue(done)

    def _completed(self, context, kind, value):
        self.context=context; self.result=value
        self._final_digest=digest(value.get('final_candidate'))
        self.window.ai_research_result=deepcopy(value)
        self._finished_controls()
        self.results.setRowCount(0); self.plot.clear()
        points=[]
        for e in value['evaluations']:
            row=self.results.rowCount(); self.results.insertRow(row)
            cells=[e['id'],e['phase'],e['status'],str(e.get('score','')),json.dumps(e.get('metrics',{}),ensure_ascii=False),'是' if e['id'] in value['pareto_ids'] else '否',e.get('error','独立验证通过' if e.get('verified') else '仅筛选')]
            for c,text in enumerate(cells):
                item=W.QTableWidgetItem(text); item.setToolTip(text); self.results.setItem(row,c,item)
            if 'score' in e:points.append((row+1,e['score']))
        if points:self.plot.plot([p[0] for p in points],[p[1] for p in points],pen=None,symbol='o',symbolBrush='#555550',symbolPen='#303030',symbolSize=5)
        self.details.setPlainText(json.dumps(dict(summary=value['summary'],warnings=value['warnings']),ensure_ascii=False,indent=2))
        verified=bool(value.get('final_candidate') and value['final_candidate'].get('verified'))
        self.apply_button.setEnabled(verified)
        self.status.setText(f"{value['status']} · 实际求解{value['solver_calls']}次 · "+('最终候选独立验证通过，可采用。' if verified else '没有可采用的独立验证候选。'))
        self.tabs.setCurrentIndex(2)

    def _finished_controls(self):
        self.run_button.setEnabled(True); self.cancel_button.setEnabled(False)
        self.tabs.widget(0).setEnabled(True); self.tabs.widget(1).setEnabled(True)

    def _failed(self,context,state,error):
        self._finished_controls(); self.apply_button.setEnabled(False); self.status.setText(state+'：'+error)

    def _show_diagnostics(self):
        row=self.results.currentRow()
        if self.result and 0<=row<len(self.result['evaluations']):
            entry=self.result['evaluations'][row]
            self.details.setPlainText(json.dumps(dict(values=entry['values'],error=entry.get('error'),diagnostics=entry.get('result',{}).get('diagnostics',{})),ensure_ascii=False,indent=2))

    def cancel_run(self):
        if self._task_id:self.manager.cancel(self._task_id)

    def apply_candidate(self):
        if self._applied:raise ValueError('该候选已采用')
        final=(self.result or {}).get('final_candidate')
        if not final or not final.get('verified') or final.get('phase')!='final' or final.get('status')!='success': raise ValueError('只有独立验证的最终候选可以采用')
        if digest(final)!=self._final_digest:raise ValueError('研究候选已被修改，请重新运行独立验证')
        doc=self.window.doc
        if not self.context or not self.context.matches(doc.project,doc.session_id) or digest(doc.project.model_dump())!=self._snapshot_digest: raise ValueError('输入或文档会话已改变，研究结果已过期')
        operations=[]
        for v in self._plan.variables:
            old=_location(doc.project,v); value=final['values'][v.key]
            if value==getattr(old,v.field):continue
            op=dict(op={'layer':'set_layer','interface':'set_interface','electrostatics':'set_electrostatics'}[v.scope],changes={v.field:value})
            if v.scope=='layer':op['layer_id']=v.layer_id
            if v.scope=='interface':op.update(left_layer_id=v.left_layer_id,right_layer_id=v.right_layer_id)
            operations.append(op)
        if not operations:raise ValueError('最终候选与当前结构一致，无需采用')
        proposal=compile_proposal(doc.project,dict(title='采用独立验证科研候选',summary='仅修改研究计划明确声明的变量',operations=operations,questions=[],assumptions=[],sources=[]),doc.session_id)
        apply_proposal(doc,proposal); self._applied=True
        self.apply_button.setEnabled(False); self.window.refresh(); self.status.setText('已采用最终候选，可通过一次撤销恢复原结构。')

    def _apply_clicked(self):
        try:self.apply_candidate()
        except ValueError as e:self.status.setText(str(e))

    def import_measurements(self,path):
        with open(path,encoding='utf-8-sig',newline='') as f:
            reader=csv.DictReader(f)
            if reader.fieldnames!=['metric','value','sigma','unit','conditions']:raise ValueError('CSV列应为metric,value,sigma,unit,conditions')
            rows=list(reader)
        from backend.app.ai.research_types import ResearchObservation
        if len(rows)>100:raise ValueError('最多100条实测数据')
        for row in rows:ResearchObservation.model_validate(row)
        self.measurements.setRowCount(0)
        for record in rows:
            row=self.measurements.rowCount(); self.measurements.insertRow(row)
            for col,key in enumerate(['metric','value','sigma','unit','conditions']):self.measurements.setItem(row,col,W.QTableWidgetItem(record[key]))

    def export_measurement_template(self,path):
        with open(path,'w',encoding='utf-8-sig',newline='') as f:csv.writer(f).writerow(['metric','value','sigma','unit','conditions'])

    def export_history(self,path):
        if self.result is None:raise ValueError('尚无研究历史')
        Path(path).write_text(json.dumps(self.result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')

    def _import_csv(self):
        path,_=W.QFileDialog.getOpenFileName(self,'导入实测数据','','CSV (*.csv)')
        if path:
            try:self.import_measurements(path)
            except (ValueError,OSError) as e:self.status.setText('导入失败：'+str(e))

    def _template_csv(self):
        path,_=W.QFileDialog.getSaveFileName(self,'导出实测CSV模板','measurements.csv','CSV (*.csv)')
        if path:self.export_measurement_template(path)

    def _export_json(self):
        path,_=W.QFileDialog.getSaveFileName(self,'导出研究历史','research-history.json','JSON (*.json)')
        if path:
            try:self.export_history(path)
            except (ValueError,OSError) as e:self.status.setText(str(e))

    def done(self, code):
        self.cancel_run()
        # Own workers only; cancellation is cooperative inside the numerical solver.
        loop=QtCore.QEventLoop(); timer=QtCore.QTimer()
        timer.setInterval(20)
        timer.timeout.connect(lambda:loop.quit() if not self.manager.pending_count else None)
        if self.manager.pending_count:timer.start(); loop.exec(); timer.stop()
        self.manager.pool.waitForDone()
        from native_app.plot_cleanup import close_plot_widgets
        close_plot_widgets(self.plot)
        super().done(code)

