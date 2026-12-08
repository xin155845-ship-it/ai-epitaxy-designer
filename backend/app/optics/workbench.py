"""Pure numerical optics jobs, safe to run outside the GUI thread."""
import numpy as np
from .cavity import fp_modes
from .transfer_matrix import reflectance_transmittance
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column


def calculate_optics(mode,x,source,progress=lambda *_:None,cancel=lambda:False):
    from backend.app.design.search import Cancelled
    if not source.strip():raise ValueError('请填写折射率来源与条件')
    if not np.isfinite(list(x.values())).all() or x['min_nm']<=0 or x['min_nm']>=x['max_nm']:raise ValueError('扫描范围无效')
    def checkpoint():
        if cancel():raise Cancelled()
    checkpoint()
    if mode==0:
        r=fp_modes(length_m=x['length_m'],phase_index=x['phase_index'],group_index=x['group_index'],wavelength_min_nm=x['min_nm'],wavelength_max_nm=x['max_nm'])
        if not r['orders']:raise ValueError('此区间没有纵模，请调整范围')
        asset=make_asset(name='FP腔共振（非激射波长）',source_kind='analytic',columns=[Column(key='wavelength_nm',unit='nm'),Column(key='mode_order',unit='1')],values={'wavelength_nm':r['wavelength_nm'],'mode_order':r['orders']},conditions={},provenance=[source,*r['assumptions']])
        return asset,f'局部频率间隔：{r["fsr_hz"]:.9g}Hz\n纵模数量：{len(r["orders"])}\n'+'\n'.join(r['assumptions'])
    periods=int(x['periods'])
    if periods!=x['periods'] or not 1<=periods<=128 or min(x['n_high'],x['n_low'],x['center_nm'])<=0:raise ValueError('周期数或折射率无效')
    ns=[x['n_high'],x['n_low']]*periods;thickness=[x['center_nm']/(4*n) for n in ns]
    waves=np.linspace(x['min_nm'],x['max_nm'],401);fine=np.linspace(x['min_nm'],x['max_nm'],801)
    rt=[];peak=0.
    for i,wave in enumerate(waves):
        checkpoint();rt.append(reflectance_transmittance(ns,thickness,wave,n_in=x['n_in'],n_out=x['n_out']))
        if i%20==0:progress(i,1202)
    for i,wave in enumerate(fine):
        checkpoint();peak=max(peak,reflectance_transmittance(ns,thickness,wave,n_in=x['n_in'],n_out=x['n_out'])[0])
        if i%20==0:progress(401+i,1202)
    delta=abs(peak-max(r for r,t in rt));progress(1202,1202)
    asset=make_asset(name='DBR反射与透射谱',source_kind='analytic',columns=[Column(key='wavelength_nm',unit='nm'),Column(key='R',unit='1'),Column(key='T',unit='1')],values={'wavelength_nm':waves.tolist(),'R':[r for r,t in rt],'T':[t for r,t in rt]},conditions={},provenance=[source,'常数无损n；非色散模型；法向入射；四分之一波设计','401/801点最大反射率差='+str(delta)])
    return asset,'采用用户给定常数n，未包含色散与吸收。\n401/801点最大反射率差：'+str(delta)+'\n这是无源反射谱，不是激光增益或激射谱。'
