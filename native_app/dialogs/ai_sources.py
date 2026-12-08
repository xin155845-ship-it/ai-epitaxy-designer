"""Project-scoped, local source selection. No network or material-provider writes.

AISourcesDialog(parent=None, project_id='', store=None) exposes selected_sources
and selected_images only after explicit selection; Accepted means use in caller.
parameter_extract_requested emits checked SourceChunks and closes Accepted.
"""
import base64
import json
from pathlib import Path

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from backend.app.ai.sources import SourceChunk, read_source, image_data, render_pdf_page
from backend.app.ai.knowledge import KnowledgeStore


class AISourcesDialog(W.QDialog):
    parameter_extract_requested = C.Signal(object)

    def __init__(self, parent=None, project_id='', store=None):
        super().__init__(parent)
        self.project_id = project_id or '__unassigned__'
        self.store = store if store is not None else KnowledgeStore()
        self.selected_sources = []
        self.selected_images = []
        self._checked = set()
        self._chunks = {}
        self.setWindowTitle('AI资料与项目知识')
        self.setMinimumSize(820, 600)
        self.resize(1060, 760)
        root = W.QVBoxLayout(self)
        root.setSpacing(12)
        privacy = W.QLabel('资料仅保存在本机当前项目索引中。勾选资料并点击“用于AI上下文”后，主窗口才可将其发送给所选模型。原图需单独授权。')
        privacy.setWordWrap(True)
        root.addWidget(privacy)
        self.tabs = W.QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_sources()
        self._build_memory()
        self._build_candidates()
        self.status = W.QLabel('')
        self.status.setWordWrap(True)
        self.status.setAccessibleName('资料操作状态')
        root.addWidget(self.status)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Cancel)
        buttons.button(W.QDialogButtonBox.Cancel).setText('关闭')
        use = buttons.addButton('用于AI上下文', W.QDialogButtonBox.AcceptRole)
        use.clicked.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.refresh_sources()
        self.refresh_memory()
        self.refresh_candidates()

    def _button(self, text, callback, layout):
        button = W.QPushButton(text)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def _build_sources(self):
        page = W.QWidget(); layout = W.QVBoxLayout(page)
        bar = W.QHBoxLayout()
        self._button('添加本地文件…', self.browse_file, bar)
        self.search_edit = W.QLineEdit()
        self.search_edit.setPlaceholderText('检索当前项目资料')
        self.search_edit.setAccessibleName('当前项目资料检索')
        self.search_edit.returnPressed.connect(lambda: self.search_sources(self.search_edit.text()))
        bar.addWidget(self.search_edit, 1)
        self._button('检索', lambda: self.search_sources(self.search_edit.text()), bar)
        self._button('显示全部', self.refresh_sources, bar)
        layout.addLayout(bar)
        self.source_count = W.QLabel()
        layout.addWidget(self.source_count)
        split = W.QSplitter()
        self.source_list = W.QListWidget()
        self.source_list.setAccessibleName('资料列表：勾选后用于AI')
        self.source_list.setSelectionMode(W.QAbstractItemView.ExtendedSelection)
        self.source_list.currentItemChanged.connect(self._preview_source)
        self.source_list.itemChanged.connect(self._check_changed)
        split.addWidget(self.source_list)
        preview = W.QWidget(); preview_layout = W.QVBoxLayout(preview)
        self.source_identity = W.QLabel('选择资料查看原文与出处')
        self.source_identity.setWordWrap(True)
        self.source_identity.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
        preview_layout.addWidget(self.source_identity)
        self.source_text = W.QPlainTextEdit(); self.source_text.setReadOnly(True)
        self.source_text.setAccessibleName('资料原文，只读')
        preview_layout.addWidget(self.source_text, 1)
        self.image_preview = W.QLabel('原图预览在本窗口显示；PDF请点击“预览原页”')
        self.image_preview.setAlignment(C.Qt.AlignCenter)
        self.image_preview.setMinimumHeight(110)
        self.image_preview.setAccessibleName('所选原图或PDF页预览')
        preview_layout.addWidget(self.image_preview)
        self._button('预览原页／原图', self.preview_image, preview_layout)
        split.addWidget(preview); split.setSizes([370, 650])
        layout.addWidget(split, 1)
        self.send_images_check = W.QCheckBox('发送所选原图或PDF页图像')
        self.send_images_check.setChecked(False)
        layout.addWidget(self.send_images_check)
        actions = W.QHBoxLayout()
        self._button('删除选中索引（保留原文件）', self.delete_selected_sources, actions)
        actions.addStretch()
        self._button('从勾选资料提取参数候选…', self.request_parameter_extraction, actions)
        layout.addLayout(actions)
        self.tabs.addTab(page, '资料')

    def _build_memory(self):
        page = W.QWidget(); layout = W.QVBoxLayout(page)
        note = W.QLabel('记录当前项目的结构与仿真约束；仅保存明确确认的内容。以下条目按项目隔离。')
        note.setWordWrap(True); layout.addWidget(note)
        self.memory_list = W.QListWidget(); layout.addWidget(self.memory_list, 1)
        self.memory_list.currentItemChanged.connect(self._load_memory)
        form = W.QFormLayout()
        self.memory_key = W.QLineEdit(); form.addRow('约束名称', self.memory_key)
        self.memory_value = W.QPlainTextEdit(); form.addRow('约束内容', self.memory_value)
        layout.addLayout(form)
        actions = W.QHBoxLayout()
        self._button('保存约束', self.save_memory, actions)
        self._button('删除选中约束', self.delete_memory, actions)
        layout.addLayout(actions)
        self.tabs.addTab(page, '项目约束')

    def _build_candidates(self):
        page = W.QWidget(); layout = W.QVBoxLayout(page)
        note = W.QLabel('候选参数必须核对原文、单位和适用条件。人工审阅仅改变候选状态，不会启用或改写材料参数库。')
        note.setWordWrap(True); layout.addWidget(note)
        self.candidate_table = W.QTableWidget(0, 7)
        self.candidate_table.setHorizontalHeaderLabels(['参数', '数值', '单位', '适用条件', '来源ID', '状态', '审阅备注'])
        self.candidate_table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.candidate_table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.candidate_table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.candidate_table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeToContents)
        self.candidate_table.horizontalHeader().setStretchLastSection(True)
        self.candidate_table.itemSelectionChanged.connect(self._load_review_notes)
        layout.addWidget(self.candidate_table, 1)
        form = W.QFormLayout()
        self.parameter_name = W.QLineEdit(); form.addRow('参数名称', self.parameter_name)
        self.parameter_value = W.QLineEdit(); self.parameter_value.setPlaceholderText('空白表示未知；不得猜测')
        form.addRow('数值', self.parameter_value)
        self.parameter_unit = W.QLineEdit('未知'); form.addRow('单位', self.parameter_unit)
        self.parameter_conditions = W.QLineEdit('未知'); form.addRow('适用条件', self.parameter_conditions)
        self.parameter_source = W.QLineEdit(); form.addRow('来源ID', self.parameter_source)
        layout.addLayout(form)
        self._button('新增待核验候选', self.add_candidate, layout)
        self.review_notes = W.QPlainTextEdit(); self.review_notes.setMaximumHeight(70)
        self.review_notes.setAccessibleName('候选参数审阅备注')
        form2 = W.QFormLayout(); form2.addRow('审阅备注', self.review_notes); layout.addLayout(form2)
        actions = W.QHBoxLayout()
        for label, status in [('标记已审阅', 'reviewed'), ('退回待核验', 'pending'), ('拒绝候选', 'rejected')]:
            self._button(label, lambda _=False, s=status: self.review_candidate(s), actions)
        self._button('刷新候选', self.refresh_candidates, actions)
        layout.addLayout(actions)
        self.tabs.addTab(page, '材料参数候选')

    @staticmethod
    def parse_pages(text):
        pages = []
        for part in text.replace('，', ',').split(','):
            values = part.strip().split('-')
            if len(values) == 1 and values[0].isdigit():
                start = end = int(values[0])
            elif len(values) == 2 and all(v.strip().isdigit() for v in values):
                start, end = (int(v) for v in values)
            else: raise ValueError('页码请填写1或1,3-5等格式。')
            if start < 1 or end < start or end - start >= 200:
                raise ValueError('页码从1开始，每次最多选择200页。')
            pages.extend(range(start, end + 1))
            if len(pages) > 200: raise ValueError('每次最多选择200页。')
        return list(dict.fromkeys(pages))

    def browse_file(self):
        path, _ = W.QFileDialog.getOpenFileName(self, '选择本地资料', '', '支持的资料 (*.txt *.md *.csv *.tsv *.docx *.xlsx *.pdf *.png *.jpg *.jpeg *.webp)')
        if not path: return
        try:
            pages = None
            if Path(path).suffix.lower() == '.pdf':
                value, ok = W.QInputDialog.getText(self, '选择PDF页码', '只读取指定页（从1开始，最多200页），如1,3-5：')
                if not ok: return
                pages = self.parse_pages(value)
            self.add_file(path, pages=pages)
        except Exception as exc: self.status.setText(f'未添加资料：{exc}')

    def add_file(self, path, pages=None):
        if Path(path).suffix.lower() == '.pdf' and pages is None:
            raise ValueError('请先明确选择PDF页码（从1开始，最多200页）。')
        chunks = read_source(path, pages=pages)
        self.store.add(chunks, project_id=self.project_id)
        self.refresh_sources()
        self.status.setText(f'已在本机添加{len(chunks)}个资料片段；尚未发送。')
        return chunks

    def refresh_sources(self):
        # Store search intentionally rejects empty queries; listing stays bounded.
        with self.store._connect() as db:
            rows = db.execute('SELECT * FROM sources WHERE project_id=? ORDER BY title,page,id LIMIT 1000', (self.project_id,)).fetchall()
        chunks = [SourceChunk(r['id'], r['title'], r['source_path'], r['page'], r['text'], r['digest'], r['kind'], json.loads(r['metadata'])) for r in rows]
        self._show_sources(chunks)

    def search_sources(self, query):
        if not query.strip(): self.refresh_sources(); return []
        chunks = self.store.search(query, project_id=self.project_id, limit=100)
        self._show_sources(chunks)
        return chunks

    def _show_sources(self, chunks):
        self.source_list.blockSignals(True); self.source_list.clear()
        for chunk in chunks:
            self._chunks[chunk.id] = chunk
            page = f'第{chunk.page}页' if chunk.page else '无页码'
            item = W.QListWidgetItem(f'{chunk.title} · {page}\nID {chunk.id[:12]} · SHA256 {chunk.digest[:12]}')
            item.setToolTip(f'来源ID：{chunk.id}\nSHA256：{chunk.digest}\n{chunk.source_path}')
            item.setData(C.Qt.UserRole, chunk)
            item.setFlags(item.flags() | C.Qt.ItemIsUserCheckable)
            item.setCheckState(C.Qt.Checked if chunk.id in self._checked else C.Qt.Unchecked)
            self.source_list.addItem(item)
        self.source_list.blockSignals(False)
        self.source_count.setText(f'当前项目显示{len(chunks)}个片段；已勾选{len(self._checked)}个。只发送明确勾选的内容。')
        if chunks: self.source_list.setCurrentRow(0)

    def _check_changed(self, item):
        chunk = item.data(C.Qt.UserRole)
        if item.checkState() == C.Qt.Checked: self._checked.add(chunk.id)
        else: self._checked.discard(chunk.id)
        self.source_count.setText(f'当前项目显示{self.source_list.count()}个片段；已勾选{len(self._checked)}个。只发送明确勾选的内容。')

    def _preview_source(self, item, previous=None):
        self.image_preview.clear()
        if item is None: self.source_text.clear(); self.source_identity.setText('选择资料查看原文与出处'); return
        chunk = item.data(C.Qt.UserRole)
        self.source_identity.setText(f'{chunk.title} · '+(f'第{chunk.page}页' if chunk.page else '原文件无固定页码')+f'\n来源ID：{chunk.id}\nSHA256：{chunk.digest}')
        self.source_text.setPlainText(chunk.text)
        self.parameter_source.setText(chunk.id)
        if chunk.kind == 'image': self.preview_image()

    def preview_image(self):
        item = self.source_list.currentItem()
        if item is None: return
        chunk = item.data(C.Qt.UserRole)
        try:
            data = self._image_data(chunk)
            if not data: self.image_preview.setText('当前资料没有原图预览。'); return
            pix = G.QPixmap(); pix.loadFromData(base64.b64decode(data.split(',', 1)[1]))
            self.image_preview.setPixmap(pix.scaled(560, 190, C.Qt.KeepAspectRatio, C.Qt.SmoothTransformation))
        except Exception as exc: self.status.setText(f'无法预览：{exc}')

    def _image_data(self, chunk):
        if chunk.kind == 'image': return image_data(chunk.source_path)
        if chunk.page is not None and Path(chunk.source_path).suffix.lower() == '.pdf':
            return render_pdf_page(chunk.source_path, chunk.page)
        return None

    def select_for_context(self):
        self.selected_sources = [c for key, c in self._chunks.items() if key in self._checked]
        self.selected_images = []
        if self.send_images_check.isChecked():
            for chunk in self.selected_sources:
                data = self._image_data(chunk)
                if data and data not in self.selected_images: self.selected_images.append(data)
        return self.selected_sources

    def _accept_selection(self):
        try: self.select_for_context()
        except Exception as exc: self.status.setText(f'无法准备所选原图：{exc}'); return
        self.accept()

    def request_parameter_extraction(self):
        chunks = [c for key, c in self._chunks.items() if key in self._checked]
        if not chunks: self.status.setText('请先勾选需要提取参数的资料。'); return
        self.selected_sources = chunks
        self.selected_images = []
        self.parameter_extract_requested.emit(chunks)
        self.accept()

    def delete_selected_sources(self):
        for item in self.source_list.selectedItems():
            chunk = item.data(C.Qt.UserRole)
            self.store.delete(chunk.id, project_id=self.project_id)
            self._checked.discard(chunk.id); self._chunks.pop(chunk.id, None)
        self.refresh_sources()
        self.status.setText('已删除选中本地索引；原文件仍保留。')

    def refresh_memory(self):
        self.memory_list.clear()
        for key, value in self.store.get_memory(self.project_id).items():
            if key.startswith('_'): continue
            item = W.QListWidgetItem(f'{key}：{value}')
            item.setData(C.Qt.UserRole, (key, value)); self.memory_list.addItem(item)

    def _load_memory(self, item, previous=None):
        if item is None: return
        key, value = item.data(C.Qt.UserRole)
        self.memory_key.setText(key)
        self.memory_value.setPlainText(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))

    def save_memory(self):
        key = self.memory_key.text().strip()
        if not key or key.startswith('_') or not self.memory_value.toPlainText().strip():
            self.status.setText('请填写约束名称及内容；名称不能以下划线开头。'); return False
        self.store.put_memory(self.project_id, key, self.memory_value.toPlainText())
        self.refresh_memory(); self.status.setText('项目约束已保存到本机。'); return True

    def delete_memory(self):
        item = self.memory_list.currentItem()
        if item is None: self.status.setText('请先选择要删除的约束。'); return
        self.store.delete_memory(self.project_id, item.data(C.Qt.UserRole)[0])
        self.refresh_memory(); self.status.setText('已删除选中项目约束。')

    def add_candidate(self):
        try:
            raw = self.parameter_value.text().strip()
            value = float(raw) if raw else None
            self.store.add_parameter_candidate(dict(name=self.parameter_name.text().strip(), value=value,
                unit=self.parameter_unit.text().strip(), conditions=self.parameter_conditions.text().strip(),
                source_id=self.parameter_source.text().strip(), verification='人工录入，待核验', project_id=self.project_id))
        except (ValueError, TypeError):
            self.status.setText('候选未保存：请填写名称、单位、适用条件、来源ID；数值需为有限数字或留空表示未知。'); return False
        self.refresh_candidates(); self.status.setText('已保存待核验候选；材料参数库未改变。'); return True

    def refresh_candidates(self):
        records = [r for r in self.store.list_parameter_candidates() if r.get('project_id') == self.project_id]
        self.candidate_table.setRowCount(len(records))
        names = {'pending':'待核验', 'reviewed':'已审阅', 'rejected':'已拒绝'}
        for row, record in enumerate(records):
            values = [record['name'], '未知' if record['value'] is None else str(record['value']), record['unit'],
                record['conditions'], record['source_id'], names[record['status']], record['notes']]
            for col, value in enumerate(values):
                item = W.QTableWidgetItem(str(value)); item.setData(C.Qt.UserRole, record['id'])
                self.candidate_table.setItem(row, col, item)

    def _load_review_notes(self):
        row = self.candidate_table.currentRow()
        if row >= 0 and self.candidate_table.item(row, 6):
            self.review_notes.setPlainText(self.candidate_table.item(row, 6).text())

    def review_candidate(self, status):
        row = self.candidate_table.currentRow()
        if row < 0: self.status.setText('请先选择候选参数。'); return
        id = self.candidate_table.item(row, 0).data(C.Qt.UserRole)
        self.store.set_parameter_review(id, status, self.review_notes.toPlainText())
        self.refresh_candidates(); self.candidate_table.selectRow(row)
        self.status.setText('已更新候选审阅状态；材料参数库未改变。')
