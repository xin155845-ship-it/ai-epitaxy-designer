"""Device estimates with visible inputs, missing-physics gates and real sensitivity plots."""
import json
from pathlib import Path
import numpy as np
from PySide6 import QtCore as C,QtWidgets as W
from backend.app.performance.registry import FORMULAS
from backend.app.performance.analytic import evaluate_formula,evaluate_metric
from backend.app.performance.contracts import PredictionRequest
from backend.app.performance.planning import FormulaPlan,formula_plan_schema,parse_formula_plan
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column
from backend.app.ai.providers import AIClient
from backend.app.ai.assistant import model_schema
from backend.app.fingerprints import physics_key
from native_app.workers import Work

LABELS={'energy_ev':'光子能量','sheet_density_m2':'载流子面密度','mobility_m2_vs':'迁移率','wavelength_nm':'入射波长','quantum_efficiency':'量子效率η',
        'thermal_resistance_k_w':'热阻','power_w':'耗散功率','cavity_length_m':'腔长','reflectivity_1':'端面1功率反射率','reflectivity_2':'端面2功率反射率',
        'internal_loss_m1':'内损耗','mirror_loss_m1':'镜损耗','confinement_factor':'光学限制因子Γ'}


class PerformanceDialog(W.QDialog):
    def __init__(self,window=None):
        super().__init__(window);self.owner=window;self.result=None;self._pending=None;self._work=None;self._retired=[];self._closing=False
        self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1);self._drain=C.QTimer(self);self._drain.setInterval(30);self._drain.timeout.connect(self._finish_close)
        self.setWindowTitle('器件性能分析与AI辅助估算');self.resize(940,780)
        layout=W.QVBoxLayout(self)
        note=W.QLabel('本机公式和已验证求解器执行计算。AI可整理输入、选择公式；数值采用前须核对。跃迁波长、腔共振和实际激射波长分别处理。');note.setWordWrap(True);layout.addWidget(note)
        self.formula=W.QComboBox()
        for key,row in FORMULAS.items():self.formula.addItem(row['name'],key)
        layout.addWidget(self.formula);self.form=W.QFormLayout();layout.addLayout(self.form);self.fields={}
        self.assumptions=W.QLabel();self.assumptions.setWordWrap(True);layout.addWidget(self.assumptions)
        row=W.QHBoxLayout()
        for text,fn in [('本机计算',self.calculate),('检查当前结构的跃迁波长',lambda:self.current_metric('transition_wavelength')),('检查实际激射波长能力',lambda:self.current_metric('lasing_wavelength'))]:
            b=W.QPushButton(text);b.clicked.connect(lambda checked=False,f=fn:f());row.addWidget(b)
        layout.addLayout(row)
        self.output=W.QPlainTextEdit();self.output.setReadOnly(True);layout.addWidget(self.output,1)
        group=W.QGroupBox('参数敏感性：实际重复计算，不是统计置信区间');sf=W.QHBoxLayout(group)
        self.variable=W.QComboBox();self.start=W.QLineEdit();self.start.setPlaceholderText('起点');self.end=W.QLineEdit();self.end.setPlaceholderText('终点')
        self.count=W.QSpinBox();self.count.setRange(3,128);self.count.setValue(11)
        for widget in (self.variable,self.start,self.end,self.count):sf.addWidget(widget)
        b=W.QPushButton('计算并绘图');b.clicked.connect(self.plot_sensitivity);sf.addWidget(b);layout.addWidget(group)
        self.prompt=W.QPlainTextEdit();self.prompt.setMaximumHeight(80);self.prompt.setPlaceholderText('例如：计算980nm、量子效率0.8时的响应度；未提供的参数保持空白。');layout.addWidget(self.prompt)
        row=W.QHBoxLayout();self.ai=W.QPushButton('AI整理性能计算参数');self.ai.clicked.connect(self.ai_plan);row.addWidget(self.ai)
        self.adopt=W.QPushButton('核对后填写到公式');self.adopt.setEnabled(False);self.adopt.clicked.connect(self.adopt_plan);row.addWidget(self.adopt)
        b=W.QPushButton('导出数值与依据JSON…');b.clicked.connect(self.export);row.addWidget(b);layout.addLayout(row)
        self.formula.currentIndexChanged.connect(self.update_fields);self.update_fields()

    def update_fields(self):
        while self.form.rowCount():self.form.removeRow(0)
        self.fields={};self.variable.clear();row=FORMULAS[self.formula.currentData()]
        for key,unit in row['inputs'].items():
            edit=W.QLineEdit();edit.setPlaceholderText('待填写；未知值留空');self.fields[key]=edit
            self.form.addRow(LABELS.get(key,key)+'（'+unit+'）',edit);self.variable.addItem(LABELS.get(key,key),key)
        self.assumptions.setText('近似条件：'+row['assumption']+'\n依据：'+row['source'])

    def inputs(self):return {k:float(v.text()) if v.text().strip() else None for k,v in self.fields.items()}
    def calculate(self):
        try:self.result=evaluate_formula(self.formula.currentData(),self.inputs());self.show_result()
        except Exception as error:self.output.setPlainText('未计算：'+str(error))
    def show_result(self):
        r=self.result
        headline=f'{r.value:.9g} {r.unit}' if r.value is not None else '暂不可计算'
        self.output.setPlainText(headline+'\n类型：'+r.kind+'；状态：'+r.status+'\n'+('\n缺少：'+', '.join(r.missing_inputs) if r.missing_inputs else '')+'\n近似与限制：\n'+'\n'.join(r.assumptions)+'\n模型：'+r.model_id+' / '+r.model_version+'\n来源：\n'+'\n'.join(r.source_ids)+'\n输入哈希：'+r.input_hash)

    def current_metric(self,metric):
        if not self.owner:self.output.setPlainText('请从主窗口打开后检查当前结构');return
        try:
            from native_app.workspace_context import project_result_context
            context=project_result_context(self.owner)
            p=context.value;r=context.result or {}
            request=PredictionRequest(metric_id=metric,input_snapshot_id=p.id,input_hash=physics_key(p),conditions={'temperature_k':300,'pump_kind':'equilibrium'})
            self.result=evaluate_metric(request,r);self.show_result()
        except Exception as error:self.output.setPlainText(str(error))

    def sensitivity_asset(self,variable,start,end,count):
        if variable not in self.fields or not np.isfinite([start,end]).all() or start>=end or not 3<=count<=128:raise ValueError('请提供有效的变量、起止值及3～128个点')
        inputs=self.inputs();xs=np.linspace(start,end,count);ys=[]
        for value in xs:
            r=evaluate_formula(self.formula.currentData(),inputs|{variable:float(value)})
            if r.value is None:raise ValueError('请先填写其他必需参数：'+', '.join(r.missing_inputs))
            ys.append(r.value)
        # Display units need to fit the explicit scientific data contract.
        key=self.formula.currentData();unit=FORMULAS[key]['inputs'][variable]
        unit={'m⁻²':'m^-2','m²/（V·s）':'m^2/V/s','K/W':'K/W','m⁻¹':'m^-1'}.get(unit,unit)
        return make_asset(name=FORMULAS[key]['name']+' · 参数敏感性',source_kind='analytic',columns=[Column(key=variable,unit=unit),Column(key=key,unit=FORMULAS[key]['unit'])],
                          values={variable:xs.tolist(),key:ys},conditions={},provenance=['Formula '+key+' v1',json.dumps(inputs,ensure_ascii=False),'参数扫描；不代表置信区间'])

    def plot_sensitivity(self):
        try:
            a=self.sensitivity_asset(self.variable.currentData(),float(self.start.text()),float(self.end.text()),self.count.value())
            from native_app.figure_window import FigureWindow
            win=FigureWindow(self.owner,[a])
            if self.owner:self.owner.figure_windows.append(win)
            else:self._figure=win
            win.show()
        except Exception as error:self.output.setPlainText(str(error))

    def ai_plan(self):
        if self._work:return
        try:
            if not self.owner:raise ValueError('请从主程序打开以使用API配置')
            panel=self.owner.ai_panel;profile=panel.profile_for('performance')
            if not profile:raise ValueError('请先配置API')
            prompt=self.prompt.toPlainText().strip()
            if not prompt:raise ValueError('请描述计算目标和已知参数')
            client=AIClient(panel.settings)
            def call(progress,cancel):
                response=client.generate(profile,'选择白名单公式，只提取用户明确提供的数值并转换为指定SI单位。不得猜测材料常数、效率、迁移率或损耗。缺失值null，input_evidence必须逐字引用用户原文。仅返回FormulaPlan JSON；这不是执行授权，用户须审阅。',
                    {'user_request':prompt,'formulas':FORMULAS},schema=formula_plan_schema(),cancel=cancel)
                return parse_formula_plan(response.data,prompt)
            self._work=Work('performance plan',call,profile.timeout_seconds+1);self._run=panel.run_controller.begin('AI性能参数整理',cancel=self._work.cancelled.set,model=profile.model,provider_id=profile.id)
            from backend.app.ai.relay import PublicEventRelay
            run=self._run;self._work.signals.event.connect(lambda e:panel.run_controller.receive(run,e));client.event_callback=PublicEventRelay(self._work.signals.event.emit)
            self._work.signals.finished.connect(self._ai_done);self._work.signals.failed.connect(self._ai_failed);self.ai.setEnabled(False);self.adopt.setEnabled(False)
            self._pool.start(self._work);panel.observe_run()
        except Exception as error:self.output.setPlainText(str(error))

    def _ai_done(self,kind,plan):
        work=self._work;self._retired.append(work);self._work=None;self.ai.setEnabled(True)
        if work.cancelled.is_set() or self._closing:self.owner.ai_panel.run_controller.finish(self._run,'cancelled');return
        self._pending=plan;self.adopt.setEnabled(True);self.output.setPlainText('待人工核对的参数草案（未计算）\n'+json.dumps(plan.model_dump(mode='json'),ensure_ascii=False,indent=2))
        self.owner.ai_panel.run_controller.finish(self._run,'completed')
    def _ai_failed(self,state,error):
        work=self._work;self._retired.append(work);self._work=None;self.ai.setEnabled(True)
        controller=self.owner.ai_panel.run_controller;wire=controller.runs[self._run].get('wire_status')
        status='cancelled' if work and work.cancelled.is_set() else wire if wire in {'cancelled','timed_out'} else state
        controller.finish(self._run,status)
        self.output.setPlainText('AI参数整理未完成，当前公式不变。')
    def adopt_plan(self):
        if not self._pending:return
        self.formula.setCurrentIndex(self.formula.findData(self._pending.formula_id))
        for k,edit in self.fields.items():
            value=self._pending.inputs.get(k);edit.setText(str(value) if value is not None else '')
        self.adopt.setEnabled(False);self.output.setPlainText('参数已填写，请核对单位与来源后点击“本机计算”。')
    def export(self):
        if not self.result:return
        path,_=W.QFileDialog.getSaveFileName(self,'导出性能结果','','JSON (*.json)')
        if path:Path(path).write_text(self.result.model_dump_json(indent=2),encoding='utf-8')
    def done(self,result):
        if self._pool.activeThreadCount():
            self._closing=True
            if self._work:self._work.cancelled.set()
            self._drain.start();return
        super().done(result)
    def _finish_close(self):
        if not self._pool.activeThreadCount():self._drain.stop();self.reject()
