"""Qt plotting consumes exact physical domain and explicitly scaled states."""
import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore
from backend.app.band_data import band_curve,domain
from backend.app.physics.core import material

def compact_plot(plot):
    from PySide6.QtGui import QFont
    plot.setBackground('w');plot.showGrid(x=False,y=False)
    plot.getViewBox().setBorder(pg.mkPen('#303030',width=.7))
    for name in ('left','bottom'):
        axis=plot.getAxis(name);axis.setStyle(tickFont=QFont('Arial',9),tickLength=4)
        axis.setPen(pg.mkPen('#303030',width=.7));axis.setTextPen('#303030')
        axis.setLabel(text=axis.labelText,units=axis.labelUnits,**{'font-size':'9pt','color':'#303030','font-family':'Microsoft YaHei UI'})
    legend=plot.plotItem.legend
    if legend:
        legend.setLabelTextSize('9pt');legend.setLabelTextColor('#303030');legend.setPen(None);legend.setBrush(pg.mkBrush(255,255,255,235))

def draw_bands(plot,project,result,*,show_holes=True,show_states=True,mode='density',current=True):
    plot.clear();p=project;r=result
    if r:
        z=np.array(r['z_nm']);plot.plot(*band_curve(r,'ec_ev'),pen=pg.mkPen('#303030',width=1.7),name='Ec 计算'+('（旧结果）' if not current else ''))
        if show_holes:plot.plot(*band_curve(r,'ev_ev'),pen=pg.mkPen('#a24d43',width=1.5),name='Ev 计算')
        for label,key,color in [('e','electrons','#68766e'),('hh','holes','#a27f74')]:
            if key=='holes' and not show_holes:continue
            for s in r[key][:4]:
                energy=s['energy_ev'];plot.plot(list(domain(r)),[energy]*2,pen=pg.mkPen(color,width=1,style=QtCore.Qt.PenStyle.DashLine),name=f'{label}{s["index"]}={energy:.4f}eV')
                if show_states:
                    scaled=.35*np.array(s['density_per_nm']) if mode=='density' else .1*np.array(s['psi'])
                    plot.plot(z,energy+scaled,pen=pg.mkPen(color,width=1.2))
    else:
        z=[];ec=[];ev=[];pos=0.
        for layer in p.structure.layers:
            m=material(layer.al_fraction);z.extend([pos,pos+layer.thickness_nm]);ec.extend([m['ec_ev']+p.config.energy_shift_ev]*2);ev.extend([m['ev_ev']+p.config.energy_shift_ev]*2);pos+=layer.thickness_nm
        plot.plot(z,ec,pen=pg.mkPen('#303030',width=1.5),name='Ec 材料带阶（待求解）')
        if show_holes:plot.plot(z,ev,pen=pg.mkPen('#a24d43',width=1.5),name='Ev 材料带阶')
    if p.target.points and p.target.calibrated:
        xy=np.array(p.target.points);plot.plot(xy[:,0],xy[:,1]+1.424+p.config.energy_shift_ev,pen=pg.mkPen('#796089',width=2,style=QtCore.Qt.PenStyle.DashLine),name='人工目标Ec')
    electro=(r or {}).get('electrostatics') or {}
    ef=electro.get('fermi_level_ev')
    if ef is not None:
        plot.plot(list(domain(r)),[ef,ef],pen=pg.mkPen('#796089',width=1.5,style=QtCore.Qt.PenStyle.DashDotLine),name='共同EF')

def draw_electrostatics(potential_plot,field_plot,charge_plot,result):
    """Physical units on separate axes; never combine n with scaled probability."""
    for plot in (potential_plot,field_plot,charge_plot):plot.clear()
    data=(result or {}).get('electrostatics') or {};z=(result or {}).get('z_nm',[])
    if not z:return
    for plot,key,name,color in [(potential_plot,'potential_v','电势φ','#303030'),(field_plot,'field_v_m','沿+z电场E','#a24d43')]:
        values=data.get(key)
        if values is not None and len(values)==len(z):plot.plot(z,values,pen=pg.mkPen(color,width=1.5),name=name)
    for key,name,color in [('electron_density_cm3','电子n','#303030'),('donors_cm3','施主ND','#426e60'),('acceptors_cm3','受主NA','#a24d43')]:
        values=data.get(key)
        if values is not None and len(values)==len(z):charge_plot.plot(z,values,pen=pg.mkPen(color,width=1.5),name=name)

def draw_iteration_history(plot,history):
    plot.clear()
    for keys,name,color in [(['potential_residual_v','potential_delta_v','delta_phi_v'],'电势残差（V）','#303030'),(['density_residual','density_relative_change','density_delta'],'相对密度残差','#a24d43')]:
        x=[];y=[]
        for i,row in enumerate(history):
            value=next((row[k] for k in keys if row.get(k) is not None),None)
            if value is not None and np.isfinite(value) and value>0:x.append(row.get('iteration',i+1));y.append(value)
        if x:plot.plot(x,y,pen=pg.mkPen(color,width=1.5),symbol='o',symbolSize=3,name=name)
