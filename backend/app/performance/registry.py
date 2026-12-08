"""Explicit SI formula inputs; no material parameters are supplied by an LLM."""
FORMULAS={
 'photon_wavelength':{'name':'光子能量→波长','inputs':{'energy_ev':'eV'},'unit':'nm','source':'https://physics.nist.gov/cuu/Constants/', 'assumption':'真空波长；给定光子能量，不代表器件激射'},
 'sheet_resistance':{'name':'二维片电阻','inputs':{'sheet_density_m2':'m⁻²','mobility_m2_vs':'m²/（V·s）'},'unit':'ohm/sq','source':'Drude single-carrier sheet conductance q·ns·mu','assumption':'单载流子均匀二维导电，迁移率由用户给定'},
 'responsivity':{'name':'光电响应度','inputs':{'wavelength_nm':'nm','quantum_efficiency':'1'},'unit':'A/W','source':'https://www.rp-photonics.com/responsivity.html','assumption':'无内部倍增，η由用户给定，不含光耦合损耗以外的额外增益'},
 'temperature_rise':{'name':'稳态温升','inputs':{'thermal_resistance_k_w':'K/W','power_w':'W'},'unit':'K','source':'Lumped thermal resistance definition: deltaT=Rth*P','assumption':'给定常数热阻的稳态集中参数近似'},
 'mirror_loss':{'name':'FP腔镜损耗','inputs':{'cavity_length_m':'m','reflectivity_1':'1','reflectivity_2':'1'},'unit':'m^-1','source':'https://www.rp-photonics.com/laser_threshold.html','assumption':'由功率往返条件R1·R2·exp(-2αmL)=1推导；反射率是功率反射率，两个端面，无分布反射相位模型'},
 'threshold_gain':{'name':'阈值材料增益条件','inputs':{'internal_loss_m1':'m⁻¹','mirror_loss_m1':'m⁻¹','confinement_factor':'1'},'unit':'m^-1','source':'https://www.rp-photonics.com/laser_threshold.html','assumption':'由阈值处模增益=总损耗得到；给定光学限制因子及损耗，不预测阈值电流或实际激射波长'},
}
