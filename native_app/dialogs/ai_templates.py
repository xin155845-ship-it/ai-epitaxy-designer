"""Native catalog of explicit examples and local user structure snapshots."""
from PySide6 import QtCore, QtWidgets as W
from backend.app.ai.templates import TemplateStore, builtin_catalog, template_proposal
from backend.app.ai.proposals import compile_proposal


class AITemplatesDialog(W.QDialog):
    def __init__(self,window,store=None):
        super().__init__(window)
        self.window=window;self.store=store if store is not None else TemplateStore();self.value=None
        self.setWindowTitle('结构与模块模板库');self.resize(880,620)
        layout=W.QVBoxLayout(self);layout.setSpacing(12)
        intro=W.QLabel('保存当前完整结构或所选连续层块。生成后进入草案审查，可继续编辑数值；采用前不会修改项目。内置示例和用户模板均未经实验校准。')
        intro.setWordWrap(True);layout.addWidget(intro)
        body=W.QHBoxLayout();self.catalog=W.QListWidget();self.catalog.setAccessibleName('结构模板目录');self.catalog.setMinimumWidth(280)
        self.details=W.QPlainTextEdit();self.details.setReadOnly(True);self.details.setAccessibleName('模板详情与来源')
        body.addWidget(self.catalog,1);body.addWidget(self.details,2);layout.addLayout(body,1)
        self.include_globals=W.QCheckBox('使用用户模板保存的仿真与静电设置（边界保持当前值）');self.include_globals.setChecked(False)
        layout.addWidget(self.include_globals)
        form=W.QHBoxLayout();form.addWidget(W.QLabel('模板名称'));self.name=W.QLineEdit();self.name.setMaxLength(150);self.name.setAccessibleName('新用户模板名称');form.addWidget(self.name,1)
        layout.addLayout(form)
        buttons=W.QHBoxLayout()
        for label,handler in [('保存当前结构',lambda:self.save_current(self.name.text())),('保存所选连续层块',lambda:self.save_current(self.name.text(),True)),('生成草案',self.instantiate_selected),('删除所选用户模板',self.delete_selected),('取消',self.reject)]:
            b=W.QPushButton(label);b.setMinimumHeight(32);b.clicked.connect(lambda checked=False,fn=handler:self._safe(fn));buttons.addWidget(b)
            if label=='删除所选用户模板':self.delete_button=b
            if label=='生成草案':self.generate_button=b
        layout.addLayout(buttons)
        self.status=W.QLabel('仅保存本机结构数据，不访问外部来源，不调用AI。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.catalog.currentRowChanged.connect(self._describe);self.refresh()

    def _safe(self,fn):
        try:fn()
        except (ValueError,TypeError,OSError) as error:self.status.setText(str(error))

    def selected_record(self):
        item=self.catalog.currentItem()
        if item is None:raise ValueError('请先选择模板')
        data=item.data(QtCore.Qt.ItemDataRole.UserRole)
        return self.store.load(data['id']) if data.get('kind')=='user' else data

    def refresh(self,selected_id=None):
        self.catalog.clear()
        for record in builtin_catalog()+self.store.list():
            prefix='用户 · ' if record.get('kind')=='user' else '示例 · '
            item=W.QListWidgetItem(prefix+record['name']);item.setData(QtCore.Qt.ItemDataRole.UserRole,record);self.catalog.addItem(item)
            if record['id']==selected_id:self.catalog.setCurrentItem(item)
        if self.catalog.currentRow()<0:self.catalog.setCurrentRow(0)

    def _describe(self,*args):
        if self.catalog.currentItem() is None:return
        r=self.selected_record();user=r.get('kind')=='user'
        self.delete_button.setEnabled(user);self.include_globals.setEnabled(user)
        if not user:
            self.details.setPlainText(r['name']+'\n\n假设尺寸示例，非实验结构。\nGaAs/AlGaAs，300K；生长顺序为+z。\n'+ '\n'.join(f'{k}：{v}' for k,v in r['parameters'].items())+'\n\n生成后可在草案审查中编辑层厚、组分等。')
            return
        lines=[r['name'],r['verification_status'],'保存时间：'+r['created_at'],
               '范围：'+('完整结构' if r['scope']=='whole' else '仅所选连续层块，接触需审查'),
               '原边界偏压：'+str(r['boundary']['bias_v'])+'V（不自动采用）',
               '原温度：'+str(r['config']['temperature_k'])+'K；静电模式：'+r['electrostatics']['mode'],
               '内部界面：'+str(len(r['interfaces']))+'；块外界面未绑定：'+str(r['excluded_interface_count']),'']
        lines.extend(f"{i}. {s['layer']['material']} · {s['layer']['thickness_nm']:g}nm · x={s['layer']['al_fraction']:g}" for i,s in enumerate(r['layers'],1))
        lines.extend(f"界面{e['left_position']}→{e['right_position']}：面密度{e['parameters']['sheet_density_cm2']:g}cm⁻²" for e in r['interfaces'])
        self.details.setPlainText('\n'.join(lines))

    def save_current(self,name,selected_only=False):
        ids=None
        if selected_only:
            rows=sorted({i.row() for i in self.window.layers.selectionModel().selectedRows()})
            ids=[self.window.doc.project.structure.layers[i].id for i in rows]
        id=self.store.save(name,self.window.doc.project,ids)
        self.refresh(id);self.status.setText('已保存用户模板。相同名称会创建独立记录。');return id

    def instantiate_selected(self):
        payload=template_proposal(self.window.doc.project,self.selected_record(),include_global_settings=self.include_globals.isChecked())
        # Validate locks and capabilities now; unresolved scientific questions remain for review.
        compile_proposal(self.window.doc.project,payload,self.window.doc.session_id)
        self.value=payload;self.accept();return payload

    def delete_selected(self):
        record=self.selected_record()
        if record.get('kind')!='user':raise ValueError('内置示例不能删除')
        self.store.delete(record['id']);self.refresh();self.status.setText('已删除所选用户模板记录。')
