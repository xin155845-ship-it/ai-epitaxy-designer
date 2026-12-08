"""Deterministic structure recipes and unit-aware table import."""
import csv
import io
import math
import re
from backend.app.schemas import Layer, TemplateParameters

def _payload(title,layers,substrate):
    return dict(title=title,summary='生长顺序为+z；仅生成层结构与仿真输入，不含生长工艺。',operations=[dict(op='create_structure',layers=layers,substrate=substrate)],questions=[],assumptions=['材料参数沿用本机已验证GaAs/AlGaAs300K参数集；没有新增或拟合材料常数。'],sources=[])

def build_recipe(project,kind,parameters):
    """Produce an untrusted proposal, which must still pass compile_proposal."""
    if not isinstance(parameters,dict):raise ValueError('模板参数必须为对象')
    aliases={'single':'single_well','double':'double_well','multiple':'multiple_well','period':'period_block'}
    kind=aliases.get(kind,kind)
    if kind=='period_block':
        if set(parameters)-{'layers','count'}:raise ValueError('未知重复模板参数')
        count=parameters.get('count'); block=parameters.get('layers')
        if type(count) is not int or count<1 or not isinstance(block,list) or not block or len(block)*count>81:raise ValueError('重复结构应为1至81层')
        layers=[]
        for _ in range(count):
            for value in block:
                if not isinstance(value,dict) or {'id','locked'}&value.keys():raise ValueError('重复模板不能携带ID或锁定字段')
                layer=Layer.model_validate(value)
                layers.append({k:v for k,v in layer.model_dump().items() if k not in ('id','locked')})
        return _payload('周期块结构草案',layers,project.structure.substrate)
    if kind not in ('single_well','double_well','multiple_well'):raise ValueError('未知结构模板')
    if set(parameters)-set(TemplateParameters.model_fields):raise ValueError('未知量子阱参数')
    values=dict(parameters)
    count={'single_well':1,'double_well':2}.get(kind)
    if count is not None:
        if 'well_count' in values and values['well_count']!=count:raise ValueError('阱数与模板不一致')
        values['well_count']=count
    elif 'well_count' not in values:raise ValueError('多阱结构必须明确阱数')
    p=TemplateParameters.model_validate(values)
    def barrier(thickness):return dict(material='AlGaAs',al_fraction=p.al_fraction,thickness_nm=thickness,source='ai')
    layers=[barrier(p.outer_barrier_nm)]
    for i in range(p.well_count):
        layers.append(dict(material='GaAs',al_fraction=0,thickness_nm=p.width_nm,source='ai'))
        layers.append(barrier(p.outer_barrier_nm if i==p.well_count-1 else p.inner_barrier_nm))
    result=_payload(f'{p.well_count}量子阱结构草案',layers,project.structure.substrate)
    omitted=set(TemplateParameters.model_fields)-parameters.keys()-({'well_count'} if count else set())
    if omitted:result['assumptions'].append('未指定参数使用明确模板默认值：'+ '，'.join(f'{k}={getattr(p,k)}' for k in sorted(omitted)))
    return result

_UNIT={'nm':1,'å':.1,'a':.1,'angstrom':.1,'μm':1000,'µm':1000,'um':1000,'埃':.1,'纳米':1,'微米':1000}
_NUMBER=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'

def _number(text):
    if not re.fullmatch(_NUMBER,text.strip()):raise ValueError('需要有限数字')
    value=float(text)
    if not math.isfinite(value):raise ValueError('需要有限数字')
    return value

def _header(value):
    value=value.strip().lower().replace('（','(').replace('）',')').replace('³','3').replace('⁻','-').replace(' ','').replace('_','')
    base=re.split(r'[([]',value)[0]
    aliases={'material':'material','材料':'material','材料名称':'material','thickness':'thickness_nm','厚度':'thickness_nm','thicknessnm':'thickness_nm','al':'al_fraction','x':'al_fraction','al组分':'al_fraction','组分':'al_fraction','alfraction':'al_fraction','铝组分':'al_fraction','donors':'donors_cm3','donorscm3':'donors_cm3','施主':'donors_cm3','施主浓度':'donors_cm3','acceptors':'acceptors_cm3','acceptorscm3':'acceptors_cm3','受主':'acceptors_cm3','受主浓度':'acceptors_cm3','doping':'doping_cm3','dopingcm3':'doping_cm3','掺杂浓度':'doping_cm3','dopingtype':'doping_type','掺杂类型':'doping_type','notes':'notes','备注':'notes'}
    if base not in aliases:raise ValueError(f'无法识别表头：{value}')
    field=aliases[base];unit=None
    if field=='thickness_nm':
        match=re.search(r'[([]([^()\[\]]+)[)\]]',value)
        if match:
            unit=match[1]
            if unit not in _UNIT:raise ValueError('厚度单位仅支持nm、Å、um/μm')
        elif base=='thicknessnm':unit='nm'
    if field in ('donors_cm3','acceptors_cm3','doping_cm3'):
        match=re.search(r'[([]([^()\[\]]+)[)\]]',value)
        if match and match[1] not in ('cm-3','cm^-3','1/cm3','cm3'):raise ValueError('体掺杂单位必须为cm⁻³')
        if not match and not base.endswith('cm3'):raise ValueError('掺杂列必须明确cm⁻³单位')
    return field,unit

def parse_layer_table(text,order='growth'):
    """Read explicitly unit-labelled pasted Excel/CSV/TSV rows; never infer units."""
    if order not in ('growth','surface'):raise ValueError('顺序必须为growth或surface')
    if not isinstance(text,str) or len(text)>100_000:raise ValueError('表格过大或无效')
    lines=[line.strip() for line in text.lstrip('\ufeff').splitlines() if line.strip()]
    if len(lines)<2 or len(lines)>82:raise ValueError('表格需要标题与1至81层')
    if '\t' in lines[0]:rows=list(csv.reader(lines,delimiter='\t'))
    elif ',' in lines[0]:rows=list(csv.reader(lines))
    else:rows=[re.split(r'\s+',line) for line in lines]
    if len(rows[0])>12:raise ValueError('表格列数超过限制')
    headers=[_header(v) for v in rows[0]]
    if len({h[0] for h in headers})!=len(headers):raise ValueError('表格列重复')
    if not {'material','thickness_nm'}<={h[0] for h in headers}:raise ValueError('表格必须含材料与厚度列')
    result=[]
    for row in rows[1:]:
        if len(row)!=len(headers):raise ValueError('表格行列不一致')
        layer={}
        for (field,unit),value in zip(headers,row):
            value=value.strip()
            if not value:continue
            if field=='thickness_nm':
                match=re.fullmatch(r'('+_NUMBER+r')\s*([A-Za-zÅåμµ\u4e00-\u9fff]+)?',value)
                if not match:raise ValueError('厚度数字或单位无效')
                actual=(match[2] or unit or '').lower()
                if actual not in _UNIT:raise ValueError('每层厚度必须明确nm、Å或um/μm单位')
                layer[field]=_number(match[1])*_UNIT[actual]
            elif field in ('al_fraction','donors_cm3','acceptors_cm3','doping_cm3'):layer[field]=_number(value)
            else:layer[field]=value
        material=layer.get('material','')
        alloy=re.fullmatch(r'Al('+_NUMBER+r')Ga('+_NUMBER+r')As',material,re.I)
        if alloy:
            x,y=map(float,alloy.groups())
            if abs(x+y-1)>1e-8:raise ValueError('Al/Ga组分总和必须为1')
            if 'al_fraction' in layer and abs(layer['al_fraction']-x)>1e-8:raise ValueError('材料式与Al组分列冲突')
            layer.update(material='AlGaAs',al_fraction=x)
        elif material.lower()=='gaas':layer['material']='GaAs'
        elif material.lower()=='algaas':
            layer['material']='AlGaAs'
            if 'al_fraction' not in layer:raise ValueError('AlGaAs必须明确Al组分')
        if layer.get('material') not in ('GaAs','AlGaAs'):raise ValueError('材料没有已验证参数')
        if 'thickness_nm' not in layer:raise ValueError('缺少层厚')
        checked=Layer.model_validate(layer)
        if (checked.doping_cm3 or 0)>0 and checked.doping_type=='none':raise ValueError('掺杂浓度需明确n/p类型')
        result.append(dict(layer,source='ai'))
    if order=='surface':result.reverse()
    return result

def parse_recipe(text,project):
    """Narrow offline shorthand, deliberately not a general language model."""
    if not isinstance(text,str) or len(text)>8000:raise ValueError('模板文本无效')
    # Only explicit labelled values are accepted; absent labels remain questions to the user.
    patterns={'well_count':r'(\d+)\s*(?:个)?(?:GaAs)?(?:量子)?阱', 'width_nm':r'(?:阱宽|井宽)\s*[:：=]?\s*('+_NUMBER+r')\s*nm', 'inner_barrier_nm':r'(?:内势垒|内垒)\s*[:：=]?\s*('+_NUMBER+r')\s*nm', 'outer_barrier_nm':r'(?:外势垒|外垒)\s*[:：=]?\s*('+_NUMBER+r')\s*nm', 'al_fraction':r'(?:Al组分|铝组分|x)\s*[:：=]\s*('+_NUMBER+r')'}
    found={key:re.search(pattern,text,re.I) for key,pattern in patterns.items()}
    if not all(found.values()):raise ValueError('离线模板需明确阱数、阱宽nm、内垒nm、外垒nm与Al组分；其他自然语言请连接AI')
    values={k:(int(v[1]) if k=='well_count' else float(v[1])) for k,v in found.items()}
    return build_recipe(project,'multiple_well',values)
