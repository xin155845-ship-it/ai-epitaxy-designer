"""Native, bounded structure blueprints; the editor never mutates a Project."""
from __future__ import annotations

import json
import math
from pathlib import Path
from sqlite3 import Error as DatabaseError
from uuid import uuid4

from PySide6 import QtCore, QtWidgets as W
from backend.app.catalog.service import (
    CatalogStore, load_catalog, instantiate, validate_blueprint, conversion_issues,
    compile_supported, export_json, export_csv, import_json,
)


class StructureCatalogDialog(W.QDialog):
    """Browse provenance, edit pattern rows and return only a compiled review draft."""

    fields = ('role', 'material', 'thickness_nm', 'composition', 'donors_cm3',
              'acceptors_cm3', 'interface_after', 'notes')

    def __init__(self, window, store=None, catalog=None):
        super().__init__(window)
        self.window = window
        self.store = store if store is not None else CatalogStore()
        self.catalog = catalog if catalog is not None else load_catalog()
        self.value = None
        self._data = None
        self._baseline = None
        self._closing_allowed = False
        self._committing_editor = False
        self._block_index = -1
        self._loading = False
        self.setWindowTitle('常见外延结构库 · 架构、来源与可编辑蓝图')
        self.resize(1260, 820)
        self.setMinimumSize(940, 660)
        root = W.QVBoxLayout(self)
        root.setSpacing(10)
        heading = W.QLabel('常见外延结构库')
        heading.setStyleSheet('font-size:10pt;font-weight:600;color:#28323c')
        root.addWidget(heading)
        intro = W.QLabel('选结构 → 核对来源与限制 → 搭建并填写参数。未知值保留为空；周期块仅编辑一次。符合现有模型的结构可进入计算草案审查。')
        intro.setWordWrap(True)
        root.addWidget(intro)
        split = W.QSplitter()
        root.addWidget(split, 1)
        left = W.QWidget()
        ll = W.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 8, 0)
        self.search = W.QLineEdit()
        self.search.setPlaceholderText('搜索名称、材料、用途')
        self.search.setAccessibleName('搜索结构目录')
        ll.addWidget(self.search)
        filters = W.QFormLayout()
        self.family_filter = self._filter('全部材料体系', sorted({e.family for e in self.catalog.entries}))
        self.device_filter = self._filter('全部器件用途', sorted({e.device for e in self.catalog.entries}))
        self.scope_filter = W.QComboBox()
        self.scope_filter.addItem('全部模型范围', '')
        self.scope_filter.addItem('有限一维量子演示', 'quantum_demo')
        self.scope_filter.addItem('仅结构蓝图', 'structure_only')
        for label, widget in [('材料体系', self.family_filter), ('器件用途', self.device_filter), ('模型范围', self.scope_filter)]:
            widget.setAccessibleName(label + '筛选')
            filters.addRow(label, widget)
            widget.currentIndexChanged.connect(self.refresh_entries)
        ll.addLayout(filters)
        self.library_tabs = W.QTabWidget()
        self.entries = W.QListWidget()
        self.entries.setAccessibleName('内置结构目录')
        self.saved = W.QListWidget()
        self.saved.setAccessibleName('本机保存的蓝图')
        self.library_tabs.addTab(self.entries, '内置目录')
        self.library_tabs.addTab(self.saved, '本机蓝图')
        ll.addWidget(self.library_tabs, 1)
        self.count_label = W.QLabel()
        ll.addWidget(self.count_label)
        self.instantiate_button = self._button('搭建此结构', self.instantiate_selected)
        self.open_saved_button = self._button('打开所选本机蓝图', self._open_selected_saved)
        ll.addWidget(self.instantiate_button)
        ll.addWidget(self.open_saved_button)
        split.addWidget(left)
        self.tabs = W.QTabWidget()
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName('结构架构、来源与模型限制')
        self.tabs.addTab(self.details, '目录架构与来源')
        editor = W.QWidget()
        el = W.QVBoxLayout(editor)
        meta = W.QFormLayout()
        self.name = W.QLineEdit()
        self.substrate = W.QLineEdit()
        self.name.setAccessibleName('蓝图名称')
        self.substrate.setAccessibleName('衬底材料')
        meta.addRow('蓝图名称', self.name)
        meta.addRow('衬底材料', self.substrate)
        el.addLayout(meta)
        self.capability = W.QLabel('请先从目录搭建结构，或打开本机蓝图。')
        self.capability.setWordWrap(True)
        self.capability.setStyleSheet('background:#f1f2f3;color:#28323c;padding:8px;border:1px solid #c9cdd1')
        el.addWidget(self.capability)
        help_text = W.QLabel('层序沿生长+z方向。空白数值＝未知；0＝明确的零。组分为元素/组分名→摩尔分数的JSON对象。界面属于该层之后，跨周期重复；空白＝无界面记录。')
        help_text.setWordWrap(True)
        el.addWidget(help_text)
        pattern_split = W.QSplitter()
        block_panel = W.QWidget()
        bl = W.QVBoxLayout(block_panel)
        bl.setContentsMargins(0, 0, 6, 0)
        bl.addWidget(W.QLabel('层块（不展开周期）'))
        self.blocks = W.QListWidget()
        self.blocks.setAccessibleName('周期层块列表')
        bl.addWidget(self.blocks, 1)
        bl.addWidget(self._button('添加层块', self.add_block))
        bl.addWidget(self._button('移除层块', self.remove_block))
        block_moves = W.QHBoxLayout()
        block_moves.addWidget(self._button('上移', lambda: self.move_block(-1)))
        block_moves.addWidget(self._button('下移', lambda: self.move_block(1)))
        bl.addLayout(block_moves)
        layer_panel = W.QWidget()
        pl = W.QVBoxLayout(layer_panel)
        pl.setContentsMargins(0, 0, 0, 0)
        form = W.QFormLayout()
        self.block_label = W.QLineEdit()
        self.block_label.setAccessibleName('当前层块名称')
        self.repeat = W.QSpinBox()
        self.repeat.setRange(1, 10000)
        self.repeat.setAccessibleName('当前层块重复次数')
        form.addRow('层块名称', self.block_label)
        form.addRow('重复次数（1–10000）', self.repeat)
        pl.addLayout(form)
        self.layer_table = W.QTableWidget(0, len(self.fields))
        self.layer_table.setAccessibleName('层参数编辑表，沿生长正z方向')
        self.layer_table.setHorizontalHeaderLabels([
            '层角色', '材料', '厚度（nm）', '组分JSON（0–1）', '施主ND（cm⁻³）',
            '受主NA（cm⁻³）', '层后界面JSON', '备注',
        ])
        self.layer_table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.layer_table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.layer_table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Interactive)
        for col, width in enumerate([115, 110, 110, 155, 130, 130, 170, 190]):
            self.layer_table.setColumnWidth(col, width)
        self.layer_table.setWordWrap(False)
        self.layer_table.horizontalHeaderItem(6).setToolTip(
            'JSON字段：sheet_density_cm2（有符号cm⁻²）、grading_width_nm（nm）、notes。未知数值填null；空白表示无记录。')
        pl.addWidget(self.layer_table, 1)
        layer_actions = W.QHBoxLayout()
        for label, fn in [('添加层', self.add_layer), ('移除所选层', self.remove_layer),
                          ('上移层', lambda: self.move_layer(-1)), ('下移层', lambda: self.move_layer(1))]:
            layer_actions.addWidget(self._button(label, fn))
        pl.addLayout(layer_actions)
        pl.addWidget(self._button('编辑所选层之后的界面…', self.edit_interface))
        pattern_split.addWidget(block_panel)
        pattern_split.addWidget(layer_panel)
        pattern_split.setSizes([160, 800])
        el.addWidget(pattern_split, 1)
        self.pattern_summary = W.QLabel()
        self.pattern_summary.setWordWrap(True)
        el.addWidget(self.pattern_summary)
        self.tabs.addTab(editor, '层块与参数')
        notes = W.QWidget()
        nl = W.QFormLayout(notes)
        self.description = W.QPlainTextEdit()
        self.assumptions = W.QPlainTextEdit()
        self.limitations = W.QPlainTextEdit()
        for label, widget in [('结构说明', self.description), ('假设（每行一项）', self.assumptions), ('限制（每行一项）', self.limitations)]:
            widget.setAccessibleName(label)
            nl.addRow(label, widget)
        self.current_sources = W.QPlainTextEdit()
        self.current_sources.setReadOnly(True)
        self.current_sources.setAccessibleName('当前编辑蓝图的原始来源与模型范围')
        nl.addRow('当前蓝图原始来源', self.current_sources)
        nl.addRow(W.QLabel('模型范围沿用目录记录，无法通过修改材料或备注解除。目录选择可独立浏览；此处保留当前编辑蓝图的原始来源。'))
        self.tabs.addTab(notes, '说明、假设与限制')
        self.tabs.setTabEnabled(1, False)
        self.tabs.setTabEnabled(2, False)
        split.addWidget(self.tabs)
        split.setSizes([300, 950])
        actions = W.QHBoxLayout()
        for label, fn in [('保存本机蓝图', self.save_current), ('导入JSON…', self._choose_import),
                          ('导出JSON…', lambda: self._choose_export('json')), ('导出层表CSV…', lambda: self._choose_export('csv'))]:
            actions.addWidget(self._button(label, fn))
        actions.addStretch()
        self.generate_button = self._button('生成计算草案', self.prepare_simulation)
        self.generate_button.setEnabled(False)
        actions.addWidget(self.generate_button)
        actions.addWidget(self._button('关闭', self.reject))
        root.addLayout(actions)
        self.status = W.QLabel('结构来源证明架构；演示尺寸不代表实测值或器件性能。保存和导出不修改当前计算项目。')
        self.status.setWordWrap(True)
        self.status.setAccessibleName('结构库操作结果与校验信息')
        root.addWidget(self.status)
        self.entries.currentItemChanged.connect(self._describe)
        self.library_tabs.currentChanged.connect(self._library_changed)
        self.search.textChanged.connect(self.refresh_entries)
        self.blocks.currentRowChanged.connect(self._switch_block)
        self.layer_table.itemChanged.connect(self._update_capability)
        for widget in (self.name, self.substrate, self.block_label):
            widget.textChanged.connect(self._update_capability)
        self.repeat.valueChanged.connect(self._update_capability)
        self.refresh_entries()
        self.refresh_saved()
        self._library_changed()

    @staticmethod
    def _filter(label, values):
        result = W.QComboBox()
        result.addItem(label, '')
        for value in values:
            result.addItem(value, value)
        return result

    def _button(self, label, fn):
        button = W.QPushButton(label)
        # Enter in a parameter field must never silently rebuild the structure.
        button.setAutoDefault(False)
        button.setMinimumHeight(32)
        button.setAccessibleName(label)
        button.clicked.connect(lambda checked=False: self._safe(fn))
        return button

    def _safe(self, fn):
        try:
            return fn()
        except (ValueError, TypeError, OSError, RuntimeError, DatabaseError) as error:
            self.status.setText('操作未完成：' + self._error_text(error))
            return None

    @staticmethod
    def _error_text(error):
        if hasattr(error, 'errors'):
            return '；'.join('.'.join(str(p) for p in item['loc']) + '：' + item['msg']
                            for item in error.errors()[:3])
        return str(error)[:650]

    def _library_changed(self, *_):
        self.instantiate_button.setVisible(self.library_tabs.currentIndex() == 0)
        self.open_saved_button.setVisible(self.library_tabs.currentIndex() == 1)

    def refresh_entries(self, *_):
        previous = self.entries.currentItem()
        previous_id = previous.data(QtCore.Qt.ItemDataRole.UserRole).id if previous else None
        self.entries.clear()
        needle = self.search.text().strip().casefold()
        for entry in self.catalog.entries:
            if any(value and getattr(entry, key) != value for key, value in (
                ('family', self.family_filter.currentData()), ('device', self.device_filter.currentData()),
                ('model_scope', self.scope_filter.currentData()),
            )):
                continue
            searchable = ' '.join([entry.name, entry.family, entry.device, entry.description] +
                                  [layer.material for block in entry.blocks for layer in block.layers])
            if needle and needle not in searchable.casefold():
                continue
            scope = '一维演示' if entry.model_scope == 'quantum_demo' else '仅结构'
            item = W.QListWidgetItem(f'{entry.name}\n{entry.family} · {scope}')
            item.setToolTip(entry.name + '\n' + entry.device)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, entry)
            self.entries.addItem(item)
            if entry.id == previous_id:
                self.entries.setCurrentItem(item)
        self.count_label.setText(f'匹配{self.entries.count()}项 / 内置{len(self.catalog.entries)}项')
        self.instantiate_button.setEnabled(bool(self.entries.count()))
        if self.entries.count() and self.entries.currentRow() < 0:
            self.entries.setCurrentRow(0)
        elif not self.entries.count():
            self.details.setPlainText('未找到匹配结构。请清空搜索或调整材料体系、用途及模型范围筛选。')

    def _describe(self, *_):
        item = self.entries.currentItem()
        if item:
            self.details.setPlainText(self._description(item.data(QtCore.Qt.ItemDataRole.UserRole)))

    def _description(self, entry):
        scope = ('有限一维量子算例；仅支持已验证GaAs/AlGaAs、300K模型。' if entry.model_scope == 'quantum_demo'
                 else '仅结构蓝图：可编辑、保存和导出，不能用于现有求解器。')
        lines = [entry.name, entry.family + ' / ' + entry.device, '衬底：' + entry.substrate,
                 '模型范围：' + scope, '', entry.description, '', '按生长+z方向排列：']
        for block in entry.blocks:
            lines.append(f'• {block.label} × {block.repeat}周期；每周期{len(block.layers)}层')
            for layer in block.layers:
                thickness = '待填' if layer.thickness_nm is None else str(layer.thickness_nm) + 'nm'
                lines.append(f'  {layer.role} | {layer.material} | {thickness}')
        lines += ['', '假设：'] + list(entry.assumptions) + ['', '限制：'] + list(entry.limitations)
        lines += ['', '来源（证明架构，不默认证明演示参数或器件性能）：']
        sources = {s.id: s for s in self.catalog.sources}
        for sid in entry.source_ids:
            source = sources.get(sid)
            if source is None:
                lines.append(sid + '：此导入来源的详情未收录在本机目录，请核实原始资料。')
            else:
                lines += [f'[{source.id}] {source.title}', source.url, '定位：' + source.locator,
                          '依据：' + source.evidence_basis, '支持：' + '；'.join(source.supports), '']
        return '\n'.join(lines)

    def instantiate_selected(self):
        item = self.entries.currentItem()
        if item is None:
            raise ValueError('请先选择内置结构')
        blueprint = instantiate(item.data(QtCore.Qt.ItemDataRole.UserRole))
        if not self._confirm_leave_blueprint():
            return None
        self._show_blueprint(blueprint)
        self.status.setText('已搭建可编辑蓝图。请核对参数、假设和限制；尚未修改计算项目。')
        return blueprint

    @property
    def blueprint(self):
        return self.build_blueprint() if self._data is not None else None

    def select_entry(self, identifier):
        """Select a known built-in entry, resetting filters if necessary."""
        if not any(entry.id == identifier for entry in self.catalog.entries):
            raise ValueError('未知内置结构ID：' + str(identifier))
        self.search.clear()
        for combo in (self.family_filter, self.device_filter, self.scope_filter):
            combo.setCurrentIndex(0)
        self.library_tabs.setCurrentIndex(0)
        for row in range(self.entries.count()):
            item = self.entries.item(row)
            if item.data(QtCore.Qt.ItemDataRole.UserRole).id == identifier:
                self.entries.setCurrentItem(item)
                return item.data(QtCore.Qt.ItemDataRole.UserRole)

    def show_blueprint(self, blueprint, *, unsaved=False):
        """Open a validated external draft without changing the numerical project."""
        blueprint=validate_blueprint(blueprint)
        if not self._confirm_leave_blueprint():return False
        self._show_blueprint(blueprint)
        if unsaved:self._baseline={}
        self.status.setText('外部蓝图已打开，请核对并保存。未知值与周期块均保留。')
        return True

    def _show_blueprint(self, blueprint):
        self._loading = True
        try:
            self.value = None
            self._data = blueprint.model_dump(mode='json')
            self._baseline = blueprint.model_dump(mode='json')
            self._block_index = -1
            self.name.setText(blueprint.name)
            self.substrate.setText(blueprint.substrate)
            self.description.setPlainText(blueprint.description)
            self.assumptions.setPlainText('\n'.join(blueprint.assumptions))
            self.limitations.setPlainText('\n'.join(blueprint.limitations))
            self.blocks.clear()
            self.blocks.addItems([b.label for b in blueprint.blocks])
            self.blocks.setCurrentRow(0)
            self._block_index = 0
            self._render_block()
            self.details.setPlainText(self._description(blueprint))
            self.current_sources.setPlainText(self._description(blueprint))
            self.tabs.setTabEnabled(1, True)
            self.tabs.setTabEnabled(2, True)
            self.tabs.setCurrentIndex(1)
        finally:
            self._loading = False
        self._update_capability()

    @staticmethod
    def _number(text, field):
        if not text.strip():
            return None
        value = float(text)
        if not math.isfinite(value):
            raise ValueError(field + '须为有限数值，未知请留空')
        return value

    @staticmethod
    def _json_object(text):
        def unique_pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError('JSON包含重复字段：' + key)
                result[key] = value
            return result
        return json.loads(text, object_pairs_hook=unique_pairs)

    def _commit_block(self):
        if self._data is None or self._block_index < 0:
            return
        original = self._data['blocks'][self._block_index]
        layers = []
        for row in range(self.layer_table.rowCount()):
            layer = dict(original['layers'][row])
            for col, key in enumerate(self.fields):
                text = self.layer_table.item(row, col).text()
                try:
                    if key in ('thickness_nm', 'donors_cm3', 'acceptors_cm3'):
                        layer[key] = self._number(text, key)
                    elif key in ('composition', 'interface_after'):
                        layer[key] = self._json_object(text) if text.strip() else ({} if key == 'composition' else None)
                        if layer[key] is not None and not isinstance(layer[key], dict):
                            raise ValueError('必须是JSON对象')
                    else:
                        layer[key] = text
                except (ValueError, TypeError) as error:
                    raise ValueError(f'当前层块第{row + 1}层，{self.layer_table.horizontalHeaderItem(col).text()}：{error}') from error
            layers.append(layer)
        # Do not replace this block until parsing has succeeded for all its cells.
        self._data['blocks'][self._block_index] = dict(original, layers=layers,
                                                      label=self.block_label.text(), repeat=self.repeat.value())

    def build_blueprint(self):
        if self._data is None:
            raise ValueError('请先搭建或打开一个蓝图')
        focused = W.QApplication.focusWidget()
        if (not self._committing_editor and isinstance(focused, W.QLineEdit)
                and self.layer_table.isAncestorOf(focused)):
            # Window-frame close can arrive before the active cell loses focus.
            self._committing_editor = True
            try:
                self.layer_table.commitData(focused)
            finally:
                self._committing_editor = False
        self._commit_block()
        data = dict(self._data, name=self.name.text(), substrate=self.substrate.text(),
                    description=self.description.toPlainText())
        # Preserve list entries containing embedded newlines if the text is unchanged.
        for key in ('assumptions', 'limitations'):
            text = getattr(self, key).toPlainText()
            if text != '\n'.join(self._data[key]):
                data[key] = text.splitlines() if text else []
        return validate_blueprint(data)

    def _render_block(self):
        block = self._data['blocks'][self._block_index]
        self.block_label.setText(block['label'])
        self.repeat.setValue(block['repeat'])
        self.layer_table.setRowCount(len(block['layers']))
        for row, layer in enumerate(block['layers']):
            for col, key in enumerate(self.fields):
                value = layer[key]
                if key in ('composition', 'interface_after'):
                    text = '' if value is None else json.dumps(value, ensure_ascii=False, allow_nan=False)
                else:
                    text = '' if value is None else str(value)
                item = W.QTableWidgetItem(text)
                item.setToolTip('层ID：' + layer['id'] + ('\n未知数值留空，不自动替换为零。' if key in ('thickness_nm', 'donors_cm3', 'acceptors_cm3') else ''))
                self.layer_table.setItem(row, col, item)
        self.layer_table.setCurrentCell(0, 0)

    def _switch_block(self, row):
        if self._loading or self._data is None or row < 0 or row == self._block_index:
            return
        try:
            self._commit_block()
        except (ValueError, TypeError) as error:
            self.status.setText(str(error))
            with QtCore.QSignalBlocker(self.blocks):
                self.blocks.setCurrentRow(self._block_index)
            return
        self._loading = True
        try:
            self._block_index = row
            self._render_block()
        finally:
            self._loading = False
        self._update_capability()

    def _update_capability(self, *_):
        if self._loading or self._data is None:
            return
        try:
            bp = self.build_blueprint()
            issues = conversion_issues(bp)
            expanded_count = sum(b.repeat * len(b.layers) for b in bp.blocks)
            unknown = sum(l.thickness_nm is None for b in bp.blocks for l in b.layers)
            self.pattern_summary.setText(f'{len(bp.blocks)}个层块 · 展开后{expanded_count}层 · {unknown}个模板层厚待填。预览为层序描述，不绘制虚构能带。CSV最多展开5000层。')
            self.blocks.item(self._block_index).setText(bp.blocks[self._block_index].label)
            if issues:
                self.capability.setText('当前仅可保存和导出：' + '；'.join(issues[:4]) +
                                        (f'；另有{len(issues) - 4}项' if len(issues) > 4 else ''))
            else:
                self.capability.setText('可生成有限一维量子计算草案 · GaAs/AlGaAs，300K。仍须经过现有草案审查；不承诺电流、增益、击穿或器件性能。')
            self.generate_button.setEnabled(not issues)
        except (ValueError, TypeError) as error:
            self.capability.setText('请修正参数：' + self._error_text(error))
            self.generate_button.setEnabled(False)

    def edit_interface(self):
        self.build_blueprint()
        row = self.layer_table.currentRow()
        if row < 0:
            raise ValueError('请选择界面所属的前一层')
        value = self._data['blocks'][self._block_index]['layers'][row]['interface_after']
        dialog = InterfaceEditor(value, self)
        if dialog.exec() == W.QDialog.DialogCode.Accepted:
            text = '' if dialog.value is None else json.dumps(dialog.value, ensure_ascii=False, allow_nan=False)
            self.layer_table.item(row, 6).setText(text)
            self.status.setText('已更新所选层之后的界面；未知面密度或宽度仍为待填值。')

    @staticmethod
    def _new_layer():
        return dict(id='layer-' + uuid4().hex, role='待填层', material='待填材料', thickness_nm=None,
                    composition={}, donors_cm3=None, acceptors_cm3=None, interface_after=None, notes='')

    def _refresh_blocks(self, row):
        self._loading = True
        try:
            self.blocks.clear()
            self.blocks.addItems([b['label'] for b in self._data['blocks']])
            self._block_index = row
            self.blocks.setCurrentRow(row)
            self._render_block()
        finally:
            self._loading = False
        self._update_capability()

    def add_block(self):
        self.build_blueprint()
        if len(self._data['blocks']) >= 81:
            raise ValueError('最多81个层块')
        self._data['blocks'].append(dict(id='block-' + uuid4().hex, label='新增层块', repeat=1,
                                         layers=[self._new_layer()]))
        self._refresh_blocks(len(self._data['blocks']) - 1)

    def remove_block(self):
        self.build_blueprint()
        if len(self._data['blocks']) == 1:
            raise ValueError('至少保留一个层块')
        del self._data['blocks'][self._block_index]
        self._refresh_blocks(min(self._block_index, len(self._data['blocks']) - 1))

    def move_block(self, offset):
        self.build_blueprint()
        row = self._block_index
        target = row + offset
        if not 0 <= target < len(self._data['blocks']):
            return
        blocks = self._data['blocks']
        blocks[row], blocks[target] = blocks[target], blocks[row]
        self._refresh_blocks(target)
        self.status.setText('已调整层块顺序；请核对新的块间相邻界面。')

    def add_layer(self):
        self.build_blueprint()
        layers = self._data['blocks'][self._block_index]['layers']
        if len(layers) >= 81:
            raise ValueError('每个层块最多81个模板层')
        row = self.layer_table.currentRow() + 1
        layers.insert(row, self._new_layer())
        self._refresh_blocks(self._block_index)
        self.layer_table.setCurrentCell(row, 0)

    def remove_layer(self):
        self.build_blueprint()
        layers = self._data['blocks'][self._block_index]['layers']
        if len(layers) == 1:
            raise ValueError('层块至少保留一层；可移除整个层块')
        row = self.layer_table.currentRow()
        if row < 0:
            raise ValueError('请选择要移除的层')
        del layers[row]
        self._refresh_blocks(self._block_index)
        self.layer_table.setCurrentCell(min(row, len(layers) - 1), 0)
        self.status.setText('已移除所选层及其层后界面记录；相邻层的界面方向请核对。')

    def move_layer(self, offset):
        self.build_blueprint()
        layers = self._data['blocks'][self._block_index]['layers']
        row = self.layer_table.currentRow()
        target = row + offset
        if row < 0 or not 0 <= target < len(layers):
            return
        layers[row], layers[target] = layers[target], layers[row]
        self._refresh_blocks(self._block_index)
        self.layer_table.setCurrentCell(target, 0)
        self.status.setText('已调整层序。界面记录随所属层移动；请核对新的相邻层与生长+z方向。')

    def save_current(self):
        bp = self.build_blueprint()
        identifier = self.store.save(bp)
        self._baseline = bp.model_dump(mode='json')
        self.refresh_saved(identifier)
        self.status.setText('已保存本机蓝图：' + bp.name + '。未知数值和周期模式均保留。')
        return identifier

    def refresh_saved(self, selected_id=None):
        self.saved.clear()
        for bp in self.store.list():
            item = W.QListWidgetItem(bp.name + '\n' + bp.family)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, bp.blueprint_id)
            self.saved.addItem(item)
            if bp.blueprint_id == selected_id:
                self.saved.setCurrentItem(item)
        if self.saved.count() and self.saved.currentRow() < 0:
            self.saved.setCurrentRow(0)
        self.open_saved_button.setEnabled(bool(self.saved.count()))

    def _open_selected_saved(self):
        item = self.saved.currentItem()
        if item is None:
            raise ValueError('尚无本机蓝图；请先搭建并保存')
        return self.load_saved(item.data(QtCore.Qt.ItemDataRole.UserRole))

    def load_saved(self, identifier):
        bp = self.store.load(identifier)
        if not self._confirm_leave_blueprint():
            return None
        self._show_blueprint(bp)
        self.status.setText('已打开本机蓝图：' + bp.name)
        return bp

    def export_current(self, path, format='json'):
        bp = self.build_blueprint()
        if format not in ('json', 'csv'):
            raise ValueError('仅支持JSON和CSV')
        content = export_json(bp) if format == 'json' else export_csv(bp)
        Path(path).write_bytes(content)
        self.status.setText('已导出：' + str(path))
        return Path(path)

    def import_file(self, path):
        if Path(path).stat().st_size > 2_000_000:
            raise ValueError('JSON文件过大（最大2MB）')
        bp = import_json(Path(path).read_bytes())
        if not self._confirm_leave_blueprint():
            return None
        self._show_blueprint(bp)
        self.status.setText('已导入蓝图；请核对原始来源记录和未知参数。')
        return bp

    def _choose_import(self):
        path, _ = W.QFileDialog.getOpenFileName(self, '导入结构蓝图', '', '结构蓝图（*.json）')
        if path:
            return self.import_file(path)

    def _choose_export(self, format):
        bp = self.build_blueprint()
        path, _ = W.QFileDialog.getSaveFileName(self, '导出结构蓝图' if format == 'json' else '导出层表',
                                               'structure.' + format, format.upper() + ' (*.' + format + ')')
        if path:
            return self.export_current(path, format)

    def prepare_simulation(self):
        bp = self.build_blueprint()
        issues = conversion_issues(bp)
        if issues:
            raise ValueError('无法生成计算草案：' + '；'.join(issues))
        if self.window is None or not hasattr(self.window, 'doc'):
            raise ValueError('请从项目窗口打开结构库后生成计算草案')
        compiled = compile_supported(self.window.doc.project, bp, self.window.doc.session_id)
        self.value = compiled
        super().accept()
        return compiled

    def is_dirty(self):
        """Compare semantic editor contents, including invalid unfinished inputs."""
        if self._data is None or self._baseline is None:
            return False
        try:
            return self.build_blueprint().model_dump(mode='json') != self._baseline
        except (ValueError, TypeError):
            return True

    def _ask_unsaved(self):
        box = W.QMessageBox(self)
        box.setWindowTitle('蓝图有未保存的修改')
        box.setText('是否先保存当前蓝图的修改？')
        box.setInformativeText('保存到本机蓝图库后继续；放弃会丢弃本次修改；取消则保留当前编辑。')
        save = box.addButton('保存', W.QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton('放弃', W.QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton('取消', W.QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        return 'save' if box.clickedButton() is save else 'discard' if box.clickedButton() is discard else 'cancel'

    def _confirm_leave_blueprint(self):
        if not self.is_dirty():
            return True
        choice = self._ask_unsaved()
        if choice == 'discard':
            return True
        if choice == 'save':
            try:
                self.save_current()
                return True
            except (ValueError, TypeError, OSError, RuntimeError, DatabaseError) as error:
                self.status.setText('保存未完成，已保留当前编辑：' + self._error_text(error))
        return False

    def reject(self):
        if self._closing_allowed or self._confirm_leave_blueprint():
            super().reject()

    def closeEvent(self, event):
        # Accepted drafts have already been handed to the explicit review flow.
        delivered = self.value is not None and self.result() == W.QDialog.DialogCode.Accepted
        if not delivered and not self._confirm_leave_blueprint():
            event.ignore()
            return
        self._closing_allowed = True
        try:
            super().closeEvent(event)
        finally:
            self._closing_allowed = False


class InterfaceEditor(W.QDialog):
    """Explicit optional values: an absent interface differs from unknown charge."""

    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.value = value
        self.setWindowTitle('所选层之后的界面')
        self.resize(520, 350)
        layout = W.QVBoxLayout(self)
        note = W.QLabel('界面位于所选层的+z侧。周期内的层后界面会随周期重复；最后一层的界面是否适用，须核对实际相邻层。空白保留为未知，零表示明确无该贡献。')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.present = W.QCheckBox('保存此界面记录')
        self.present.setChecked(value is not None)
        layout.addWidget(self.present)
        fields = W.QFormLayout()
        value = value or {}
        self.sheet = W.QLineEdit('' if value.get('sheet_density_cm2') is None else str(value['sheet_density_cm2']))
        self.width = W.QLineEdit('' if value.get('grading_width_nm') is None else str(value['grading_width_nm']))
        self.notes = W.QPlainTextEdit(value.get('notes', ''))
        for label, widget in [('有符号面密度（cm⁻²）', self.sheet), ('渐变宽度（nm）', self.width), ('界面说明', self.notes)]:
            widget.setAccessibleName(label)
            fields.addRow(label, widget)
            widget.setEnabled(self.present.isChecked())
            self.present.toggled.connect(widget.setEnabled)
        layout.addLayout(fields)
        self.error = W.QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok | W.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        try:
            if self.present.isChecked():
                from backend.app.catalog.models import Interface
                self.value = Interface.model_validate(dict(
                    sheet_density_cm2=StructureCatalogDialog._number(self.sheet.text(), '面密度'),
                    grading_width_nm=StructureCatalogDialog._number(self.width.text(), '渐变宽度'),
                    notes=self.notes.toPlainText(),
                )).model_dump(mode='json')
            else:
                self.value = None
        except (ValueError, TypeError) as error:
            self.error.setText(StructureCatalogDialog._error_text(error))
            return
        super().accept()
