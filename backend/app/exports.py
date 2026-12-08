import csv
import io
import json
import zipfile
from pathlib import Path
from html import escape
from backend.app.band_data import band_curve,domain


def csv_text(rows):
    f=io.StringIO(newline=''); w=csv.writer(f); w.writerows(rows); return '\ufeff'+f.getvalue()

def svg_plot(r):
    z=r['z_nm']; lo,hi=domain(r); ec=r['ec_ev']; ev=r['ev_ev']; ymin=min(ev)-.05; ymax=max(ec)+.12
    def xy(x,y): return (70+830*(x-lo)/(hi-lo),420-330*(y-ymin)/(ymax-ymin))
    def line(xs,ys,color,dash=''):
        pts=' '.join('%.2f,%.2f'%xy(x,y) for x,y in zip(xs,ys))
        return f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2" stroke-dasharray="{dash}"/>'
    lines=[line(*band_curve(r,'ec_ev'),'#303030'),line(*band_curve(r,'ev_ev'),'#a24d43')]
    target=r['input_snapshot']['target']
    if target['calibrated'] and target['points']:
        lines.append(line([p[0] for p in target['points']],[p[1]+1.424+r['input_snapshot']['config']['energy_shift_ev'] for p in target['points']],'#796089','6 4'))
    elif target['calibrated'] and target['barrier_ev'] is not None and target['width_nm'] is not None:
        # Centered rectangular target, shifted to common absolute reference.
        w=target['width_nm']; n=target['well_count']; span=n*w+max(0,n-1)*3; start=(hi-lo-span)/2+lo
        xs=[lo]; ys=[target['barrier_ev']]
        for i in range(n):
            a=start+i*(w+3); xs.extend([a,a,a+w,a+w]); ys.extend([target['barrier_ev'],0,0,target['barrier_ev']])
        xs.append(hi); ys.append(target['barrier_ev'])
        shift=1.424+r['input_snapshot']['config']['energy_shift_ev']
        lines.append(line(xs,[y+shift for y in ys],'#796089','6 4'))
    for i in range(6):
        x=lo+(hi-lo)*i/5; px,py=xy(x,ymin)
        lines.append(f'<text x="{px}" y="445" text-anchor="middle">{x:.1f}</text>')
        y=ymin+(ymax-ymin)*i/5; px,py=xy(0,y)
        lines.append(f'<text x="60" y="{py}" text-anchor="end">{y:.2f}</text>')
    for s in r['electrons']:
        lines.append(line([lo,hi],[s['energy_ev']]*2,'#303030','4 4'))
    electrostatics=r.get('electrostatics') or {}
    if electrostatics.get('fermi_level_ev') is not None:lines.append(line([lo,hi],[electrostatics['fermi_level_ev']]*2,'#57605c','2 5'))
    convergence=('启用载流子网格检查通过（阈值'+str(r['input_snapshot']['config'].get('grid_tolerance_ev',.001)*1000)+'meV）') if r['diagnostics']['numerically_converged'] else '收敛未确认 / 需细化'
    if r.get('schema_version')=='1.0':convergence='旧版仅电子网格标志：'+str(r['diagnostics']['numerically_converged'])
    sc=r['diagnostics'].get('self_consistency') or {}
    if sc:convergence='电荷自洽='+str(sc.get('status'))+'；'+convergence
    return '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="520" viewBox="0 0 960 520"><rect width="960" height="520" fill="white"/><g font-family="Arial,Microsoft YaHei" font-size="12" fill="#233140"><text x="70" y="30" font-size="15">'+escape(r['model'])+'</text><text x="70" y="55">Ec：黑实线；Ev：赭红实线；目标Ec：紫虚线（若已校准）；电子能级：黑虚线；EF：灰点线（若已计算）</text><path d="M70 85V420H900" fill="none" stroke="#555"/>'+''.join(lines)+'<text x="460" y="475">生长方向z（nm）</text><text x="10" y="250" transform="rotate(-90 10 250)">能量（eV）</text><text x="70" y="78">'+escape(convergence)+'；网格='+escape(r.get('grid_scheme','legacy_uniform'))+'；域检查='+escape(r['diagnostics'].get('checks',{}).get('domain',{}).get('status','not_run'))+'；未实验校准</text><text x="70" y="500" font-size="10">'+escape(r['energy_reference'])+'</text></g></svg>'

def export_bundle(r):
    from backend.app.results import require_predictive_result
    require_predictive_result(r)
    p=r['input_snapshot']; rows=[['order','id','material','Al_fraction_III_sublattice','thickness_nm','doping_cm-3','source']]
    for i,l in enumerate(p['structure']['layers']): rows.append([i+1,l['id'],l['material'],l['al_fraction'],l['thickness_nm'],l['doping_cm3'],l['source']])
    names=['z_nm','Ec_eV','Ev_eV','Eg_eV']
    arrays=[r['z_nm'],r['ec_ev'],r['ev_ev'],r['gap_ev']]
    for kind in ('electrons','holes'):
        for s in r[kind]:
            names.extend([f'{kind}_{s["index"]}_psi_nm^-0.5',f'{kind}_{s["index"]}_density_nm^-1']); arrays.extend([s['psi'],s['density_per_nm']])
    if r.get('integration_weights_nm'):
        names.append('integration_weight_nm');arrays.append(r['integration_weights_nm'])
    numerical=[names]+list(zip(*arrays))
    report=f'# {p["name"]}\n\n模型：{r["model"]}\n\n输入哈希：{r["input_hash"]}\n\n求解器：{r["solver_version"]}；参数库：{r["material_version"]}\n\n能量参考：{r["energy_reference"]}\n\n## 目标\n\n```json\n'+json.dumps(p['target'],ensure_ascii=False,indent=2)+'\n```\n\n## 诊断\n\n```json\n'+json.dumps(r['diagnostics'],ensure_ascii=False,indent=2)+'\n```\n\n## 假设与风险\n\n'+'\n'.join('- '+w for w in r['warnings'])+'\n\n## 参数来源\n\n[NSM带结构](https://www.ioffe.ru/SVA/NSM/Semicond/AlGaAs/bandstr.html)；[NSM基础参数](https://www.ioffe.ru/SVA/NSM/Semicond/AlGaAs/basic.html)。详见SOURCES.md。\n\n无设备配方、无外部商业软件原生工程。\n'
    report+='\n## 层序与参数\n\n|序号|材料|Al占位|厚度（nm）|Ec（eV）|Ev（eV）|Eg（eV）|电子质量（m₀）|空穴标量质量（m₀，实验性）|\n|---|---|---|---|---|---|---|---|---|\n'
    for i,l in enumerate(r['layers']):
        a=l['parameters']
        report+=f"|{i+1}|{l['material']}|{l['al_fraction']:.5g}|{l['thickness_nm']:.6g}|{a['ec_ev']:.7g}|{a['ev_ev']:.7g}|{a['gap_ev']:.7g}|{a['electron_mass']:.6g}|{a['hh_mass']:.6g}|\n"
    report+='\n带边参数表以未偏移GaAs价带顶为零；计算结果额外应用项目所列全局平移。数值参数来源、范围、单位及未知不确定度完整保存在result.json的parameter_records。\n\n## 束缚态\n\n|类型|序号|带图能量（eV）|两端边界概率|\n|---|---|---|---|\n'
    for kind,label in [('electrons','电子'),('holes','重空穴近似')]:
        for state in r[kind]: report+=f"|{label}|{state['index']}|{state['energy_ev']:.9g}|{state['boundary_probability']:.4g}|\n"
    if r['transition']:
        t=r['transition']; report+=f"\n独立粒子跃迁（实验性）：{t['energy_ev']:.8g}eV，{t['wavelength_nm']:.8g}nm；包络重叠{t['overlap']:.7g}。不含激子，不等于发光效率或增益。\n"
    report+='\n本报告对应单个结构的输入快照；候选排名和搜索范围随独立研究JSON导出。\n'
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for name,value in {'project.json':json.dumps(p,ensure_ascii=False,indent=2),'result.json':json.dumps(r,ensure_ascii=False),'layers.csv':csv_text(rows),'bands.csv':csv_text(numerical),'bands.svg':svg_plot(r),'report.md':report,'SOURCES.md':(Path(__file__).resolve().parents[2]/'docs/SOURCES.md').read_text(encoding='utf-8-sig')}.items(): z.writestr(name,value)
        for name,value in _electrostatic_files(r).items():z.writestr(name,value)
    return b.getvalue()


def _electrostatic_files(r):
    e=r.get('electrostatics')
    if not e:return {}
    keys=['potential_v','field_v_m','electron_density_cm3','hole_density_cm3','donors_cm3','acceptors_cm3','volume_charge_c_m3']
    keys=[key for key in keys if e.get(key) is not None]
    n=len(r['z_nm'])
    if any(len(e[key])!=n for key in keys):raise ValueError('电势/电荷数组维数不匹配，拒绝导出')
    arrays=[r['z_nm']]+[e[key] for key in keys]
    files={'electrostatics.csv':csv_text([['z_nm']+keys]+list(zip(*arrays)))}
    records=e.get('interface_records',[])
    fields=['left_layer_id','right_layer_id','position_nm','sheet_density_cm2','sigma_c_m2','grading_width_nm','grading_definition','source','notes']
    files['interfaces.csv']=csv_text([fields]+[[record.get(key) for key in fields] for record in records])
    energies=e.get('subband_energies_ev',[]);occupations=e.get('subband_sheet_density_cm2',[])
    if len(energies)!=len(occupations):raise ValueError('子带与占据维数不匹配')
    files['subbands.csv']=csv_text([['index','energy_ev','sheet_density_cm2']]+[[i+1,energy,sheet] for i,(energy,sheet) in enumerate(zip(energies,occupations))])
    history=e.get('iteration_history',[])
    fields=list(dict.fromkeys(key for record in history for key in record))
    files['convergence.csv']=csv_text([fields]+[[record.get(key) for key in fields] for record in history])
    return files


def export_diagnostic_bundle(r):
    """An explicit failure artifact, without prediction graphics or success labels."""
    if not isinstance(r,dict) or not r.get('electrostatics'):raise ValueError('没有可导出的电势诊断')
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('diagnostic.json',json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False))
        z.writestr('project.json',json.dumps(r['input_snapshot'],ensure_ascii=False,indent=2))
        z.writestr('README.txt','未收敛自洽诊断包，仅用于定位问题。不是已收敛预测，不应用于候选排名或器件性能结论。\n'+str(r['electrostatics'].get('reason','')))
        for name,value in _electrostatic_files(r).items():z.writestr(name,value)
    return b.getvalue()
