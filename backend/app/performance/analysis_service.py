"""Always-available, snapshot-bound analysis; cloud refinement is optional."""
from dataclasses import dataclass
import json
import math

from backend.app.design.search import Cancelled
from .device_prediction import DeviceReport, Estimate, DEVICE_TYPES, INSTRUCTIONS


@dataclass(frozen=True)
class AnalysisResult:
    report: DeviceReport
    source: str = 'local'
    reason: str = ''
    cloud_text: str = ''
    diagnostic: dict | None = None


def finite(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def derived_metrics(snapshot, result=None):
    """Use full arrays before downsampling; never integrate sampled band curves."""
    layers = snapshot.get('layers') or snapshot.get('structure', {}).get('layers', [])
    widths = [row['thickness_nm'] for row in layers if finite(row.get('thickness_nm'))]
    dose = 0.
    for row in layers:
        nd, na = row.get('donors_cm3', 0), row.get('acceptors_cm3', 0)
        legacy = row.get('doping_cm3') or 0
        if row.get('doping_type') == 'n': nd += legacy
        if row.get('doping_type') == 'p': na += legacy
        if all(finite(x) for x in (nd, na, row.get('thickness_nm'))):
            dose += (nd-na)*row['thickness_nm']*1e-7
    interfaces = snapshot.get('interfaces', []) if 'structure' in snapshot else layers[:-1]
    derived = {'layer_count':len(layers), 'total_thickness_nm':sum(widths),
               'min_thickness_nm':min(widths) if widths else None,
               'max_thickness_nm':max(widths) if widths else None,
               'net_dopant_dose_cm2':dose,
               'interface_count':max(0,len(layers)-1),
               'interface_sheet_sum_cm2':sum(row.get('sheet_density_cm2',0) for row in interfaces if finite(row.get('sheet_density_cm2',0))),
               'graded_interface_count':sum(finite(row.get('grading_width_nm',0)) and row.get('grading_width_nm',0)>0 for row in interfaces)}
    result = result or {}
    for key in ('ec_ev','ev_ev','phi_v'):
        series=result.get(key)
        if series is None and key=='phi_v':series=(result.get('electrostatics') or {}).get('potential_v')
        values = [v for v in (series or []) if finite(v)]
        if values: derived[{'ec_ev':'ec_range_ev','ev_ev':'ev_range_ev','phi_v':'phi_range_v'}[key]] = [min(values),max(values)]
    ec, ev = result.get('ec_ev', []), result.get('ev_ev', [])
    if ec and len(ec)==len(ev) and all(finite(v) for v in ec+ev):
        gaps = [c-v for c,v in zip(ec,ev)]
        derived['gap_range_ev'] = [min(gaps),max(gaps)]
        derived['crossband_overlap'] = min(ec)<max(ev)
    return derived


def local_report(context, device_type='auto'):
    if context.get('kind')=='figure':
        data=context.get('region_data') or {};curves=data.get('curves') or [];metrics=[]
        for curve in curves[:12]:
            stats=curve.get('statistics',{}).get('y',{});unit=curve.get('y_unit','')
            metrics.append(Estimate(name=curve.get('name','曲线')[:4000],basis=f"引用数据的纵轴范围：{stats.get('min','未知')}～{stats.get('max','未知')}{unit}；原始{curve.get('original_point_count','未知')}点，有效{curve.get('valid_point_count','未知')}点。",assumptions=['对应所选图表引用的数据；测量、合成或仿真来源见发送快照，不推定存在外延结构']))
        if not metrics:metrics=[Estimate(name='图表数据',basis='当前没有可分析的已引用数值曲线',assumptions=[])]
        return DeviceReport(summary='本地仅整理当前图表引用的数据及单位；未上传主窗口中无关项目。',device_type='科学图表分析',metrics=metrics,
                            missing_inputs=['曲线对应的实验或模型条件以数据来源为准；不能从任意导入曲线推定器件结构'],next_steps=['核对曲线单位、数据来源和缺失值，再结合物理模型解释趋势。'])
    value = context.get('input') or {}
    simulation = context.get('simulation') or {}
    derived = context.get('derived') or derived_metrics(value, simulation)
    metrics = []
    def add(name, number=None, unit='', basis='', assumptions=None):
        metrics.append(Estimate(name=name, value=number if finite(number) else None, unit=unit,
                                basis=basis[:4000], assumptions=assumptions or ['仅对应当前输入快照；未实验校准']))
    add('层数', derived['layer_count'], '层', '当前完整层表计数')
    add('总厚度', derived['total_thickness_nm'], 'nm', '逐层输入厚度求和；不包含未显式建模的衬底')
    add('最薄层厚度', derived['min_thickness_nm'], 'nm', '完整层表的最小厚度；建议重点核验网格与界面渐变尺度')
    add('输入净掺杂面剂量', derived['net_dopant_dose_cm2'], 'cm⁻²', 'Σ（施主−受主）×层厚；nm换算为cm',
        ['这是输入杂质净剂量，不是自由载流子面密度；电离、补偿及屏蔽须由相应模型确认'])
    add('输入界面面电荷总和', derived['interface_sheet_sum_cm2'], 'cm⁻²',
        f"{derived['interface_count']}个内部界面；{derived['graded_interface_count']}个配置渐变。带符号求和不能代替逐界面分析。")
    materials = context.get('material_parameters') or value.get('materials', [])
    gaps = [row.get('parameters',row).get('gap_ev') for row in materials]
    gaps = [v for v in gaps if finite(v)]
    if gaps:
        add('输入材料最小带隙', min(gaps), 'eV', '已提供或当前版本材料参数表；不代表器件吸收边或跨带跃迁能量')
    for key,name,unit in (('ec_range_ev','导带边范围','eV'),('ev_range_ev','价带边范围','eV'),('phi_range_v','静电势范围','V')):
        if key in derived:
            lo,hi=derived[key]
            add(name,basis=f'完整有效结果数组范围：{lo:.6g}～{hi:.6g}{unit}；不重新求解物理模型')
    for key,name in (('electron_levels_ev','电子能级'),('hole_valence_levels_ev','空穴对应价带能级')):
        levels = [v for v in simulation.get(key,[]) if finite(v)]
        if levels: add(name,basis='已有求解器结果（eV）：'+ '、'.join(f'{v:.6g}' for v in levels[:16])+'；有限域本征态不自动等同真正束缚态')
    transition = simulation.get('transition') or {}
    energy = transition.get('energy_ev')
    if finite(energy) and energy>0 and not derived.get('crossband_overlap'):
        add('基态能量差的真空波长换算',1239.841984/energy,'nm','已有求解器基态能量差；λ=hc/ΔE',
            ['仅是当前单带模型的能量差换算，不是实际激射波长或探测截止波长；不含激子与多带耦合'])
    elif simulation:
        add('光谱与跨带跃迁',basis='未提供可用且适用的跨带跃迁；不从材料带隙或跨带重叠直接认定器件波长')
    diagnostics = simulation.get('diagnostics') or {}
    if simulation:
        convergence = diagnostics.get('numerically_converged')
        residual = diagnostics.get('relative_residual',simulation.get('relative_residual'))
        add('数值与模型适用性',basis=f"数值收敛标记：{convergence if convergence is not None else '未提供'}；相对残差：{residual if finite(residual) else '未提供'}；模型适用标记：{simulation.get('model_applicable', diagnostics.get('model_applicable','未提供'))}。数值收敛不代表器件性能已校准。")
    mode = value.get('electrostatics',{}).get('mode','固定电荷Poisson（无载流子反馈）' if context.get('kind')=='exploration' else '未提供')
    add('电荷与边界条件',basis=f'当前静电模式：{mode}。band_edges模式不计算掺杂电势；输入杂质剂量不等于自由载流子浓度。边界及完整材料参数见输入快照。')
    missing = ['迁移率、散射、缺陷/复合寿命与接触条件未由能带计算确定', '实验标定与模型适用性验证']
    steps = ['核对各层厚度、材料来源、温度和带阶；对最薄层与渐变界面加密网格并比较能级。',
             '需要掺杂引起的带弯曲时，使用明确的静电或自洽模型，并核对边界电势与界面电荷。']
    branches = {
        'laser':('增益、腔长/腔模、光学损耗、复合与注入条件；不能确定阈值电流', '先核验电子/空穴限域和波函数重叠，再给定腔参数计算增益与损耗。'),
        'detector':('吸收系数、器件面积、接触/偏压、载流子收集率及暗电流输运机制', '给定光谱和偏压后分别评估吸收、收集与暗电流；跨带重叠结构需多带模型。'),
        'hemt':('自由载流子面密度、迁移率、接触电阻和源漏输运；输入掺杂不是沟道面密度', '先求自洽电荷占据，再使用实测或明确假设的迁移率评估片电阻。'),
        'solar':('吸收光谱、复合、接触、照明光谱与面积；缺少Voc/Jsc及效率模型', '给定光照与复合参数后求光生输运和电流电压曲线，再评估转换效率。'),
    }
    if device_type in branches:
        extra,action=branches[device_type];missing.append(extra);steps.append(action)
    else:
        missing.append('器件用途、工作偏压及光学/输运目标尚未指定')
        steps.append('按目标选择激光/LED、探测器、HEMT或光伏类型，再补充对应光学/输运参数；不凭异质结名称自动确定用途。')
    if not simulation:
        missing.insert(0,'当前结构的有效能带、能级、波函数和收敛结果')
        steps.insert(0,'先计算当前结构能带，再刷新分析以合并有效结果。')
    warnings = [str(w)[:700] for w in simulation.get('warnings',[])[:4]]
    summary = f"本地确定性综合分析：{derived['layer_count']}层；"+('合并当前有效计算结果。' if simulation else '尚无有效仿真，仅作结构级分析。')
    summary += '未调用云端模型生成这些结论；不提供缺乏物理依据的效率、暗电流或阈值数值。'
    if warnings: summary += '\n'+'\n'.join(warnings)
    if context.get('result_warning'): summary += '\n'+context['result_warning']
    return DeviceReport(summary=summary, device_type=DEVICE_TYPES.get(device_type,DEVICE_TYPES['generic']),
                        metrics=metrics, missing_inputs=missing, next_steps=steps)


def _check_cancel(cancel):
    if cancel is not None and (cancel.is_set() if hasattr(cancel,'is_set') else cancel()):
        raise Cancelled()


def analyze(context, *, device_type='auto', user_request='', client=None, profile=None, cancel=None):
    """Transport failure never destroys local evidence; cancellation stays terminal."""
    _check_cancel(cancel)
    baseline = local_report(context,device_type)
    if client is None or profile is None: return AnalysisResult(baseline,reason='unconfigured')
    try:
        if profile.auth_kind!='none' and not client.key_getter(profile.id):
            return AnalysisResult(baseline,reason='unconfigured')
    except Exception:
        return AnalysisResult(baseline,reason='unconfigured')
    from .region_context import build_analysis_request
    from backend.app.ai.providers import AIClient
    from backend.app.ai.diagnostics import safe_diagnostic
    request=build_analysis_request(context,device_type,user_request)
    # A task-specific client leaves the saved provider and other AI tasks intact.
    analysis_client=client
    if isinstance(client,AIClient):
        analysis_client=AIClient(client.store,transport=client.transport,key_getter=client.key_getter,analysis_mode=True)
        analysis_client.event_callback=client.event_callback
    analysis_profile=profile.model_copy(update={'output_mode':'text'})
    try:
        response = analysis_client.generate(analysis_profile,request['system_prompt'],request['payload'],cancel=cancel)
        _check_cancel(cancel)
    except Cancelled: raise
    except Exception as error:
        _check_cancel(cancel)
        detail=safe_diagnostic(error);partial=getattr(error,'public_text','')
        return AnalysisResult(baseline,source='cloud_partial' if partial else 'local',reason=detail['error_code'],cloud_text=partial,diagnostic=detail)
    text = getattr(response,'text','').strip()
    data = getattr(response,'data',None)
    candidate = text
    if candidate.startswith('```'):
        candidate='\n'.join(candidate.splitlines()[1:])
        if candidate.rstrip().endswith('```'): candidate=candidate.rstrip()[:-3].strip()
    try:
        if data is None:
            data=json.loads(candidate,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        report = DeviceReport.model_validate(data)
        return AnalysisResult(report,source='cloud_structured')
    except (ValueError,TypeError):
        if len(text)>=12 and not candidate.startswith(('{','[','```')):
            return AnalysisResult(baseline,source='cloud_text',cloud_text=text[:100000],reason='unstructured_text')
        return AnalysisResult(baseline,reason='invalid_response',diagnostic={'error_code':'invalid_response','message':'服务返回了无法识别的结构化内容；请重试普通文本分析。','http_status':None})
