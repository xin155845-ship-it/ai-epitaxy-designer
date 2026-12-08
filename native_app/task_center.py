"""Observe existing executors in one dock; never dispatch or adopt outputs here."""
from PySide6 import QtCore as C,QtWidgets as W

LABELS={'queued':'排队','running':'运行中','cancelling':'取消中','succeeded':'完成','completed':'完成','failed':'未完成','cancelled':'已取消','timed_out':'超时','stale':'旧快照'}


class TaskCenter(W.QDockWidget):
    def __init__(self,owner):
        super().__init__('任务中心 · 本机计算与AI实时进度',owner);self.owner=owner;self.setObjectName('unifiedTaskCenter');self.items={};self.cursors={};self.pending=set();self.external={}
        body=W.QWidget();layout=W.QVBoxLayout(body);layout.setContentsMargins(8,5,8,5);self.setWidget(body)
        self.table=W.QTreeWidget();self.table.setHeaderLabels(['任务','来源 / 模型','状态','最新进度']);self.table.setRootIsDecorated(False);self.table.setMinimumHeight(80)
        for col,width in [(0,200),(1,250),(2,90)]:self.table.setColumnWidth(col,width)
        layout.addWidget(self.table)
        row=W.QHBoxLayout();self.note=W.QLabel('就绪 · 后台任务不会打断当前编辑');self.note.setWordWrap(True);self.note.setMinimumWidth(0);row.addWidget(self.note,1)
        cancel=W.QPushButton('取消选中任务');cancel.clicked.connect(self.cancel);row.addWidget(cancel)
        live=W.QPushButton('打开AI实时窗口');live.clicked.connect(owner.ai_panel.show_run_monitor);row.addWidget(live);layout.addLayout(row)
        archive=W.QPushButton('只读旧快照…');archive.clicked.connect(self.archive_dialog);row.addWidget(archive)
        owner.tasks.state_changed.connect(self.local_changed);owner.tasks.progressed.connect(self.local_progress)
        owner.ai_panel.run_controller.changed.connect(self.enqueue)
        self.timer=C.QTimer(self);self.timer.setInterval(120);self.timer.timeout.connect(self.flush);self.timer.start()

    def row(self,kind,key,title,source):
        identity=(kind,key)
        if identity not in self.items:
            item=W.QTreeWidgetItem([title,source,'','']);item.setData(0,C.Qt.ItemDataRole.UserRole,identity);self.table.insertTopLevelItem(0,item);self.items[identity]=item
            while self.table.topLevelItemCount()>100:
                removed=self.table.takeTopLevelItem(100);self.items.pop(removed.data(0,C.Qt.ItemDataRole.UserRole),None)
        return self.items[identity]

    def local_changed(self,key,state):
        work=self.owner.tasks.jobs.get(key)
        if work is None:return
        source=work.snapshot.name if work.snapshot else work.context.document_session_id[:10]
        item=self.row('local',key,work.kind,source);item.setText(2,LABELS.get(state,state));item.setText(3,work.error or '本机数值计算')

    def local_progress(self,context,done,total):
        item=self.items.get(('local',context.task_id))
        if item:item.setText(3,f'{done} / {total}')

    def enqueue(self,key):self.pending.add(key)

    def flush(self):
        controller=self.owner.ai_panel.run_controller
        for key in tuple(self.pending):
            self.pending.discard(key)
            for event in controller.subscribe(key,self.cursors.get(key,0)):
                self.cursors[key]=event.seq;p=event.payload
                item=self.items.get(('ai',key))
                if item is None:item=self.row('ai',key,p.get('title','AI任务'),p.get('model',''))
                if event.kind=='terminal':item.setText(2,LABELS.get(p.get('status'),p.get('status','')))
                elif event.kind=='queued':item.setText(2,'排队')
                else:item.setText(2,'运行中')
                message=p.get('message') or p.get('text') or event.stage
                if message:item.setText(3,str(message).replace('\n',' ')[:180])
        active=sum(i.text(2) in ('排队','运行中','取消中') for i in self.items.values())
        self.note.setText(f'{active}个任务进行中 · 实时草稿尚待本地校验；未知费用不按0计算' if active else '任务记录保留 · 可继续编辑或打开实时窗口查看详情')

    def cancel(self):
        item=self.table.currentItem()
        if not item:return
        kind,key=item.data(0,C.Qt.ItemDataRole.UserRole)
        if kind=='external':
            cancel=self.external.get(key)
            if cancel:cancel();item.setText(2,'取消中')
        elif kind=='ai':self.owner.ai_panel.run_controller.cancel(key)
        else:self.owner.tasks.cancel(key)

    def observe_work(self,title,source,work):
        from uuid import uuid4
        key=uuid4().hex;item=self.row('external',key,title,source);item.setText(2,'运行中');self.external[key]=work.cancelled.set
        work.signals.progress.connect(lambda done,total:item.setText(3,f'{done} / {total}'))
        def finish(state):
            item.setText(2,LABELS.get(state,state));self.external.pop(key,None)
        work.signals.finished.connect(lambda *_:finish(getattr(work,'result_state','cancelled' if work.cancelled.is_set() else 'succeeded')))
        work.signals.failed.connect(lambda state,error:(finish(state),item.setText(3,error[:180])))

    def observe_manager(self,manager,label):
        def state(key,status):
            work=manager.jobs.get(key)
            if work is None:return
            item=self.row('external',key,label+' · '+work.kind,work.snapshot.name if work.snapshot else '')
            item.setText(2,LABELS.get(status,status));item.setText(3,work.error)
            if status in ('queued','running','cancelling'):self.external[key]=lambda:manager.cancel(key)
            else:self.external.pop(key,None)
        manager.state_changed.connect(state)
        manager.progressed.connect(lambda context,done,total:self.items[('external',context.task_id)].setText(3,f'{done} / {total}') if ('external',context.task_id) in self.items else None)

    def archive_dialog(self):
        import json
        from native_app.stale_archive import StaleOutputArchive
        store=StaleOutputArchive();rows=store.recent();dialog=W.QDialog(self);dialog.setWindowTitle('旧快照归档 · 只读，不可采用');dialog.resize(900,600)
        layout=W.QVBoxLayout(dialog);combo=W.QComboBox();layout.addWidget(combo);text=W.QPlainTextEdit();text.setReadOnly(True);layout.addWidget(text,1)
        for row in rows:combo.addItem(row['title']+' · '+row['created_at'][:19],row['id'])
        def show():
            if combo.currentData():text.setPlainText(json.dumps(store.read(combo.currentData()),ensure_ascii=False,indent=2))
            else:text.setPlainText('尚无旧快照；任务使用的输入变化后，合法输出将保留为只读记录。')
        combo.currentIndexChanged.connect(show);show();dialog.exec()
