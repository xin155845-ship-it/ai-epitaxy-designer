"""Explicit energy/coordinate alignment; source arrays are never modified."""
from dataclasses import dataclass
import csv,io,json,zipfile
import numpy as np
from backend.app.band_data import band_curve
from backend.app.exports import export_bundle

@dataclass(frozen=True)
class ComparisonEntry:
    project_id: str
    version: int
    result_key: str
    label: str
    result: dict | None

def compare_results(entries,reference_mode='material',coordinate_mode='growth'):
    from backend.app.results import require_predictive_result
    if not 1<=len(entries)<=4:raise ValueError('同时比较1—4个结果')
    if reference_mode not in ('material','absolute') or coordinate_mode not in ('growth','active_interface'):raise ValueError('未知配准方式')
    report={'reference_mode':reference_mode,'coordinate_mode':coordinate_mode,'entries':[],'curves':[],'differences':[],'warnings':[],'layer_differences':[]}
    first=None;first_electrostatic=None;first_curve=None
    for entry in entries:
        r=entry.result
        if r is None:raise ValueError(entry.label+'没有对应历史计算结果，请先独立计算并保存')
        require_predictive_result(r)
        p=r['input_snapshot'];shift=p['config']['energy_shift_ev'] if reference_mode=='material' else 0.
        origin=p['structure']['layers'][0]['thickness_nm'] if coordinate_mode=='active_interface' else 0.
        meta={'label':entry.label,'project_id':entry.project_id,'version':entry.version,'result_key':entry.result_key,'energy_shift_removed_ev':shift,'original_energy_shift_ev':p['config']['energy_shift_ev'],'coordinate_shift_nm':origin,'solver_version':r['solver_version'],'material_version':r['material_version'],'grid_scheme':r.get('grid_scheme','legacy_uniform'),'diagnostics':r['diagnostics']}
        electrostatic=r.get('electrostatics') or {}
        meta.update(electrostatic_mode=electrostatic.get('mode','band_edges'),electrostatic_conditions=p.get('electrostatics'),interfaces=p.get('interfaces',[]))
        report['entries'].append(meta);z,ec=band_curve(r,'ec_ev');_,ev=band_curve(r,'ev_ev')
        report['curves'].append({'label':entry.label,'z_nm':(z-origin).tolist(),'ec_ev':(ec-shift).tolist(),'ev_ev':(ev-shift).tolist()})
        e=r['electrons'][0]['energy_ev']-shift if r['electrons'] else None;t=r['transition']['energy_ev'] if r['transition'] else None
        if first is None:first=(e,t,p)
        report['differences'].append({'label':entry.label,'electron_ev':e,'transition_ev':t,'electron_delta_ev':e-first[0] if e is not None and first[0] is not None else None,'transition_delta_ev':t-first[1] if t is not None and first[1] is not None else None})
        ns=electrostatic.get('sheet_density_cm2');ef=electrostatic.get('fermi_level_ev')
        if ef is not None:ef-=shift
        if first_electrostatic is None:
            first_electrostatic={'ns':ns,'ef':ef};first_curve=(np.asarray(r['z_nm'])-origin,electrostatic.get('potential_v'))
        delta_phi=None
        if electrostatic.get('potential_v') is not None and first_curve[1] is not None:
            zz=np.asarray(r['z_nm'])-origin;z0=first_curve[0];mask=(zz>=z0[0])&(zz<=z0[-1])
            if np.any(mask):delta_phi=float(np.max(abs(np.asarray(electrostatic['potential_v'])[mask]-np.interp(zz[mask],z0,first_curve[1]))))
        report['differences'][-1].update(sheet_density_cm2=ns,sheet_density_delta_cm2=ns-first_electrostatic['ns'] if ns is not None and first_electrostatic['ns'] is not None else None,
            fermi_level_ev=ef,fermi_delta_ev=ef-first_electrostatic['ef'] if ef is not None and first_electrostatic['ef'] is not None else None,potential_delta_max_v=delta_phi)
        base=first[2]['structure']['layers'];ls=p['structure']['layers'];changes=[]
        layer_defaults={'material':None,'al_fraction':0.,'thickness_nm':None,
                        'donors_cm3':0.,'acceptors_cm3':0.,'doping_type':'none','doping_cm3':None}
        for i in range(max(len(base),len(ls))):
            a=base[i] if i<len(base) else None;b=ls[i] if i<len(ls) else None
            left={k:a.get(k,default) for k,default in layer_defaults.items()} if a else None
            right={k:b.get(k,default) for k,default in layer_defaults.items()} if b else None
            if left!=right:changes.append({'layer':i+1,'reference':left,'compared':right})
        report['layer_differences'].append({'label':entry.label,'changes':changes})
    if len({(x['solver_version'],x['material_version'],x['grid_scheme']) for x in report['entries']})>1:report['warnings'].append('比较项使用不同求解器、材料或网格方案，差值包含模型/离散变化。')
    if len({x['electrostatic_mode'] for x in report['entries']})>1:report['warnings'].append('比较项使用不同电荷反馈模式；未计算的电势/载流子量保持缺失，不填零。')
    return report

def export_comparison(entries,reference_mode='material',coordinate_mode='growth'):
    report=compare_results(entries,reference_mode,coordinate_mode);output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('comparison.svg',comparison_svg(report))
        z.writestr('comparison.json',json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        f=io.StringIO(newline='');writer=csv.DictWriter(f,fieldnames=report['differences'][0].keys());writer.writeheader();writer.writerows(report['differences']);z.writestr('differences.csv','\ufeff'+f.getvalue())
        for i,entry in enumerate(entries):z.writestr(f'entry-{i+1}.zip',export_bundle(entry.result))
    return output.getvalue()


def comparison_svg(report):
    from html import escape
    curves=report['curves'];lo=min(min(c['z_nm']) for c in curves);hi=max(max(c['z_nm']) for c in curves)
    low=min(min(c['ev_ev']) for c in curves)-.08;high=max(max(c['ec_ev']) for c in curves)+.08
    def xy(x,y):return 80+830*(x-lo)/max(hi-lo,1e-12),420-280*(y-low)/(high-low)
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="650" viewBox="0 0 1000 650"><rect width="1000" height="650" fill="white"/><g font-family="Arial,Microsoft YaHei" font-size="11" fill="#253847"><text x="80" y="28" font-size="18">多版本能带比较 · 各模型独立标注 · 未实验校准</text>',f'<text x="80" y="48">参考：{escape(report["reference_mode"])}；坐标：{escape(report["coordinate_mode"])}；实线Ec，虚线Ev</text>']
    for i,(curve,meta,color) in enumerate(zip(curves,report['entries'],['#303030','#a24d43','#796089','#426e60'])):
        for key,dash in [('ec_ev',''),('ev_ev','5 4')]:
            points=' '.join('%.4f,%.4f'%xy(x,y) for x,y in zip(curve['z_nm'],curve[key]))
            parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="1.6" stroke-dasharray="{dash}"/>')
        label=f'{meta["label"]} / {meta["solver_version"]} / {meta["material_version"]} / {meta["grid_scheme"]}'
        parts.append(f'<text x="80" y="{500+i*32}" fill="{color}">{escape(label)}</text>')
        detail=f'移除能量平移={meta["energy_shift_removed_ev"]}eV；坐标平移={meta["coordinate_shift_nm"]}nm；域检查={meta["diagnostics"].get("checks",{}).get("domain",{}).get("status","not_run")}'
        parts.append(f'<text x="80" y="{514+i*32}">{escape(detail)}</text>')
    for i in range(6):
        x=lo+(hi-lo)*i/5;px,py=xy(x,low);parts.append(f'<text x="{px}" y="445" text-anchor="middle">{x:.2f}</text>')
        y=low+(high-low)*i/5;px,py=xy(lo,y);parts.append(f'<text x="70" y="{py}" text-anchor="end">{y:.3f}</text>')
    parts.append('<path d="M80 130V420H910" fill="none" stroke="#555"/><text x="460" y="470">z（nm）</text><text x="15" y="250">E（eV）</text></g></svg>')
    return ''.join(parts)
