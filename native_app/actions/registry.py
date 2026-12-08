ORDINARY_ONLY={'search_dialog','electrostatics_dialog','doping_dialog','interfaces_dialog','compare_dialog','performance_dialog','structure_svg','import_sketch','history_dialog','export_diagnostic','sources_dialog','research_dialog','batch_dialog','band_dialog','export_report'}


def register(action,callback):
    key=getattr(callback,'__name__','')
    action.setProperty('normal_only',key in ORDINARY_ONLY)
    action.setProperty('capability',key)
    action.setToolTip(action.text().replace('&',''))


def refresh(window,generic):
    from PySide6.QtGui import QAction
    for action in window.findChildren(QAction):
        if action.property('normal_only'):
            action.setEnabled(not generic)
            action.setToolTip('当前通用结构暂不支持此工具；请切换GaAs/AlGaAs项目。' if generic else action.text().replace('&',''))
