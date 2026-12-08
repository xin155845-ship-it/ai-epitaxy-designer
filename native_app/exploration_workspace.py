"""Generic structures share the main application's left-table/right-plot workspace."""
from uuid import uuid4
import pyqtgraph as pg
from PySide6 import QtCore as C,QtWidgets as W
from native_app.dialogs.exploration import ExplorationDialog


class ExplorationWorkspace(ExplorationDialog):
    changed=C.Signal()

    def __init__(self,owner,value,*,candidate=False):
        super().__init__(owner,value)
        self.owner=owner;self.workspace_id=uuid4().hex;self.adopted=not candidate;self.file_path=None
        from native_app.exploration_document import ExplorationDocument
        self.document=ExplorationDocument(value);self._restoring=False
        from native_app.layer_delegate import MaterialDelegate
        self.layer_table.setItemDelegateForColumn(0,MaterialDelegate(lambda:[m.material for m in self.value.materials],self.layer_table))
        self._draft_timer=C.QTimer(self);self._draft_timer.setSingleShot(True);self._draft_timer.setInterval(1800);self._draft_timer.timeout.connect(self.save_draft)
        self.setWindowFlags(C.Qt.WindowType.Widget)
        self.setMinimumSize(0,0)
        outer=self.layout();outer.removeWidget(self.tabs)
        result_page=self.tabs.widget(4);self.tabs.removeTab(4)
        self.tabs.removeTab(0)
        left=W.QWidget();layout=W.QVBoxLayout(left);layout.setContentsMargins(0,0,0,0)
        title=W.QLabel('外延结构');title.setObjectName('sectionTitle');layout.addWidget(title)
        self.project_name=W.QLineEdit(value.name);layout.addWidget(self.project_name)
        self.badge=W.QLabel();self.badge.setWordWrap(True);layout.addWidget(self.badge)
        layout.addWidget(self.layer_table,3);self.layer_table.setMinimumHeight(210)
        self.layer_table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.layer_table.setSelectionMode(W.QAbstractItemView.SelectionMode.ContiguousSelection)
        commands=W.QHBoxLayout()
        for label,op in [('添加','add'),('复制','duplicate'),('删除','delete'),('上移','up'),('下移','down')]:
            button=W.QPushButton(label);button.clicked.connect(lambda checked=False,op=op:self.safe(lambda:self.layer_command(op,max(0,self.layer_table.currentRow()))));commands.addWidget(button)
        layout.addLayout(commands)
        row=W.QHBoxLayout();repeat=W.QPushButton('选中层块 → 周期结构…');repeat.clicked.connect(self.repeat_dialog);row.addWidget(repeat)
        paste=W.QPushButton('粘贴层表…');paste.clicked.connect(self.paste_layers);row.addWidget(paste);layout.addLayout(row)
        from native_app.period_editor import edit_period,label_period_rows
        label_period_rows(self.layer_table,self.value.layers)
        edit_block=W.QPushButton('编辑周期层…')
        edit_block.clicked.connect(lambda:self.safe(lambda:edit_period(self,self.document,self.layer_table.currentRow(),self.restore_document)))
        row.addWidget(edit_block)
        self.layer_table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Interactive)
        for col,width in enumerate((110,78,95,95,110,100,140,55)):self.layer_table.setColumnWidth(col,width)
        material_buttons=W.QHBoxLayout();add_material=W.QPushButton('新增材料候选…');add_material.clicked.connect(self.add_material);material_buttons.addWidget(add_material);layout.addLayout(material_buttons)
        evidence=W.QPushButton('材料参数依据…')
        evidence.clicked.connect(lambda:self.safe(self.edit_material_evidence));material_buttons.addWidget(evidence)
        self.stack_summary=W.QLabel();layout.addWidget(self.stack_summary)
        layout.addWidget(self.tabs,2)
        self.splitter=W.QSplitter();self.splitter.addWidget(left);self.splitter.addWidget(result_page);self.splitter.setSizes([450,950])
        outer.insertWidget(1,self.splitter,1)
        self.ai_performance_button=owner.make_ai_performance_button()
        row=W.QHBoxLayout();head=W.QLabel('能带与量子态');head.setObjectName('sectionTitle');row.addWidget(head);row.addStretch()
        result_page.layout().insertLayout(0,row)
        self.layer_table.show();result_page.show()
        self.plot.setTitle('能带与量子态 · 材料带边预览',size='10pt')
        for button in self.findChildren(W.QPushButton):
            if button.text()=='关闭':
                button.setText('关闭项目页');button.clicked.disconnect();button.clicked.connect(lambda:owner.close_workspace(self))
        self.project_name.textChanged.connect(self.invalidate)
        self.preview_bands();self.update_badge()
        from native_app.analysis_regions import register_exploration
        register_exploration(owner.floating_ai,self)

    def read_value(self):
        value=super().read_value()
        if hasattr(self,'project_name'):value.name=self.project_name.text()
        return value

    def update_badge(self):
        self.badge.setText(('当前项目 · ' if self.adopted else 'AI候选预览 · 确认后计算 · ')+'通用材料一维近似，参数待核验')
        self.run_button.setText('运行探索计算' if self.adopted else '确认采用并计算')
        self.stack_summary.setText(f'{self.layer_table.rowCount()}层 · 总厚度{sum(l.thickness_nm for l in self.value.layers):g}nm')

    def set_generation_details(self,text,generation):
        notice=generation.notice or '云端生成候选，经本机结构与参数检查。'
        self.generation_details='\n\n'.join([text,notice,*generation.assumptions])
        self.generation_button=W.QPushButton('搭建依据与假设…')
        self.generation_button.setToolTip(notice)
        self.generation_button.clicked.connect(lambda:W.QMessageBox.information(self,'搭建依据与假设',self.generation_details))
        layout=self.badge.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.badge)+1,self.generation_button)

    def preview_bands(self):
        if self.result is not None:return
        self.plot.clear()
        try:
            value=self.read_value();table={m.material:m for m in value.materials};z=[];ec=[];ev=[];position=0.
            for layer in value.layers:
                m=table[layer.material];z.extend([position,position+layer.thickness_nm]);ec.extend([m.ec_ev]*2);ev.extend([m.ec_ev-m.gap_ev]*2);position+=layer.thickness_nm
            self.plot.plot(z,ec,pen=pg.mkPen('#303030',width=1.5),name='Ec 材料带边（待计算）')
            self.plot.plot(z,ev,pen=pg.mkPen('#a24d43',width=1.5),name='Ev 材料带边（待计算）')
            self.plot.setTitle('能带与量子态 · 材料带边预览（尚未计入电荷弯曲）',size='10pt')
            self.stack_summary.setText(f'{len(value.layers)}层 · 总厚度{position:g}nm')
        except (ValueError,KeyError):self.plot.setTitle('参数输入待修正 · 旧结果已失效',size='10pt')

    def invalidate(self,*args):
        if getattr(self,'_restoring',False):return
        super().invalidate(*args)
        if hasattr(self,'document'):
            try:
                value=self.read_value()
            except ValueError:pass
            else:
                try:self.document.replace(value)
                except ValueError as error:self.restore_document();self.status.setText(str(error));return
                self.value=value
                blocked=C.QSignalBlocker(self.layer_table)
                for row,layer in enumerate(value.layers):
                    for col,key in enumerate(self.layer_keys):
                        if key=='locked':continue
                        item=self.layer_table.item(row,col)
                        item.setFlags(item.flags() & ~C.Qt.ItemFlag.ItemIsEditable if layer.locked else item.flags() | C.Qt.ItemFlag.ItemIsEditable)
                del blocked
        if hasattr(self,'badge'):self.preview_bands();self.changed.emit();self._draft_timer.start()

    def restore_document(self):
        self._restoring=True
        try:
            self.value=self.document.value.model_copy(deep=True)
            for table,records,keys in [(self.layer_table,self.value.layers,self.layer_keys),(self.material_table,self.value.materials,self.material_keys)]:
                blocker=C.QSignalBlocker(table);table.setRowCount(len(records))
                for row,record in enumerate(records):
                    for col,key in enumerate(keys):
                        item=W.QTableWidgetItem(str(getattr(record,key)))
                        if key=='material' and keys==self.material_keys or getattr(record,'locked',False) and key!='locked':item.setFlags(item.flags() & ~C.Qt.ItemFlag.ItemIsEditable)
                        if key=='locked':item.setText('');item.setFlags(C.Qt.ItemFlag.ItemIsEnabled|C.Qt.ItemFlag.ItemIsSelectable|C.Qt.ItemFlag.ItemIsUserCheckable);item.setCheckState(C.Qt.CheckState.Checked if record.locked else C.Qt.CheckState.Unchecked)
                        table.setItem(row,col,item)
                del blocker
            from native_app.period_editor import label_period_rows
            label_period_rows(self.layer_table,self.value.layers)
            for key,edit in self.fields.items():edit.setText(str(getattr(self.value,key)))
            self.project_name.setText(self.value.name)
        finally:self._restoring=False
        super().invalidate();self.preview_bands();self.update_badge();self.changed.emit();self._draft_timer.start()

    def add_material(self):
        dialog=W.QDialog(self);dialog.setWindowTitle('新增材料候选 · 参数待核验');form=W.QFormLayout(dialog);fields={}
        for key,label,default in [('material','材料参数名称',''),('ec_ev','Ec（eV，共同能量参考）','0'),('gap_ev','Eg（eV）','1'),('electron_mass','me/m₀','0.067'),('hole_mass','mh/m₀','0.5'),('dielectric','相对介电常数','12'),('basis','来源 / 估算依据','用户新增占位候选，尚未核验')]:
            field=W.QLineEdit(default);form.addRow(label,field);fields[key]=field
        note=W.QLabel('默认数值仅用于建立可编辑候选，不代表所填材料的真实参数；按共同能量参考填写Ec。');note.setWordWrap(True);form.addRow(note)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
        if dialog.exec()!=W.QDialog.DialogCode.Accepted:return
        def apply():
            from backend.app.physics.exploration import ExplorationMaterial
            material=ExplorationMaterial(**{k:w.text() if k in ('material','basis') else float(w.text()) for k,w in fields.items()})
            from backend.app.physics.exploration import FIELD_LABELS,FieldEvidence
            for key in FIELD_LABELS:
                default={'ec_ev':0.,'gap_ev':1.,'electron_mass':.067,'hole_mass':.5,'dielectric':12.}
                changed=getattr(material,key)!=default[key]
                material.field_evidence[key]=FieldEvidence(kind='user' if changed else 'placeholder',
                    source=material.basis[:500] if changed else '新增材料表单的默认值',conditions='适用条件待核对')
            data=self.read_value().model_dump();data['materials'].append(material.model_dump())
            if self.document.replace(data):self.restore_document()
        self.safe(apply)

    def edit_material_evidence(self):
        from backend.app.physics.exploration import FIELD_LABELS, KIND_LABELS, FieldEvidence
        value=self.read_value()
        row=self.material_table.currentRow()
        if not 0<=row<len(value.materials):row=0
        material=value.materials[row]
        dialog=W.QDialog(self);dialog.setWindowTitle('材料参数依据 · '+material.material)
        layout=W.QVBoxLayout(dialog)
        table=W.QTableWidget(len(FIELD_LABELS),5);table.setHorizontalHeaderLabels(['参数','数值','性质','来源','适用条件'])
        layout.addWidget(table)
        for i,(key,label) in enumerate(FIELD_LABELS.items()):
            detail=material.field_evidence.get(key) or FieldEvidence(kind='unverified',source=material.basis[:500],conditions='旧记录的字段条件待核对')
            item=W.QTableWidgetItem(label);item.setFlags(item.flags() & ~C.Qt.ItemFlag.ItemIsEditable)
            table.setItem(i,0,item)
            number=W.QTableWidgetItem(str(getattr(material,key)));number.setFlags(number.flags() & ~C.Qt.ItemFlag.ItemIsEditable);table.setItem(i,1,number)
            kinds=W.QComboBox()
            for code,name in KIND_LABELS.items():kinds.addItem(name,code)
            kinds.setCurrentIndex(kinds.findData(detail.kind));table.setCellWidget(i,2,kinds)
            table.setItem(i,3,W.QTableWidgetItem(detail.source));table.setItem(i,4,W.QTableWidgetItem(detail.conditions))
        table.horizontalHeader().setStretchLastSection(True);dialog.resize(740,330)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec()!=W.QDialog.DialogCode.Accepted:return
        for i,key in enumerate(FIELD_LABELS):
            source=table.item(i,3).text().strip()
            kind=table.cellWidget(i,2).currentData()
            if kind=='reference' and not source:raise ValueError('来源记录需要填写可核对的依据')
            material.field_evidence[key]=FieldEvidence(kind=kind,source=source,conditions=table.item(i,4).text().strip())
        if self.document.replace(value):self.restore_document()

    def save_draft(self):
        if not self._dirty:return
        from backend.app.storage.workspace_drafts import save_exploration
        try:save_exploration(self.workspace_id,self.read_value(),self.file_path)
        except (ValueError,OSError):self.status.setText('当前输入未写入恢复副本，请修正输入并保存。')

    def clear_draft(self):
        from backend.app.storage.workspace_drafts import directory
        self._draft_timer.stop();path=directory()/(self.workspace_id+'.exploration.json')
        if path.exists():path.unlink()

    def layer_command(self,operation,index,**kwargs):
        self.document.replace(self.read_value())
        if self.document.layers(operation,index,**kwargs):self.restore_document()
        self.layer_table.selectRow(min(index,self.layer_table.rowCount()-1))

    def history(self,redo=False):
        try:self.read_value()
        except ValueError:self.restore_document();return
        if self.document.history(redo):self.restore_document()

    def repeat_dialog(self):
        rows=sorted({i.row() for i in self.layer_table.selectedIndexes()})
        if not rows:self.status.setText('请先选中一个或多个连续层');return
        count,ok=W.QInputDialog.getInt(self,'创建周期结构','选中层块的总周期数',2,2,100)
        if ok:self.safe(lambda:self.layer_command('repeat',rows[0],end=rows[-1],count=count))

    def paste_layers(self):
        text,ok=W.QInputDialog.getMultiLineText(self,'粘贴层表','每行：材料名称、厚度nm、ND、NA，以制表符或逗号分隔。使用当前材料参数表中的名称。',W.QApplication.clipboard().text())
        if not ok:return
        def apply():
            from backend.app.physics.exploration import ExplorationLayer
            import csv
            lines=list(csv.reader(text.strip().splitlines(),delimiter='\t' if '\t' in text else ','))
            rows=[]
            for cells in lines:
                if not 2<=len(cells)<=4:raise ValueError('每行需要2～4列；不含表头')
                rows.append(ExplorationLayer(material=cells[0].strip(),thickness_nm=float(cells[1]),donors_cm3=float(cells[2]) if len(cells)>2 else 0,acceptors_cm3=float(cells[3]) if len(cells)>3 else 0).model_dump())
            data=self.read_value().model_dump();data['layers']=rows
            if self.document.replace(data):self.restore_document()
        self.safe(apply)

    def start(self):
        if self.work:return
        try:self.read_value()
        except ValueError as e:self.status.setText('请调整输入：'+str(e));return
        if not self.adopted:self._dirty=True
        self.adopted=True;self.update_badge();super().start();self.changed.emit()

    def idle(self):
        super().idle();self.changed.emit()

    def calculated(self,kind,result):
        super().calculated(kind,result)
        self.tabs.setCurrentIndex(0)
        if self.result:self.plot.setTitle('能带与量子态 · 当前探索计算结果（未校准）',size='10pt')
        self.changed.emit()

    def save_project(self,path):
        super().save_project(path);self.file_path=str(path);self.adopted=True;self.clear_draft();self.update_badge();self.changed.emit()

    def keyPressEvent(self,event):
        if event.key()==C.Qt.Key.Key_Escape:event.accept();return
        super().keyPressEvent(event)

    def closeEvent(self,event):
        super().closeEvent(event)
        if event.isAccepted() and hasattr(self.owner,'project_tabs'):
            self.clear_draft()
            index=self.owner.project_tabs.indexOf(self)
            if index>=0:self.owner.project_tabs.removeTab(index)
