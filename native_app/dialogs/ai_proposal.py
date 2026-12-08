"""Editable, locally recompiled AI drafts; accepting never mutates the document."""
from copy import deepcopy
from PySide6 import QtCore, QtWidgets as W
from backend.app.schemas import Project
from backend.app.fingerprints import digest
from backend.app.ai.proposals import compile_proposal
from native_app.dialogs.interfaces import InterfacesDialog


class AIProposalDialog(W.QDialog):
    layer_fields = ('material', 'al_fraction', 'thickness_nm', 'donors_cm3', 'acceptors_cm3', 'notes')

    def __init__(self, window, compiled):
        super().__init__(window)
        self.window = window
        self.compiled = compiled
        self.base = window.doc.project.model_copy(deep=True)
        self.snapshot = digest(self.base.model_dump())
        self.session = window.doc.session_id
        self.value = None
        self.setWindowTitle('核对并补全AI结构提案')
        self.resize(1120, 760)
        layout = W.QVBoxLayout(self)
        heading = W.QLabel(compiled.title + '\n' + compiled.summary)
        heading.setWordWrap(True)
        layout.addWidget(heading)
        hint = W.QLabel('填写后先在本机重新校验，再返回候选预览。层序与锁定状态不可在此修改；结构调整请重新描述需求生成提案。')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        tabs = W.QTabWidget()
        layout.addWidget(tabs, 1)
        self.layers = W.QTableWidget(len(compiled.candidate.structure.layers), 7)
        self.layers.setHorizontalHeaderLabels(['层ID（只读）', '材料', 'Al组分x', '厚度（nm）', '施主（cm⁻³）', '受主（cm⁻³）', '备注'])
        self.layers.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch)
        for row, layer in enumerate(compiled.candidate.structure.layers):
            for col, value in enumerate([layer.id] + [getattr(layer, key) for key in self.layer_fields]):
                item = W.QTableWidgetItem(str(value))
                if col == 0 or layer.locked:
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                if layer.locked:
                    item.setToolTip('此层已锁定，不能修改')
                self.layers.setItem(row, col, item)
        tabs.addTab(self.layers, '逐层参数')
        # Reuse the established adjacent-pair editor, including signed units and locks.
        self.interfaces = InterfacesDialog(compiled.candidate, self)
        self.interfaces.setWindowFlags(QtCore.Qt.WindowType.Widget)
        for buttons in self.interfaces.findChildren(W.QDialogButtonBox):
            buttons.hide()
        tabs.addTab(self.interfaces, '相邻界面')
        page = W.QWidget()
        form = W.QFormLayout(page)
        self.mode = self._combo([('材料带边（不计算电荷反馈）', 'band_edges'), ('给定电荷/边界电势（未自洽）', 'external_potential'), ('平衡电子SP', 'equilibrium_sp')], compiled.candidate.electrostatics.mode)
        form.addRow('计算模式', self.mode)
        self.electrical_fields = {}
        e = compiled.candidate.electrostatics
        for side, label in [('left', '左端'), ('right', '右端')]:
            boundary = getattr(e, side + '_boundary')
            kind = self._combo([('电势φ（V）', 'potential'), ('沿+z电位移D（C/m²）', 'displacement')], boundary.kind)
            value = W.QLineEdit(str(boundary.value))
            setattr(self, side + '_kind', kind)
            setattr(self, side + '_value', value)
            row = W.QHBoxLayout(); row.addWidget(kind); row.addWidget(value)
            form.addRow(label, row)
        self.fermi_mode = self._combo([('固定费米能级EF', 'fixed_fermi'), ('固定电子面密度Ns', 'fixed_sheet_density')], e.fermi_mode)
        form.addRow('占据控制', self.fermi_mode)
        for key, label in [('fermi_level_ev', 'EF（eV；GaAs价带顶为零）'), ('sheet_density_cm2', '电子Ns（cm⁻²；非界面电荷）')]:
            widget = W.QLineEdit(str(getattr(e, key)))
            self.electrical_fields[key] = widget
            form.addRow(label, widget)
        form.addRow(W.QLabel('两端D均沿生长+z取正；至少一端指定电势。材料参数仅支持300K；不自动填写未经验证的材料常数。'))
        tabs.addTab(page, '电静力学')
        sim = W.QWidget(); sf = W.QFormLayout(sim); self.simulation_fields = {}
        for key, label in [('temperature_k', '温度（K）'), ('dz_nm', '网格间距（nm）'), ('states', '请求态数')]:
            widget = W.QLineEdit(str(getattr(compiled.candidate.config, key)))
            self.simulation_fields[key] = widget; sf.addRow(label, widget)
        for key, label in [('refine_check', '网格加密检查'), ('heavy_holes', '重空穴标量近似')]:
            widget = W.QCheckBox(label); widget.setChecked(getattr(compiled.candidate.config, key))
            self.simulation_fields[key] = widget; sf.addRow(widget)
        tabs.addTab(sim, '仿真设置')
        review = W.QWidget(); rl = W.QVBoxLayout(review)
        text = W.QPlainTextEdit(); text.setReadOnly(True)
        sources = compiled.payload.get('sources', [])
        text.setPlainText('待核对问题：\n' + '\n'.join(compiled.questions or ['无']) + '\n\n模型假设（只读）：\n' + '\n'.join(compiled.assumptions or ['无']) + '\n\n来源记录（只读）：\n' + '\n'.join(' · '.join(str(s.get(k, '')) for k in ('id', 'title', 'location')) for s in sources))
        rl.addWidget(text)
        self.questions_confirm = W.QCheckBox('待填项已逐项核对，采用以上填写值')
        self.questions_confirm.setToolTip('只消除模型列出的待填问题；物理模式问题仍须通过实际参数修正。')
        rl.addWidget(self.questions_confirm)
        tabs.addTab(review, '问题、假设与来源')
        self.error = W.QLabel(); self.error.setWordWrap(True); self.error.setStyleSheet('color:#a33224')
        layout.addWidget(self.error)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok | W.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(W.QDialogButtonBox.StandardButton.Ok).setText('校验并预览候选')
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _combo(items, selected):
        widget = W.QComboBox()
        for label, key in items: widget.addItem(label, key)
        widget.setCurrentIndex(widget.findData(selected))
        return widget

    def _edited_candidate(self):
        data = self.compiled.candidate.model_dump()
        for row, layer in enumerate(data['structure']['layers']):
            for col, key in enumerate(self.layer_fields, 1):
                text = self.layers.item(row, col).text()
                layer[key] = text if key in ('material', 'notes') else float(text)
        data['interfaces'] = [r.model_dump() for r in self.interfaces.value()]
        e = data['electrostatics']; e['mode'] = self.mode.currentData(); e['fermi_mode'] = self.fermi_mode.currentData()
        for side in ('left', 'right'):
            e[side + '_boundary'] = dict(kind=getattr(self, side + '_kind').currentData(), value=float(getattr(self, side + '_value').text()))
        for key, widget in self.electrical_fields.items(): e[key] = float(widget.text())
        for key, widget in self.simulation_fields.items():
            data['config'][key] = widget.isChecked() if isinstance(widget, W.QCheckBox) else int(widget.text()) if key == 'states' else float(widget.text())
        return Project.model_validate(data)

    def _addresses(self, operations, candidate_ids):
        """Track original creation aliases through reorder, insert and repeat ops.

        Unaliased inserted/repeated layers carry unique opaque markers and cannot
        be addressed in a correction; their IDs change on every recompilation.
        """
        tokens = [layer.id for layer in self.base.structure.layers]
        aliases = {}
        for op in operations:
            kind = op['op']
            def token(value): return aliases.get(value, value)
            if kind == 'create_structure':
                tokens = [f'new:{i}' for i in range(1, len(op['layers']) + 1)]
                aliases = {value:value for value in tokens}
            elif kind == 'insert_layer':
                index = op.get('index')
                if index is None: index = tokens.index(token(op['after_layer_id'])) + 1
                tokens.insert(index, object())
            elif kind == 'delete_layer':
                tokens.remove(token(op['layer_id']))
            elif kind == 'move_layer':
                current = token(op['layer_id'])
                tokens.insert(op['to_index'], tokens.pop(tokens.index(current)))
            elif kind == 'repeat_block':
                indices = [tokens.index(token(value)) for value in op['layer_ids']]
                tokens[indices[-1]+1:indices[-1]+1] = [object() for _ in range(len(indices) * (op['count']-1))]
        return {lid:address for lid,address in zip(candidate_ids,tokens) if isinstance(address,str)}

    def build_proposal(self):
        document = self.window.doc
        if document.session_id != self.session or digest(document.project.model_dump()) != self.snapshot or self.snapshot != self.compiled.base_snapshot_key or not self.compiled.context.matches(document.project, document.session_id):
            raise ValueError('提案已过期，请重新生成')
        edited = self._edited_candidate()
        payload = deepcopy(self.compiled.payload)
        if self.questions_confirm.isChecked(): payload['questions'] = []
        original = self.compiled.candidate
        old_ids = [l.id for l in self.base.structure.layers]
        ids = [l.id for l in edited.structure.layers]
        ops = payload['operations']
        simple_create = sum(op['op'] == 'create_structure' for op in ops) == 1 and all(op['op'] in ('create_structure', 'set_layer', 'set_interface', 'remove_interface', 'set_simulation', 'set_electrostatics') for op in ops)
        if simple_create:
            # Preserve explicit interface removals before whole-structure replacement.
            removals = [dict(op='remove_interface', left_layer_id=i.left_layer_id, right_layer_id=i.right_layer_id) for i in self.base.interfaces]
            explicit = {(op.get('left_layer_id'), op.get('right_layer_id')) for op in ops if op['op'] == 'remove_interface'}
            if any((i.left_layer_id, i.right_layer_id) not in explicit for i in self.base.interfaces):
                raise ValueError('替换结构必须显式移除原有界面，请重新生成')
            ops = removals + [dict(op='create_structure', substrate=edited.structure.substrate, layers=[{k:v for k,v in l.model_dump().items() if k not in ('id', 'locked')} for l in edited.structure.layers])]
            addresses = {lid:f'new:{index}' for index,lid in enumerate(ids, 1)}
            baseline = self.base
            interface_before = []
        elif ids == old_ids:
            ops = []
            addresses = {lid:lid for lid in ids}
            baseline = self.base
            interface_before = self.base.interfaces
        else:
            ops = deepcopy(ops)
            addresses = self._addresses(ops, ids)
            baseline = original
            interface_before = original.interfaces
        if not simple_create:
            for before, after in zip(baseline.structure.layers, edited.structure.layers):
                changes = {k:v for k,v in after.model_dump().items() if k not in ('id', 'locked') and v != getattr(before, k)}
                if changes:
                    if after.id not in addresses: raise ValueError('此复杂结构的新层无法唯一定位，请按当前填写要求重新生成提案')
                    ops.append(dict(op='set_layer', layer_id=addresses[after.id], changes=changes))
        def interface_map(records): return {(i.left_layer_id,i.right_layer_id):i.model_dump() for i in records}
        before_map = interface_map(interface_before); after_map = interface_map(edited.interfaces)
        for pair in before_map.keys() | after_map.keys():
            if before_map.get(pair) == after_map.get(pair): continue
            if any(lid not in addresses for lid in pair): raise ValueError('此复杂结构的界面无法唯一定位，请重新生成提案')
            op = dict(op='remove_interface' if pair not in after_map else 'set_interface', left_layer_id=addresses[pair[0]], right_layer_id=addresses[pair[1]])
            if pair in after_map: op['changes'] = {k:v for k,v in after_map[pair].items() if k not in ('left_layer_id','right_layer_id')}
            ops.append(op)
        for section, kind in [('config', 'set_simulation'), ('electrostatics', 'set_electrostatics')]:
            changes = {k:v for k,v in getattr(edited, section).model_dump().items() if v != getattr(baseline, section).model_dump()[k]}
            if changes: ops.append(dict(op=kind, changes=changes))
        # Keep an original valid no-op operation if a review made no changes.
        payload['operations'] = ops or deepcopy(payload['operations'])
        if edited.model_dump() != original.model_dump() or self.questions_confirm.isChecked():
            payload['summary'] = payload['summary'][:7900] + '\n人工核对：以上填写值已在本机重新校验。'
        result = compile_proposal(self.base, payload, self.session)
        if result.questions: raise ValueError('；'.join(result.questions))
        return result

    def accept(self):
        try:
            value = self.build_proposal()
        except (ValueError, TypeError) as error:
            self.error.setText(str(error)); self.error.setFocus(); return
        self.value = value
        super().accept()
