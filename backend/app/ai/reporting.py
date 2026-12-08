"""Local scientific reports and deterministic reproduction archives.

History accepts canonical dictionaries. Only audit metadata, typed operation fields
and validated Project snapshots are retained. No provider requests are replayed,
no source paths are read and no arbitrary connection configuration is exported.
"""
from __future__ import annotations
import io
import json
import re
import zipfile
from copy import deepcopy
from pathlib import Path
from xml.sax.saxutils import escape
from backend.app.schemas import Project, Layer, SimulationConfig, ElectrostaticConfig, InterfaceParameters
from backend.app.fingerprints import physics_key, result_matches, digest
from backend.app.results import require_predictive_result
from backend.app.exports import export_bundle, csv_text


def _json(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)


def _zip(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for name,value in sorted(files.items()):
            info=zipfile.ZipInfo(name,(1980,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,value.encode('utf-8') if isinstance(value,str) else value)
    return out.getvalue()


def _prepare(project,result,sources,explanation):
    p=Project.model_validate(project.model_dump() if isinstance(project,Project) else project)
    if result is not None:
        require_predictive_result(result)
        if not result_matches(p,result):raise ValueError('结果已过期或输入快照不匹配，拒绝正式报告')
        snapshot=Project.model_validate(result['input_snapshot'])
        if physics_key(snapshot)!=result['input_hash']:raise ValueError('结果输入快照哈希无效')
        if snapshot.electrostatics.mode=='equilibrium_sp' and (result.get('holes') or result.get('transition')):
            raise ValueError('当前SP仅支持电子；空穴或跃迁结果不能作为正式预测')
    manifests=[];ids=set()
    for source in sources:
        get=source.get if isinstance(source,dict) else lambda k: getattr(source,k,None)
        item={k:get(k) for k in ('id','title','page','digest')}
        if not isinstance(item['id'],str) or not item['id'] or item['id'] in ids:raise ValueError('来源ID缺失或重复')
        if not isinstance(item['title'],str) or not isinstance(item['digest'],str):raise ValueError('来源标题或digest无效')
        if item['page'] is not None and (type(item['page']) is not int or item['page']<1):raise ValueError('来源页码无效')
        ids.add(item['id']);manifests.append(item)
        if len(manifests)>1000:raise ValueError('来源数量超限')
    if not isinstance(explanation,str) or len(explanation)>200000:raise ValueError('AI解释过长或无效')
    references=re.findall(r'\[source:([^\]\n]+)\]',explanation)
    if set(references)-ids:raise ValueError('AI解释引用了未选择的来源source')
    return p,manifests


def _research(research,project):
    if research is None:return None
    from backend.app.ai.research_types import ResearchPlan, METRIC_UNITS
    if not isinstance(research,dict):raise ValueError('研究记录必须是本地结果字典')
    snap=Project.model_validate(research['input_snapshot'])
    if snap.id!=project.id or physics_key(snap)!=physics_key(project):raise ValueError('研究输入快照已过期')
    plan=ResearchPlan.model_validate(research['plan'])
    # Numerical evaluation records have a finite schema; never copy arbitrary context.
    allowed={'id','phase','values','status','verified','input_hash','score','objective_errors','error','diagnostics','measurement_residuals'}
    records=[]
    for entry in research.get('evaluations',[]):
        item={k:v for k,v in entry.items() if k in allowed and not isinstance(v,dict)}
        item['values']={k:v for k,v in entry.get('values',{}).items() if k in {v.key for v in plan.variables} and type(v) in (int,float)}
        item['metrics']={k:v for k,v in entry.get('metrics',{}).items() if k in METRIC_UNITS and type(v) in (int,float)}
        if entry.get('input_snapshot'):item['input_snapshot']=Project.model_validate(entry['input_snapshot']).model_dump(mode='json')
        if entry.get('project'):item['project']=Project.model_validate(entry['project']).model_dump(mode='json')
        if entry.get('result'):
            from backend.app.schemas import SimulationResult
            # Validate the full numerical envelope; preserve numerical precision.
            validation=deepcopy(entry['result'])
            validation['diagnostics'].pop('research_independent_checks',None)
            SimulationResult.model_validate(validation)
            item['result']=entry['result']
        records.append(item)
        if len(records)>128:raise ValueError('研究记录超限')
    summary_fields={'experimentally_calibrated','method','successful_screening_points','weighted_residual_sum_squares','observations','measurement_residuals','derivatives','derivative_method','interpretation','distributions','input_correlations','correlation_source','metrics','ranking'}
    summary={k:v for k,v in research.get('summary',{}).items() if k in summary_fields}
    final_id=(research.get('final_candidate') or {}).get('id')
    return {'input_snapshot':snap.model_dump(mode='json'),'plan':plan.model_dump(mode='json'),'status':str(research.get('status','unknown')),
            'solver_calls':research.get('solver_calls',0),'evaluations':records,'pareto_ids':[str(v) for v in research.get('pareto_ids',[])],
            'final_candidate':next((r for r in records if r['id']==final_id),None),'summary':summary,
            'warnings':[str(w) for w in research.get('warnings',[])],'experimentally_calibrated':False}


def _diagnostics_text(diagnostics):
    """Readable summary only; the archive retains every original diagnostic value."""
    labels={'boundary':'边界','domain':'计算区域','enumeration':'束缚态枚举','grid_electrons':'电子网格','grid_holes':'空穴网格','residual':'残差'}
    statuses={'passed':'通过','not_run':'未执行','failed':'未通过'}
    checks=[]
    for key,value in diagnostics.get('checks',{}).items():
        if isinstance(value,dict):
            status=value.get('status','未提供状态')
            checks.append(labels.get(key,key)+'：'+statuses.get(status,str(status)))
    flags=[]
    for key,label in [('model_applicable','模型适用'),('numerically_converged','数值收敛'),('experimentally_calibrated','实验校准')]:
        value=diagnostics.get(key)
        flags.append(label+'：'+('是' if value is True else '否' if value is False else '未提供'))
    return '；'.join(flags+checks)+'。完整诊断保存在复现包result.json中。'


def report_text(project,result=None,*,explanation='',sources=(),research=None)->str:
    p,manifest=_prepare(project,result,sources,explanation)
    lines=[p.name+' 科学计算报告','本报告记录输入结构、实际求解状态和适用范围；AI解释需独立核验。',
           '输入哈希：'+physics_key(p),'生长方向：层表顺序为+z；衬底：'+p.structure.substrate,
           f'总厚度：{sum(l.thickness_nm for l in p.structure.layers):.12g}nm',
           f'温度：{p.config.temperature_k:g}K；电势模式：{p.electrostatics.mode}',
           '模型范围：GaAs/AlGaAs，300K，(001)，Al≤0.35；未进行实验校准。','层序与参数']
    for i,l in enumerate(p.structure.layers,1):
        lines.append(f'{i} {l.id} {l.material} Al={l.al_fraction:g} 厚度{l.thickness_nm:g}nm；施主{l.donors_cm3:g}cm⁻³；受主{l.acceptors_cm3:g}cm⁻³；旧掺杂'+('未指定' if l.doping_cm3 is None else f'{l.doping_cm3:g}cm⁻³'))
    for interface in p.interfaces:
        lines.append(f'界面{interface.left_layer_id}→{interface.right_layer_id}：面密度{interface.sheet_density_cm2:g}cm⁻²；渐变FWHM{interface.grading_width_nm:g}nm')
    if result is None:lines.append('仅结构报告：未计算，不包含能级、跃迁或性能预测。')
    else:
        lines.extend(['计算方法与结果','模型：'+result['model'],'求解器：'+result['solver_version']+'；参数库：'+result['material_version'],
                      '能量参考：'+result['energy_reference'],'数值诊断：'+_diagnostics_text(result['diagnostics'])])
        for kind,label in [('electrons','电子'),('holes','重空穴近似')]:
            for state in result[kind]:lines.append(f'{label}：{state["index"]}，能量{state["energy_ev"]:.12g}eV；边界概率{state["boundary_probability"]:.12g}')
        if not result['holes']:lines.append('空穴结果不可用；不推断空穴能级。')
        t=result.get('transition')
        if t:lines.append(f'独立粒子跃迁：{t["energy_ev"]:.12g}eV；波长{t["wavelength_nm"]:.12g}nm；重叠{t["overlap"]:.12g}。不含激子，不等于发光效率或增益。')
        else:lines.append('跃迁结果不可用；不推断电子与重空穴跃迁。')
        lines.extend(['模型局限']+list(result['warnings']))
    if explanation:lines.extend(['AI解释 未经独立验证',explanation])
    if manifest:
        lines.append('已选择来源')
        lines.extend(f'[source:{s["id"]}] {s["title"]}；页码'+('未知' if s['page'] is None else str(s['page']))+'；SHA256：'+s['digest'] for s in manifest)
    record=_research(research,p)
    if record:
        from backend.app.ai.research_types import METRIC_UNITS
        lines.extend(['有限本地研究',f'状态：{record["status"]}；实际求解次数：{record["solver_calls"]}；预算：{record["plan"]["max_evaluations"]}',
                      '候选评价记录和输入保存于research.json；候选筛选不等于独立验证或实验校准。'])
        for entry in record['evaluations']:
            if entry.get('status')!='success':
                lines.append(f'评价{entry["id"]}：失败或取消，排除性能比较。')
                continue
            label='已独立验证' if entry.get('verified') else '未独立验证的筛选结果'
            values='；'.join(f'{key}={value:.12g}'+METRIC_UNITS[key] for key,value in entry['metrics'].items())
            lines.append(f'评价{entry["id"]}：{label}；'+values)
        lines.extend(record['warnings'])
    lines.append('复现依据保存的输入快照和已采纳操作；不会重放API调用。来源只导出清单，不读取或附带原文件。')
    return '\n\n'.join(lines)+'\n'


def _operations(operations):
    from backend.app.ai.proposals import _OPS
    typed=set(Layer.model_fields)|set(SimulationConfig.model_fields)|set(ElectrostaticConfig.model_fields)|set(InterfaceParameters.model_fields)
    out=[]
    for op in operations[:200]:
        if not isinstance(op,dict) or op.get('op') not in _OPS:continue
        # Retain old flat audit values as well as the canonical compiler envelope.
        fields=_OPS[op['op']]|{'op','id','thickness_nm'}
        item={k:v for k,v in op.items() if k in fields and not isinstance(v,(dict,list))}
        if isinstance(op.get('changes'),dict):
            item['changes']={k:v for k,v in op['changes'].items() if k in typed and not isinstance(v,(dict,list))}
            for k in ('left_boundary','right_boundary'):
                if isinstance(op['changes'].get(k),dict):item['changes'][k]={f:v for f,v in op['changes'][k].items() if f in ('kind','value')}
        if isinstance(op.get('layer_ids'),list):item['layer_ids']=[s for s in op['layer_ids'] if isinstance(s,str)]
        for key in ('layer','layers'):
            if isinstance(op.get(key),dict if key=='layer' else list):
                values=[op[key]] if key=='layer' else op[key]
                values=[v for v in values if isinstance(v,dict)]
                clean=[{k:v for k,v in l.items() if k in Layer.model_fields and not isinstance(v,(dict,list))} for l in values]
                item[key]=clean[0] if key=='layer' else clean
        out.append(item)
    return out


def _history(history):
    safe=[]
    fields={'event','time','timestamp','task','task_id','provider_id','model','profile_name','input_hash','base_snapshot_key','candidate_key','session_id','title','status'}
    for record in list(history)[:1000]:
        if not isinstance(record,dict):continue
        item={k:v for k,v in record.items() if k in fields and isinstance(v,(str,int,float,bool))}
        if record.get('input_snapshot') is not None:item['input_snapshot']=Project.model_validate(record['input_snapshot']).model_dump(mode='json')
        ops=record.get('operations',record.get('payload',{}).get('operations',[]))
        item['operations']=_operations(ops)
        safe.append(item)
    return safe


_W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def _run(text,size=28,bold=False):
    parts=[]
    for fragment in re.split(r'([＞＜≥≤＝＋×±><=+])',str(text)):
        if not fragment:continue
        symbol=fragment in '＞＜≥≤＝＋×±><=+'
        east='宋体' if symbol else '仿宋_GB2312'
        latin='宋体' if symbol else 'Times New Roman'
        parts.append(f'<w:r><w:rPr><w:rFonts w:ascii="{latin}" w:hAnsi="{latin}" w:eastAsia="{east}" w:cs="{latin}"/><w:color w:val="000000"/><w:sz w:val="{size}"/>'+('<w:b/>' if bold else '')+'</w:rPr><w:t xml:space="preserve">'+escape(fragment)+'</w:t></w:r>')
    return ''.join(parts)


def _paragraph(text,size=28,center=False,bold=False,style=None):
    text=re.sub(r'(?<![0-9a-fA-F])([0-9a-fA-F]{64})(?![0-9a-fA-F])',lambda m:'\u200b'.join(m[0][i:i+16] for i in range(0,64,16)),str(text))
    prop='<w:autoSpaceDE w:val="0"/><w:autoSpaceDN w:val="0"/>'+('<w:pStyle w:val="'+style+'"/>' if style else '')+f'<w:jc w:val="{"center" if center else "both"}"/><w:spacing w:before="0" w:after="0" w:line="560" w:lineRule="exact"/>'
    if not center:prop+='<w:ind w:firstLineChars="200"/>'
    return '<w:p><w:pPr>'+prop+'</w:pPr>'+_run(text,size,bold)+'</w:p>'


def _docx(project,text):
    body=_paragraph(project.name+' 科学计算报告',36,True,True,'Title')
    for line in text.split('\n\n')[1:]:
        for part in line.splitlines():
            heading=part in {'层序与参数','计算方法与结果','模型局限','已选择来源','有限本地研究','AI解释 未经独立验证'}
            if part.startswith('输入哈希：'):
                value=part.split('：',1)[1]
                body+=_paragraph('输入哈希：').replace('<w:pPr>','<w:pPr><w:keepNext/>')
                for start in range(0,len(value),32):body+=_paragraph(value[start:start+32])
            elif heading:
                body+=_paragraph(part).replace('<w:pPr>','<w:pPr><w:keepNext/>')
            else:
                parts=part.split('；') if part.startswith(('电子：','重空穴近似：')) else [part]
                for item in parts:body+=_paragraph(item)
    caption_properties='<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="仿宋_GB2312"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr>'
    field='<w:r>'+caption_properties+'<w:fldChar w:fldCharType="begin"/></w:r><w:r>'+caption_properties+'<w:instrText xml:space="preserve"> SEQ 表 \\* ARABIC \\* CHARFORMAT </w:instrText></w:r><w:r>'+caption_properties+'<w:fldChar w:fldCharType="separate"/></w:r>'+_run('1',24)+'<w:r>'+caption_properties+'<w:fldChar w:fldCharType="end"/></w:r>'
    body+='<w:p><w:pPr><w:keepNext/><w:autoSpaceDE w:val="0"/><w:autoSpaceDN w:val="0"/><w:jc w:val="center"/><w:spacing w:before="0" w:after="0"/>'+caption_properties+'</w:pPr>'+_run('表',24)+field+_run(' 输入层表',24)+'</w:p>'
    edges=''.join(f'<w:{edge} w:val="single" w:sz="4" w:color="000000"/>' for edge in ('top','left','bottom','right','insideH','insideV'))
    body+='<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:jc w:val="center"/><w:tblBorders>'+edges+'</w:tblBorders></w:tblPr><w:tblGrid>'+''.join('<w:gridCol w:w="1661"/>' for _ in range(5))+'</w:tblGrid>'
    rows=[['序号','材料','Al组分','厚度（nm）','施主（cm⁻³）']]+[[i,l.material,l.al_fraction,l.thickness_nm,l.donors_cm3] for i,l in enumerate(project.structure.layers,1)]
    for i,row in enumerate(rows):
        body+='<w:tr>'+('<w:trPr><w:tblHeader/></w:trPr>' if i==0 else '')
        for value in row:body+='<w:tc><w:tcPr><w:tcW w:w="1000" w:type="pct"/><w:vAlign w:val="center"/></w:tcPr><w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'+_run(value,24,i==0)+'</w:p></w:tc>'
        body+='</w:tr>'
    body+='</w:tbl><w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" w:header="850" w:footer="992" w:gutter="0"/></w:sectPr>'
    document=f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{_W}"><w:body>{body}</w:body></w:document>'
    return _zip({'[Content_Types].xml':'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
       '_rels/.rels':'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
       'word/_rels/document.xml.rels':'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
       'word/styles.xml':f'<w:styles xmlns:w="{_W}"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="仿宋_GB2312"/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/></w:style></w:styles>',
       'word/document.xml':document})


def export_report(project,result=None,*,explanation='',sources=(),history=(),research=None)->bytes:
    sources=tuple(sources)
    p,manifest=_prepare(project,result,sources,explanation)
    text=report_text(p,result,explanation=explanation,sources=sources,research=research)
    files={}
    if result is not None:
        with zipfile.ZipFile(io.BytesIO(export_bundle(result))) as z:files={n:z.read(n) for n in z.namelist()}
        # Original numerical snapshot is retained separately when descriptive metadata differs.
        files['result-input.json']=_json(result['input_snapshot'])
    else:
        rows=[['order','id','material','Al_fraction_III_sublattice','thickness_nm','donors_cm-3','acceptors_cm-3']]
        rows.extend([i,l.id,l.material,l.al_fraction,l.thickness_nm,l.donors_cm3,l.acceptors_cm3] for i,l in enumerate(p.structure.layers,1))
        files['layers.csv']=csv_text(rows)
    files.update({'project.json':_json(p.model_dump(mode='json')),'report.txt':text,'report.docx':_docx(p,text),'sources.json':_json(manifest),'history.json':_json(_history(history)),
                  'reproducibility.json':_json({'input_hash':physics_key(p),'project_sha256':digest(p.model_dump(mode='json')),'result_sha256':digest(result) if result is not None else None,'solver_version':result['solver_version'] if result else None,'material_version':result['material_version'] if result else None,'api_replay':False,'source_files_included':False,'format_version':1})})
    record=_research(research,p)
    if record is not None:files['research.json']=_json(record)
    return _zip(files)


def write_report_docx(path,project,result=None,*,explanation='',sources=(),research=None):
    sources=tuple(sources);p,_=_prepare(project,result,sources,explanation)
    Path(path).write_bytes(_docx(p,report_text(p,result,explanation=explanation,sources=sources,research=research)))
