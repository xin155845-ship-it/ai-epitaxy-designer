"""Versioned material access; the original numerical functions are unchanged."""
from backend.app.physics.core import material,MATERIAL_DB,MATERIAL_VERSION
from backend.app.materials.profile import MaterialProfile

def material_parameters(x: float,temperature_k: float,parameter_set_id: str) -> dict:
    import math
    if not math.isfinite(x) or not 0<=x<=.35 or temperature_k!=300:raise ValueError('参数集仅支持300K、0≤Al≤0.35')
    if parameter_set_id!=MATERIAL_VERSION:raise ValueError('未知参数集')
    parameters=material(x)
    records={k:{'value':v,'unit':'eV' if k.endswith('_ev') else 'm0' if 'mass' in k else 'angstrom' if k=='lattice_angstrom' else '1','source_id':MATERIAL_DB['source_id'],'uncertainty':None,'temperature_k':[300,300],'composition_range':[0,.35],'verification_status':'实验性标量近似；非方向限域质量' if k=='hh_mass' else 'NSM参数；未实验校准'} for k,v in parameters.items()}
    return {'parameter_set_id':parameter_set_id,'parameters':parameters,'records':records,'source_urls':MATERIAL_DB['source_urls']}


def material_capabilities() -> list[dict]:
    """Describe actual released material support, including model assumptions."""
    limitations=[
        '仅300K、闪锌矿(001)、GaAs衬底；忽略应变，Al组分0–0.35',
        'Γ单谷抛物线电子模型；自旋简并2，面内与限域质量采用各向同性标量近似',
        '平衡电子SP采用全电离施主/受主；不支持空穴占据反馈或源漏输运',
        '重空穴标量质量为实验性近似，不是经验证的(001)多带模型',
        'NSM来源参数未实验校准；不含陷阱、偶极、应变、极化、非抛物线或激子',
    ]
    return [dict(material=name,supported=True,material_set_id=MATERIAL_VERSION,
                 temperature_k=300,composition_range=[0,.35] if name=='AlGaAs' else [0,0],
                 crystal_phase='zincblende',orientation='001',strain='ignored',
                 electron_valley_degeneracy=1,electron_spin_degeneracy=2,
                 electron_mass_model='isotropic scalar',limitations=list(limitations),
                 source_urls=list(MATERIAL_DB['source_urls']))
            for name in ('GaAs','AlGaAs')]


def sample_material_profile(project,grid) -> MaterialProfile:
    """Sample composition first, then derive every NSM material parameter.

    A graded interface convolves the composition step with a Gaussian whose
    kernel FWHM is the supplied width. Unequal overlapping kernels may generate
    compositions outside this provider's range; these are rejected, not clipped.
    Doping remains attached to layers and is not broadened by alloy grading.
    Energies include the project's shared reference shift, as in the legacy API.
    """
    import numpy as np
    from scipy.special import ndtr
    from backend.app.schemas import Project

    p=Project.model_validate(project.model_dump())
    if p.material_set_id!=MATERIAL_VERSION:raise ValueError('未知参数集')
    if p.config.temperature_k!=300:raise ValueError('参数集仅支持300K')
    if p.structure.substrate!='GaAs (001)':raise ValueError('参数集仅支持GaAs (001)衬底')
    layers=p.structure.layers
    for layer in layers:
        if layer.material not in ('GaAs','AlGaAs'):raise ValueError(f'{layer.material}没有已验证材料参数')
        if layer.crystal_phase!='zincblende' or layer.orientation!='001' or layer.strain!='ignored':
            raise ValueError('参数集仅支持无应变修正的闪锌矿(001)')

    z=np.asarray(grid.centers_nm,dtype=float)
    idx=np.asarray(grid.layer_index)
    if z.ndim!=1 or not len(z) or idx.shape!=z.shape or not np.all(np.isfinite(z)):
        raise ValueError('材料网格维数或有限性错误')
    if not np.issubdtype(idx.dtype,np.integer) or np.any(idx<0) or np.any(idx>=len(layers)):
        raise ValueError('材料网格层索引错误')
    edges=np.r_[0.,np.cumsum([layer.thickness_nm for layer in layers])]
    if np.any(np.diff(z)<=0) or z[0]<0 or z[-1]>edges[-1]:raise ValueError('材料网格必须递增且位于结构内')
    xs=np.asarray([layer.al_fraction for layer in layers])
    x=xs[idx].copy()
    interface_by_pair={(i.left_layer_id,i.right_layer_id):i for i in p.interfaces}
    records=[]
    for j,(left,right) in enumerate(zip(layers,layers[1:])):
        interface=interface_by_pair.get((left.id,right.id))
        if interface is None:continue
        position=float(edges[j+1])
        record=interface.model_dump(mode='json')
        record.update(position_nm=position,normal='+z',grading_definition='Gaussian kernel FWHM (nm)')
        records.append(record)
        if interface.grading_width_nm>0:
            sigma=interface.grading_width_nm/(2*np.sqrt(2*np.log(2)))
            # Replace just this abrupt composition step; do not blur Ec and Ev
            # separately or infer fixed charge from the smooth alloy profile.
            step=ndtr((z-position)/sigma)
            x+=(xs[j+1]-xs[j])*(step-(idx>j))
    if not np.all(np.isfinite(x)) or np.any(x<0) or np.any(x>.35):
        raise ValueError('组分过渡超出NSM参数有效范围0–0.35；请调整过渡宽度')
    arrays={key:np.asarray(value,dtype=float) for key,value in material(x).items()}
    arrays['ec_ev']+=p.config.energy_shift_ev
    arrays['ev_ev']+=p.config.energy_shift_ev
    arrays['electron_mass_parallel']=arrays['electron_mass'].copy()
    donors=[];acceptors=[]
    for layer in layers:
        nd=layer.donors_cm3;na=layer.acceptors_cm3
        if (layer.doping_cm3 or 0)>0:
            if nd>0 or na>0:raise ValueError('旧掺杂与施主/受主通道重复')
            if layer.doping_type=='n':nd=layer.doping_cm3
            elif layer.doping_type=='p':na=layer.doping_cm3
            else:raise ValueError('非零旧掺杂浓度必须指定n或p类型')
        donors.append(nd);acceptors.append(na)
    arrays['donors_cm3']=np.asarray(donors)[idx]
    arrays['acceptors_cm3']=np.asarray(acceptors)[idx]
    for key,value in arrays.items():
        if value.shape!=z.shape or not np.all(np.isfinite(value)):raise ValueError(f'材料数组{key}维数或有限性错误')
    for key in ('gap_ev','electron_mass','electron_mass_parallel','hh_mass','lattice_angstrom','dielectric'):
        if np.any(arrays[key]<=0):raise ValueError(f'材料参数{key}必须为正')
    return MaterialProfile(arrays,[material(layer.al_fraction) for layer in layers],records,MATERIAL_VERSION)
