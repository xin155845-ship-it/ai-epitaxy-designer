"""Local engineering validation workspace using the currently selected ordinary project."""
from pathlib import Path

import pyqtgraph as pg
from PySide6 import QtCore as C,QtWidgets as W
from backend.app.performance.holdout import KINDS,OBS,evaluate,parse_cases,export_report,template_csv
from native_app.workers import Work
from native_app.plots import compact_plot


class HoldoutValidationDialog(W.QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        if owner.active_exploration() is not None:raise ValueError('请先切换到GaAs/AlGaAs数值项目')
        self.source=owner.doc.project.model_copy(deep=True)
        self.csv_text='';self.report=None;self._worker=None;self._pool=C.QThreadPool(self)
        self.setWindowTitle('独立样品对照 · GaAs/AlGaAs基态跃迁');self.resize(980,710)
        layout=W.QVBoxLayout(self)
        head=W.QLabel(f'源结构：{self.source.name} · 修订{self.source.revision} · {self.source.config.temperature_k:g}K')
        head.setWordWrap(True);layout.addWidget(head)
        help_label=W.QLabel('每行指定样品、独立分组、温度、层号与厚度，以本机模型对照参考能量或真空波长。'
            'train行仅留档，holdout行计入统计。谱峰与单带基态跃迁的差异单独汇总。')
        help_label.setWordWrap(True);layout.addWidget(help_label)
        row=W.QHBoxLayout();layout.addLayout(row)
        self.load_button=W.QPushButton('导入参考CSV…');self.load_button.clicked.connect(self.choose_file);row.addWidget(self.load_button)
        self.demo_button=W.QPushButton('载入合成演示');self.demo_button.clicked.connect(self.demo);row.addWidget(self.demo_button)
        sample=W.QPushButton('导出CSV模板…');sample.clicked.connect(self.save_template);row.addWidget(sample)
        self.run_button=W.QPushButton('计算留出工况');self.run_button.clicked.connect(self.start);row.addWidget(self.run_button)
        self.stop_button=W.QPushButton('取消');self.stop_button.clicked.connect(self.cancel);row.addWidget(self.stop_button)
        self.export_button=W.QPushButton('导出对照…');self.export_button.clicked.connect(self.save_report);row.addWidget(self.export_button)
        self.status=W.QLabel('请导入参考数据或载入合成演示。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.table=W.QTableWidget(0,8)
        self.table.setHorizontalHeaderLabels(['样品／组','来源','工况','观测','参考（eV）','预测（eV）','残差（meV）','状态'])
        self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);layout.addWidget(self.table,2)
        self.plot=pg.PlotWidget(background='w');compact_plot(self.plot);self.plot.setLabel('left','预测－参考','meV')
        self.plot.setLabel('bottom','CSV记录序号');self.plot.addLegend();layout.addWidget(self.plot,1)
        self.summary=W.QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.busy(False)

    def example(self):
        layers=self.source.structure.layers
        selected=next((i for i,l in enumerate(layers) if l.material=='GaAs' and not l.locked),0)
        return template_csv(selected+1,layers[selected].thickness_nm)

    def load(self,text):
        if self._worker:return
        cases=parse_cases(text)
        self.csv_text=text;self.report=None;self.plot.clear();self.summary.clear()
        self.show_rows(cases)
        self.status.setText(f'已载入{len(cases)}条记录，其中{sum(c["split"]=="holdout" for c in cases)}条留出。')
        self.busy(False)

    def demo(self):self.load(self.example())

    def save_template(self):
        name,_=W.QFileDialog.getSaveFileName(self,'导出合成示例模板','独立样品模板.csv','CSV (*.csv)')
        if name:
            try:Path(name).write_text(self.example(),encoding='utf-8-sig',newline='')
            except OSError as error:self.status.setText(str(error))

    def choose_file(self):
        name,_=W.QFileDialog.getOpenFileName(self,'导入参考样品','','CSV (*.csv)')
        if name:
            try:
                file=Path(name)
                if file.stat().st_size>1_000_000:raise ValueError('CSV超过1MB上限')
                self.load(file.read_text(encoding='utf-8-sig'))
            except (OSError,ValueError) as error:self.status.setText('导入未完成：'+str(error))

    def busy(self,active):
        self.load_button.setEnabled(not active);self.demo_button.setEnabled(not active)
        self.run_button.setEnabled(bool(self.csv_text) and not active);self.stop_button.setEnabled(active)
        self.export_button.setEnabled(self.report is not None and not active)

    def start(self):
        if self._worker or not self.csv_text:return
        source=self.source;text=self.csv_text
        work=Work('独立样品对照',lambda progress,cancel:evaluate(source,text,progress=progress,cancel=cancel),600)
        self._worker=work;self.report=None;self.busy(True);self.plot.clear();self.summary.clear()
        self.show_rows(parse_cases(text))
        work.signals.progress.connect(lambda i,total:self.status.setText(f'本机计算 {i}/{total}'))
        work.signals.finished.connect(self.completed);work.signals.failed.connect(self.failed);self._pool.start(work)

    def completed(self,_,report):
        self._worker=None;self.report=report;self.busy(False);self.show_rows(report['rows'])
        compared=[r for r in report['rows'] if r['status']=='compared']
        self.status.setText(f'已完成{len(compared)}条独立对照，残差为预测减参考。')
        self.summary.setText('\n'.join(f"{KINDS[s['source_kind']]} · {OBS[s['observable']]}：{s['count']}条／{s['independent_groups']}个组，"
            f"逐记录平均绝对误差{s['mae_mev']:.3g}meV，均方根误差{s['rmse_mev']:.3g}meV" for s in report['summary']))
        palette=['#30343a','#996742','#5f785e','#846878','#477577','#756854']
        for j,summary in enumerate(report['summary']):
            points=[(i+1,r['residual_mev']) for i,r in enumerate(report['rows'])
                if r['status']=='compared' and (r['source_kind'],r['observable'])==(summary['source_kind'],summary['observable'])]
            self.plot.plot([x for x,_ in points],[y for _,y in points],pen=None,symbol='o',symbolSize=7,
                symbolPen=palette[j],symbolBrush=palette[j],name=KINDS[summary['source_kind']]+' · '+OBS[summary['observable']])

    def failed(self,_,reason):
        self._worker=None;self.busy(False);self.status.setText(reason)

    def cancel(self):
        if self._worker:self._worker.cancelled.set()

    def show_rows(self,rows):
        self.table.setRowCount(len(rows))
        for i,r in enumerate(rows):
            state={'training_record':'训练留档','compared':'已对照','unavailable':'条件不适用'}.get(r.get('status'),r['split'])
            values=[r['sample_id']+'／'+r['group_id'],KINDS[r['source_kind']],f"{r['temperature_K']:g}K · 第{r['layer_index']}层 {r['thickness_nm']:g}nm",
                    OBS[r['observable']],r['reference_ev'],r.get('predicted_ev'),r.get('residual_mev'),state]
            for col,value in enumerate(values):
                item=W.QTableWidgetItem('—' if value is None else f'{value:.7g}' if isinstance(value,float) else str(value))
                item.setToolTip(r.get('reason') if col==7 and r.get('reason') else r['source'] if col==1 else item.text())
                self.table.setItem(i,col,item)
        self.table.resizeColumnsToContents()

    def save_report(self):
        if not self.report:return
        name,_=W.QFileDialog.getSaveFileName(self,'导出独立对照','跃迁能量对照.json','完整快照与汇总 (*.json);;逐样品表 (*.csv)')
        if name:
            try:export_report(name,self.report);self.status.setText('对照结果已导出。')
            except (OSError,ValueError) as error:self.status.setText(str(error))

    def done(self,code):
        if self._worker or self._pool.activeThreadCount():
            self.cancel();C.QTimer.singleShot(75,lambda:self.done(code));return
        from native_app.plot_cleanup import close_plot_widgets
        close_plot_widgets(self.plot)
        super().done(code)
