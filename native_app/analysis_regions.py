"""Resolve only registered Qt regions and bind analysis to their own data source."""
from dataclasses import dataclass
from uuid import uuid4
from PySide6 import QtCore as C, QtWidgets as W
from shiboken6 import isValid


LABELS={'project':'当前项目综合分析','structure':'外延结构与材料参数','bands':'能带图',
        'states':'量子态与计算结果','potential':'电势','field':'电场','charge':'电荷与载流子',
        'convergence':'自洽收敛过程','sweep':'参数扫描图集','figure':'科学绘图'}


@dataclass(frozen=True)
class AnalysisTarget:
    region: str
    label: str
    window: object
    provider: object


class AnalysisRegions:
    def __init__(self,owner):
        self.owner=owner;self.windows={};self.widgets={}

    def register_window(self,window,factory,default='project'):
        self.windows[window]=(factory,default)

    def register(self,widget,region):
        self.widgets[widget]=region

    def resolve(self,point,exclude=None):
        # Qt only returns widgets in this process. Transparent hit-testing skips the
        # floating tool itself without screenshots, global hooks or other apps.
        transparent=exclude.testAttribute(C.Qt.WidgetAttribute.WA_TransparentForMouseEvents) if exclude else False
        if exclude:exclude.setAttribute(C.Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
        try:widget=W.QApplication.widgetAt(point)
        finally:
            if exclude:exclude.setAttribute(C.Qt.WidgetAttribute.WA_TransparentForMouseEvents,transparent)
        if exclude is not None and exclude.isVisible() and (widget is None or widget is exclude):
            # On native Windows a transparent Tool HWND can still obscure Qt's
            # widgetAt result. Hide just that HWND for a synchronous second hit;
            # do not pump events or guess from geometry (another app may cover it).
            grabbed=W.QWidget.mouseGrabber() is exclude
            exclude.hide()
            try:widget=W.QApplication.widgetAt(point)
            finally:
                exclude.show()
                if grabbed:exclude.grabMouse()
        if widget is None:return None
        window=widget.window()
        if window not in self.windows:return None
        factory,region=self.windows[window]
        while widget is not None:
            if widget in self.widgets:region=self.widgets[widget];break
            if widget is window:break
            widget=widget.parentWidget()
        return AnalysisTarget(region,LABELS[region],window,factory(region))


def _alive(window):
    if not isValid(window) or getattr(window,'_analysis_closed',False) or getattr(window,'_plots_closed',False):
        raise ValueError('分析来源窗口已关闭，请重新选择区域。')


def snapshot_materials(snapshot):
    """Return detached local evidence from this snapshot only, tolerating damaged optional records."""
    from backend.app.physics.exploration import ExplorationMaterial
    records = snapshot.get('materials') if isinstance(snapshot, dict) else None
    if not isinstance(records, list):
        return []
    result = []
    for record in records:
        try:
            material = ExplorationMaterial.model_validate(record)
        except ValueError:
            continue
        result.append(material.model_dump(mode='json'))
    return result


def workspace_revision(owner):
    """Cheap UI revision hint. Submission and export still verify the full source."""
    _alive(owner)
    page = owner.active_exploration()
    if page is not None:
        return (page.workspace_id, id(page.document.value), id(page.result))
    return (owner.doc.session_id, id(owner.doc.project), owner.doc.project.revision,
            id(owner.doc.result), id(owner.last_diagnostic), id(getattr(owner,'scan_result',None)))


def main_context_provider(owner,region):
    from native_app.workspace_context import active_context
    page=owner.active_exploration()
    identity=page.workspace_id if page else owner.doc.session_id
    def provide():
        _alive(owner)
        from backend.app.performance.device_prediction import context_payload
        from backend.app.performance.region_context import build_region_context
        context=active_context(owner)
        if context.identity!=identity:raise ValueError('当前项目已切换，请回到原项目或重新选择分析区域。')
        table=owner.active_exploration().layer_table if context.kind=='exploration' else owner.layers
        selected=sorted({index.row() for index in table.selectedIndexes()})
        result=context.result;diagnostic=False;sweep=None
        if context.kind=='project':
            if region in ('potential','field','charge','convergence') and owner.last_diagnostic and owner.diagnostic_context and owner.diagnostic_context.matches(context.value,identity):
                result=owner.last_diagnostic;diagnostic=True
            if region=='sweep':
                from backend.app.schemas import Project
                from backend.app.fingerprints import design_key
                sweep=getattr(owner,'scan_result',None)
                if sweep and design_key(Project.model_validate(sweep['input_snapshot']))!=design_key(context.value):
                    raise ValueError('扫描对应的结构或目标已改变，请重新扫描。')
                if sweep is None:
                    sweep={'kind':context.kind,'input_snapshot':context.value.model_dump(mode='json'),
                           'options':{},'frames':[],'cancelled':False,'truncated':False,
                           'warnings':['尚无已完成扫描或已保存扫描设置；仅提供当前源结构，没有扫描点或结果。']}
        base=context_payload(context.kind,context.identity,context.value,result)
        if diagnostic:
            base['result_is_diagnostic']=True
            base['result_warning']='当前显示为未收敛诊断结果，不是有效性能预测。'
        return build_region_context(base,region,result=result,selected_layers=selected,sweep=sweep)
    def revision():
        page = owner.active_exploration()
        table = page.layer_table if page is not None else owner.layers
        return workspace_revision(owner), tuple(sorted({index.row() for index in table.selectedIndexes()}))
    provide.revision = revision
    def local_materials():
        current = owner.active_exploration()
        if current is None or current.workspace_id != identity:
            return []
        return [material.model_dump(mode="json") for material in current.read_value().materials]
    provide.local_materials = local_materials
    return provide


def sweep_context_provider(window,region='sweep'):
    if not hasattr(window,'_analysis_identity'):window._analysis_identity=uuid4().hex
    def provide():
        _alive(window)
        from backend.app.performance.device_prediction import context_payload
        from backend.app.performance.region_context import build_region_context
        from backend.app.schemas import Project
        from backend.app.physics.exploration import ExplorationInput
        bundle=window.bundle
        if bundle:
            kind=bundle['kind'];model=Project if kind=='project' else ExplorationInput
            value=model.model_validate(bundle['input_snapshot']);result=None
            selected=window.slider.value()
            frames=bundle['frames']
            if 0 <= selected < len(frames) and not frames[selected].get('result'):
                # Failed cases may lack a valid solver snapshot. Keep their
                # recorded coordinate/status/error while avoiding unverified data.
                try:
                    model.model_validate(frames[selected].get('input_snapshot'))
                except ValueError:
                    from backend.app.ai.upload_fields import public_upload_value
                    public=public_upload_value(frames[selected].get('input_snapshot'))
                    try:
                        snapshot=model.model_validate(public).model_dump(mode='json')
                    except ValueError:
                        snapshot={}
                    frames=frames.copy()
                    frames[selected]=dict(frames[selected],input_snapshot=snapshot)
                    bundle=dict(bundle,frames=frames,warnings=[*(bundle.get('warnings') or []),
                        '当前失败帧的部分或全部输入记录未通过校验，已从分析快照中省略。'])
        else:
            kind=window.context.kind;value=window.context.value;result=None
            from backend.app.fingerprints import digest
            try:options=window.options().model_dump(mode='json')
            except (ValueError,TypeError) as error:
                raise ValueError('请先修正扫描设置：'+str(error)) from error
            snapshot=value.model_dump(mode='json')
            bundle={'format':'epitaxy-band-sweep-1','kind':kind,'input_snapshot':snapshot,
                    'source_hash':digest(snapshot),'options':options,'frames':[],
                    'cancelled':False,'truncated':False,
                    'warnings':['尚未开始扫描；以下为源结构与扫描设置，没有已计算扫描点或结果。']}
        base=context_payload(kind,window._analysis_identity,value,result)
        return build_region_context(base,'sweep',result=result,sweep=bundle,frame_index=window.slider.value())
    def revision():
        _alive(window)
        if not window.bundle:
            return (id(window.context.value), window.options().model_dump(mode='json'), len(window.frames))
        return (id(window.bundle), len(window.frames), window.slider.value(), getattr(window,'frame_revision',0))
    provide.revision = revision
    def local_materials():
        if window.bundle is not None:
            frames = window.bundle['frames']
            selected = window.slider.value()
            if 0 <= selected < len(frames):
                return snapshot_materials(frames[selected].get('input_snapshot'))
            return snapshot_materials(window.bundle['input_snapshot'])
        return [material.model_dump(mode='json') for material in getattr(window.context.value,'materials',[])]
    provide.local_materials = local_materials
    return provide


def figure_context_provider(window,region='figure'):
    if not hasattr(window,'_analysis_identity'):window._analysis_identity=uuid4().hex
    def provide():
        _alive(window)
        from backend.app.performance.region_context import build_region_context
        base={'kind':'figure','workspace_id':window._analysis_identity,'input':{},'simulation':None,'material_parameters':[],'derived':{}}
        spec=window.spec.model_dump(mode='json') if window.spec else None
        assets=[asset.model_dump(mode='json') for asset in window.assets.values()]
        return build_region_context(base,'figure',figure={'spec':spec,'assets':assets})
    def revision():
        _alive(window)
        return (id(window.spec), tuple((key, id(asset)) for key, asset in window.assets.items()))
    provide.revision = revision
    return provide


def register_main(controller,window):
    regions=controller.regions
    regions.register_window(window,lambda region:main_context_provider(window,region))
    regions.register(window.layers.parentWidget(),'structure')
    for name,region in [('layers','structure'),('settings_scroll','structure'),('plot','bands'),('levels','states'),
                        ('potential_plot','potential'),('field_plot','field'),('charge_plot','charge'),
                        ('convergence_page','convergence'),('scan_plot','sweep')]:
        regions.register(getattr(window,name),region)


def register_exploration(controller,page):
    controller.regions.register(page.layer_table.parentWidget(),'structure')
    for name,region in [('layer_table','structure'),('material_table','structure'),('tabs','structure'),('plot','bands'),('summary','states')]:
        controller.regions.register(getattr(page,name),region)


def register_sweep(controller,window):
    controller.regions.register_window(window,lambda region:sweep_context_provider(window,region),'sweep')


def register_figure(controller,window):
    controller.regions.register_window(window,lambda region:figure_context_provider(window,region),'figure')
