"""Native editable provisional project with real, bounded local calculations."""
import csv
import json
from pathlib import Path
from PySide6 import QtCore as C,QtWidgets as W
import pyqtgraph as pg
from backend.app.physics.exploration import ExplorationInput,load_exploration,run_exploration
from backend.app.fingerprints import digest
from native_app.workers import Work
from native_app.plot_cleanup import close_plot_widgets


class ExplorationDialog(W.QDialog):
    layer_keys=('material','thickness_nm','donors_cm3','acceptors_cm3','sheet_density_cm2','grading_width_nm','notes','locked')
    material_keys=('material','ec_ev','gap_ev','electron_mass','hole_mass','dielectric','basis')

    def __init__(self,owner,value):
        super().__init__(owner)
        self.value=ExplorationInput.model_validate(value.model_dump());self.result=None;self._request_hash=None
        self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1);self.work=None;self._retired=[];self._closing=False;self._dirty=False
        self.setWindowTitle('通用结构探索计算 · 候选参数待核验');self.resize(1200,820)
        layout=W.QVBoxLayout(self)
        note=W.QLabel('结构和参数已一起导入。可直接运行或修改后重算。这里使用候选参数进行一维标量近似，含固定电荷电势；未自洽、未校准，不代表完整器件或激光模型。')
        note.setWordWrap(True);layout.addWidget(note)
        self.tabs=W.QTabWidget();layout.addWidget(self.tabs,1)
        self.layer_table=self.table(self.value.layers,self.layer_keys,['材料参数行','厚度（nm）','ND（cm⁻³）','NA（cm⁻³）','后界面电荷（cm⁻²）','后界面渐变（nm）','依据与备注','锁定'])
        self.tabs.addTab(self.layer_table,'结构与参数')
        self.material_table=self.table(self.value.materials,self.material_keys,['材料参数行','Ec（eV）','Eg（eV）','me/m₀','mh/m₀','相对介电常数','来源、条件与估算依据'])
        self.tabs.addTab(self.material_table,'材料候选参数')
        settings=W.QWidget();form=W.QFormLayout(settings);self.fields={}
        for key,label in [('dz_nm','网格间距（nm）'),('states','有限域本征态数'),('temperature_k','参数温度标签（K，不自动外推）'),('left_potential_v','左端电势（V）'),('right_potential_v','右端电势（V）')]:
            edit=W.QLineEdit(str(getattr(self.value,key)));edit.textChanged.connect(self.invalidate);self.fields[key]=edit;form.addRow(label,edit)
        self.tabs.addTab(settings,'仿真设置')
        assumptions=W.QPlainTextEdit();assumptions.setReadOnly(True)
        assumptions.setPlainText('\n'.join(self.value.assumptions)+'\n\n资料ID：'+', '.join(self.value.source_ids));self.tabs.addTab(assumptions,'假设与待核对项')
        result_page=W.QWidget();rl=W.QVBoxLayout(result_page)
        self.plot=pg.PlotWidget(background='w');self.plot.setLabel('bottom','生长方向z',units='nm');self.plot.setLabel('left','能量',units='eV');self.plot.addLegend();rl.addWidget(self.plot,2)
        from native_app.plots import compact_plot
        compact_plot(self.plot)
        self.summary=W.QPlainTextEdit();self.summary.setReadOnly(True);rl.addWidget(self.summary,1);self.tabs.addTab(result_page,'计算结果')
        self.status=W.QLabel('候选已导入；确认这些建议值后可运行。');self.status.setWordWrap(True);layout.addWidget(self.status)
        row=W.QHBoxLayout();layout.addLayout(row)
        self.run_button=W.QPushButton('运行探索计算');self.run_button.clicked.connect(self.start);row.addWidget(self.run_button)
        self.cancel_button=W.QPushButton('取消计算');self.cancel_button.setEnabled(False);self.cancel_button.clicked.connect(self.cancel);row.addWidget(self.cancel_button)
        b=W.QPushButton('保存探索项目…');b.clicked.connect(lambda:self.safe(self.choose_save));row.addWidget(b)
        self.export_result_button=W.QPushButton('导出结果与曲线…');self.export_result_button.setEnabled(False);self.export_result_button.clicked.connect(lambda:self.safe(self.choose_export));row.addWidget(self.export_result_button)
        b=W.QPushButton('关闭');b.clicked.connect(self.close);row.addWidget(b)
        for table in (self.layer_table,self.material_table):table.itemChanged.connect(self.invalidate)

    def table(self,records,keys,headers):
        table=W.QTableWidget(len(records),len(keys));table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Interactive);table.horizontalHeader().setStretchLastSection(True);table.setWordWrap(False)
        for row,record in enumerate(records):
            for col,key in enumerate(keys):
                item=W.QTableWidgetItem(str(getattr(record,key)));item.setToolTip(item.text())
                if key=='material' and keys==self.material_keys or getattr(record,'locked',False) and key!='locked':item.setFlags(item.flags() & ~C.Qt.ItemFlag.ItemIsEditable)
                if key=='locked':item.setText('');item.setFlags(C.Qt.ItemFlag.ItemIsEnabled|C.Qt.ItemFlag.ItemIsSelectable|C.Qt.ItemFlag.ItemIsUserCheckable);item.setCheckState(C.Qt.CheckState.Checked if record.locked else C.Qt.CheckState.Unchecked)
                table.setItem(row,col,item)
        from native_app.design.tokens import polish_table
        polish_table(table)
        return table

    def safe(self,fn):
        try:return fn()
        except Exception as e:self.status.setText('请调整输入：'+str(e))

    def invalidate(self,*args):
        self._dirty=True;self.result=None;self.export_result_button.setEnabled(False);self.plot.clear();self.summary.clear()
        self.status.setText('参数已修改，旧结果已失效；运行后显示新结果。')

    def read_value(self):
        data=self.value.model_dump()
        for table,section,keys in [(self.layer_table,'layers',self.layer_keys),(self.material_table,'materials',self.material_keys)]:
            for row,record in enumerate(data[section]):
                changed=False
                for col,key in enumerate(keys):
                    text=table.item(row,col).text();value=table.item(row,col).checkState()==C.Qt.CheckState.Checked if key=='locked' else text if key in ('material','notes','basis') else float(text)
                    if record[key]!=value:
                        changed=True
                        if section=='materials' and key not in ('material','basis'):
                            record.setdefault('field_evidence',{})[key]=dict(kind='user',source='用户编辑参数表',conditions='适用条件待核对')
                    record[key]=value
                if changed and section=='materials' and not record['basis'].startswith('用户编辑'):
                    record['basis']='用户编辑候选参数，尚未核验；原依据：'+record['basis']
                    record['source_ids']=[]
        for key,edit in self.fields.items():data[key]=int(edit.text()) if key=='states' else float(edit.text())
        return ExplorationInput.model_validate(data)

    def start(self):
        if self.work:return
        def launch():
            self.value=self.read_value();self.result=None;self.export_result_button.setEnabled(False)
            self._request_hash=digest(self.value.model_dump(mode='json'));snapshot=self.value.model_copy(deep=True)
            work=Work('探索计算',lambda progress,cancel:run_exploration(snapshot,cancel=cancel),120);self.work=work
            work.signals.finished.connect(self.calculated);work.signals.failed.connect(self.failed)
            self.run_button.setEnabled(False);self.cancel_button.setEnabled(True);self.status.setText('正在本机计算有限域本征态与固定电荷电势…')
            owner=self.parent()
            if hasattr(self,'owner'):owner=self.owner
            if hasattr(owner,'task_center'):owner.task_center.observe_work('通用结构探索计算',snapshot.name,work)
            self._pool.start(work)
        self.safe(launch)

    def idle(self):
        if self.work:self._retired.append(self.work)
        self.work=None;self.run_button.setEnabled(True);self.cancel_button.setEnabled(False)

    def calculated(self,kind,result):
        work=self.work;cancelled=work is None or work.cancelled.is_set();self.idle()
        try:current=digest(self.read_value().model_dump(mode='json'))
        except ValueError:current=None
        if work is not None:work.result_state='cancelled' if cancelled else 'stale' if current!=self._request_hash else 'succeeded'
        if cancelled or current!=self._request_hash:
            if not cancelled and current!=self._request_hash:
                from native_app.stale_archive import StaleOutputArchive
                StaleOutputArchive().try_add('通用结构探索计算',result.get('input_snapshot',{}),result)
            self.status.setText('已取消或输入已改变，计算输出未采用。')
        else:
            self.display_saved_result(result)
        if self._closing:C.QTimer.singleShot(0,self.close)

    def display_saved_result(self,result):
        self.result=result;self.export_result_button.setEnabled(True);self.plot.clear()
        z=result['z_nm'];self.plot.plot(z,result['ec_ev'],pen=pg.mkPen('#303030',width=1.5),name='Ec 探索')
        self.plot.plot(z,result['ev_ev'],pen=pg.mkPen('#a24d43',width=1.5),name='Ev 探索')
        for i,energy in enumerate(result['electron_levels_ev'][:6]):self.plot.plot([z[0],z[-1]],[energy]*2,pen=pg.mkPen('#68766e',style=C.Qt.PenStyle.DashLine),name=f'e{i+1}')
        lines=[f"实际网格：{result['grid_points']}点",'电子有限域本征值（eV）：'+', '.join(f'{v:.6g}' for v in result['electron_levels_ev']),
               '空穴对应价带能级（eV）：'+', '.join(f'{v:.6g}' for v in result['hole_valence_levels_ev'])]
        if result['transition']:
            t=result['transition'];lines += [f"独立基态能量差：{t['energy_ev']:.6g}eV；真空波长换算：{t['vacuum_wavelength_nm']:.6g}nm",t['label']]
        lines += [f"归一误差：{result['normalization_error']:.3e}；相对残差：{result['relative_residual']:.3e}",'\n模型限制：']+result['warnings']
        self.summary.setPlainText('\n'.join(lines));self.tabs.setCurrentIndex(4);self.status.setText('探索计算完成；结果对应当前候选参数，可导出复核。')

    def failed(self,state,error):
        self.idle();self.status.setText('探索计算未完成：'+error)
        if self._closing:C.QTimer.singleShot(0,self.close)

    def cancel(self):
        if self.work:self.work.cancelled.set();self.status.setText('已请求取消，等待本机数值步骤结束。')

    def save_project(self,path):
        self.value=self.read_value()
        from backend.app.storage.workspace_drafts import atomic_text
        atomic_text(path,self.value.model_dump_json(indent=2));self._dirty=False
        self.status.setText('已保存完整结构、材料候选、条件与假设。')

    def choose_save(self):
        path,_=W.QFileDialog.getSaveFileName(self,'保存探索项目',self.value.name+'.epiexplore.json','探索项目 (*.epiexplore.json)')
        if path:self.save_project(path)

    @classmethod
    def from_path(cls,owner,path):
        from backend.app.storage.project_files import read_project_file
        kind,value=read_project_file(path)
        if kind!='exploration':raise ValueError('这是普通项目，请通过“文件→打开”载入主窗口')
        return cls(owner,value)

    def export_result(self,path):
        if self.result is None or self.result['input_hash']!=digest(self.read_value().model_dump(mode='json')):raise ValueError('请先计算当前参数')
        target=Path(path);target.write_text(json.dumps(self.result,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
        with target.with_suffix('.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.writer(f);writer.writerow(['z_nm','ec_ev','ev_ev','phi_v'])
            writer.writerows(zip(*(self.result[k] for k in ('z_nm','ec_ev','ev_ev','phi_v'))))
        from matplotlib.figure import Figure
        figure=Figure(figsize=(9,5));ax=figure.subplots()
        for key,label in [('ec_ev','Ec'),('ev_ev','Ev')]:ax.plot(self.result['z_nm'],self.result[key],label=label)
        ax.set(xlabel='z (nm)',ylabel='Energy (eV)',title='Provisional scalar model; uncalibrated');ax.legend();figure.tight_layout()
        figure.savefig(target.with_suffix('.png'),dpi=200);figure.savefig(target.with_suffix('.svg'));figure.clear()
        self.status.setText('已导出JSON输入与结果、CSV真实曲线及PNG/SVG图。')

    def choose_export(self):
        path,_=W.QFileDialog.getSaveFileName(self,'导出探索结果',self.value.name+'-result.json','JSON (*.json)')
        if path:self.export_result(path)

    def closeEvent(self,event):
        if self._pool.activeThreadCount():
            self._closing=True;self.cancel();event.ignore();C.QTimer.singleShot(60,self.close);return
        if not getattr(self,'_plots_closed',False):close_plot_widgets(self.plot);self._plots_closed=True
        event.accept()
