import math


def fp_modes(*,length_m,phase_index,group_index,wavelength_min_nm,wavelength_max_nm):
    values=[length_m,phase_index,group_index,wavelength_min_nm,wavelength_max_nm]
    if not all(math.isfinite(v) and v>0 for v in values) or wavelength_min_nm>=wavelength_max_nm:raise ValueError('正腔长、折射率及递增波长区间必需')
    optical=2*phase_index*length_m*1e9
    low=max(1,math.ceil(optical/wavelength_max_nm));high=math.floor(optical/wavelength_min_nm)
    if high-low>20000:raise ValueError('Too many longitudinal modes; narrow wavelength range')
    orders=list(range(high,low-1,-1))
    return {'orders':orders,'wavelength_nm':[optical/m for m in orders],'fsr_hz':299792458/(2*group_index*length_m),
            'kind':'analytic','assumptions':['常数相位折射率，忽略镜相位；FSR使用给定群折射率的局部近似','这是无增益腔共振，不是实际激射波长']}
