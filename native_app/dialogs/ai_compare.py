"""Explicit saved-version comparison; AI runs only after a user request."""
import copy,io,json,zipfile
from pathlib import Path
from PySide6 import QtCore,QtWidgets as W
from backend.app.ai.compare_assistant import comparison_context,explain_comparison
from backend.app.comparison import ComparisonEntry,export_comparison
from backend.app.fingerprints import digest,result_matches
from backend.app.storage import store
from backend.app.results import require_predictive_result
from native_app.task_manager import TaskManager


class AICompareDialog(W.QDialog):
    def __init__(self,window,client,profile):
        super().__init__(window)
        self.window=window;self.client=client;self.profile=profile
        self.entries=[];self.explanation='';self.context=None;self.report=None
        self._task_id=None;self._selection_generation=0;self._request_generation=None
        self._request_fingerprint=None;self._closed=False
        self.setWindowTitle('AI解释所选保存版本差异');self.resize(1100,820)
        layout=W.QVBoxLayout(self)
        note=W.QLabel('选择2—6个有有效结果的保存版本；首个版本为基准。仅点击解释按钮后发送所选版本的输入差异和计算摘要。');note.setWordWrap(True);layout.addWidget(note)
        split=W.QSplitter();layout.addWidget(split,1)
        left=W.QWidget();left_layout=W.QVBoxLayout(left);split.addWidget(left)
        self.items=W.QListWidget();self.items.setAccessibleName('保存版本多选');self.items.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection);left_layout.addWidget(self.items)
        self.records=[]
        for record in store.comparison_records():
            if not record['result_key']:continue
            result=store.load_result(record['result_key'])
            entry=ComparisonEntry(record['project_id'],record['version'],record['result_key'],record['name']+' · v'+str(record['version']),result)
            try:
                require_predictive_result(result)
                saved_project=store.load(entry.project_id,entry.version)
                if not result_matches(saved_project,result):continue
            except (ValueError,KeyError):continue
            self.records.append(record);self.items.addItem(f"{record['name']} · v{record['version']}\n{record['created_at'][:19]}")
        self.items.itemSelectionChanged.connect(self._selection_changed)
        self.load_button=W.QPushButton('比较所选保存版本');self.load_button.clicked.connect(self.load_selected);left_layout.addWidget(self.load_button)
        right=W.QWidget();right_layout=W.QVBoxLayout(right);split.addWidget(right);split.setSizes([280,820])
        self.reference=W.QComboBox();self.reference.addItem('材料参考（移除各自全局平移）','material');self.reference.addItem('原始能量（保留各自全局平移）','absolute');self.reference.currentIndexChanged.connect(self._reference_changed);right_layout.addWidget(self.reference)
        self.table=W.QTableWidget(0,7);self.table.setHorizontalHeaderLabels(['保存版本','电子E1（eV）','跃迁（eV）','ΔE1（eV）','Δ跃迁（eV）','片密度（cm⁻²）','max|Δφ|（V）']);self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);right_layout.addWidget(self.table,1)
        self.details=W.QPlainTextEdit();self.details.setReadOnly(True);self.details.setAccessibleName('实际输入差异与来源');right_layout.addWidget(self.details,2)
        self.answer=W.QPlainTextEdit();self.answer.setReadOnly(True);self.answer.setPlaceholderText('AI说明将在这里显示；不会修改结构。');right_layout.addWidget(self.answer,2)
        self.prompt=W.QLineEdit();self.prompt.setPlaceholderText('可选：希望重点解释的问题');self.prompt.setAccessibleName('比较解释问题');layout.addWidget(self.prompt)
        row=W.QHBoxLayout();layout.addLayout(row)
        self.run_button=W.QPushButton('AI解释所选版本差异');self.run_button.clicked.connect(self._request_clicked);row.addWidget(self.run_button)
        self.cancel_button=W.QPushButton('取消请求');self.cancel_button.clicked.connect(self.cancel_run);self.cancel_button.setEnabled(False);row.addWidget(self.cancel_button)
        self.export_button=W.QPushButton('导出实际比较与AI说明');self.export_button.clicked.connect(self.export);row.addWidget(self.export_button)
        close=W.QPushButton('关闭');close.clicked.connect(self.reject);row.addWidget(close)
        self.status=W.QLabel('请显式选择保存版本；未计算量以“—”显示。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.manager=TaskManager(self,current_context=lambda:(window.doc.project,window.doc.session_id));self.manager.completed.connect(self._completed);self.manager.failed.connect(self._failed)

    def _invalidate(self):
        self._selection_generation+=1;self.explanation='';self.context=None;self.answer.clear()
        if self._task_id and self.manager.pending_count:self.cancel_run()

    def _selection_changed(self):
        self._invalidate();self.entries=[];self.report=None;self.table.setRowCount(0);self.details.clear()

    def _reference_changed(self,*args):
        self._invalidate()
        if self.entries:self._render()

    def set_entries(self,entries):
        selected=copy.deepcopy(list(entries));comparison_context(selected,self.reference.currentData())
        self._invalidate();self.entries=selected;self._render()

    def load_selected(self):
        try:
            selected=[]
            for item in self.items.selectedItems():
                r=self.records[self.items.row(item)];result=store.load_result(r['result_key'])
                project=store.load(r['project_id'],r['version'])
                if not result_matches(project,result):raise ValueError('保存结果与所选版本不匹配')
                selected.append(ComparisonEntry(r['project_id'],r['version'],r['result_key'],r['name']+' · v'+str(r['version']),result))
            self.set_entries(selected);self.status.setText('已载入实际比较；可核对输入差异后请求AI解释。')
        except (ValueError,KeyError) as error:self.status.setText(str(error))

    def _render(self):
        self.report=comparison_context(self.entries,self.reference.currentData());rows=self.report['differences'];self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,key in enumerate(('label','electron_ev','transition_ev','electron_delta_ev','transition_delta_ev','sheet_density_cm2','potential_delta_max_v')):
                value=row[key];text='—' if value is None else f'{value:.7g}' if isinstance(value,(float,int)) else str(value)
                self.table.setItem(i,j,W.QTableWidgetItem(text))
        self.details.setPlainText(json.dumps({k:self.report[k] for k in ('physical_reference','baseline','input_differences','warnings')},ensure_ascii=False,indent=2))

    def request_explanation(self):
        if self.manager.pending_count:raise ValueError('请先等待或取消当前解释请求')
        if self.profile is None:raise ValueError('请先配置AI服务')
        self._render();self.explanation='';self.context=None;self.answer.clear()
        selected=copy.deepcopy(self.entries);reference=self.reference.currentData();prompt=self.prompt.text();profile=self.profile.model_copy(deep=True)
        self._request_generation=self._selection_generation;self._request_fingerprint=digest(self.report)
        self._task_id=self.manager.submit('AI版本比较',self.window.doc.project,fn=lambda progress,cancel:explain_comparison(self.client,profile,selected,prompt,reference=reference,cancel=cancel),document_session_id=self.window.doc.session_id,timeout=profile.timeout_seconds)
        self.run_button.setEnabled(False);self.cancel_button.setEnabled(True);self.status.setText('正在解释实际版本差异；可以取消。')
        return self._task_id

    def _request_clicked(self):
        try:
            if not self.entries:self.load_selected()
            self.request_explanation()
        except ValueError as error:self.status.setText(str(error))

    def _completed(self,context,kind,value):
        self._finished_controls()
        if self._closed or self._request_generation!=self._selection_generation:return
        try:
            current=comparison_context(self.entries,self.reference.currentData())
            if digest(current)!=self._request_fingerprint:raise ValueError('所选比较已改变，旧解释已丢弃')
            # Saved selections are independent of the current editing project,
            # but linked snapshots must still identify the same saved result.
            for entry in self.entries:
                if any(r['project_id']==entry.project_id and r['version']==entry.version for r in self.records):
                    saved=store.load_result(entry.result_key)
                    if saved is None or digest(saved)!=digest(entry.result):raise ValueError('保存结果已改变，旧解释已丢弃')
            self.report=current;self.explanation=value;self.context=context;self.answer.setPlainText(value);self.status.setText('解释完成。请结合模型限制核对；相关性不能证明因果。')
        except ValueError as error:self.explanation='';self.context=None;self.status.setText(str(error))

    def _failed(self,context,state,error):
        self.explanation='';self.context=None;self._finished_controls();self.status.setText(state+'：'+error)

    def _finished_controls(self):self.run_button.setEnabled(True);self.cancel_button.setEnabled(False)

    def cancel_run(self):
        if self._task_id:self.manager.cancel(self._task_id)
        self.explanation='';self.context=None;self.answer.clear()

    def export_bytes(self):
        current=comparison_context(self.entries,self.reference.currentData())
        if self.explanation and (self.context is None or not self.context.matches(self.window.doc.project,self.window.doc.session_id) or digest(current)!=self._request_fingerprint):raise ValueError('解释已过期，请重新请求')
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
            if len(self.entries)<=4:archive.writestr('actual-comparison.zip',export_comparison(self.entries,self.reference.currentData()))
            else:
                for i,entry in enumerate(self.entries[1:],2):archive.writestr(f'actual-comparison-1-{i}.zip',export_comparison([self.entries[0],entry],self.reference.currentData()))
            archive.writestr('comparison-context.json',json.dumps(current,ensure_ascii=False,indent=2,allow_nan=False))
            if self.explanation:
                archive.writestr('ai-explanation.txt',self.explanation)
                archive.writestr('ai-provenance.json',json.dumps(dict(provider_id=self.profile.id,model=self.profile.model,task_id=self.context.task_id,reference=current['reference_mode'],sources=[dict(project_id=e.project_id,version=e.version,result_key=e.result_key,input_hash=e.result['input_hash']) for e in self.entries],notice='AI解释；相关性不能证明因果；原始求解结果单独保存'),ensure_ascii=False,indent=2))
        return output.getvalue()

    def export(self):
        try:
            data=self.export_bytes();path,_=W.QFileDialog.getSaveFileName(self,'导出版本比较','AI版本比较.zip','ZIP (*.zip)')
            if path:Path(path).write_bytes(data)
        except (ValueError,OSError) as error:self.status.setText(str(error))

    def done(self,code):
        self._closed=True
        if self.manager.pending_count:self.cancel_run()
        loop=QtCore.QEventLoop();timer=QtCore.QTimer();timer.setInterval(20)
        timer.timeout.connect(lambda:loop.quit() if not self.manager.pending_count else None)
        if self.manager.pending_count:timer.start();loop.exec();timer.stop()
        self.manager.pool.waitForDone();super().done(code)
