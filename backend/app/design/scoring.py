"""Explicit objective terms and hard constraints for the versioned search."""
import numpy as np

def evaluate_objective(project,result,options):
    t=project.target;tr=result['transition'];energy=tr['energy_ev'] if tr else None
    if options.max_transition_error_ev is not None:
        if not t.calibrated or t.transition_ev is None:raise ValueError('跃迁硬约束需要已校准跃迁目标')
        if energy is None or abs(energy-t.transition_ev)>options.max_transition_error_ev:return {'feasible':False,'unmet':['跃迁硬容差']}
    terms={}
    if t.calibrated:
        if t.width_nm is not None:terms['width']=abs(project.structure.layers[1].thickness_nm-t.width_nm)/max(t.width_nm,1)
        if t.barrier_ev is not None:terms['barrier']=abs(.79*project.structure.layers[0].al_fraction-t.barrier_ev)/max(t.barrier_ev,.05)
        if t.transition_ev is not None:
            if energy is None:return {'feasible':False,'unmet':['无电子-空穴跃迁']}
            terms['transition']=abs(energy-t.transition_ev)/.05
        if t.points:
            xy=np.asarray(t.points);lo,hi=result['domain_nm']
            if min(xy[:,0])<lo or max(xy[:,0])>hi:return {'feasible':False,'unmet':['目标超出计算域']}
            if result['grid_scheme']=='aligned_fv':
                idx=np.clip(np.searchsorted(result['grid_faces_nm'],xy[:,0],side='right')-1,0,len(result['ec_ev'])-1);actual=np.array(result['ec_ev'])[idx]
            else:actual=np.interp(xy[:,0],result['z_nm'],result['ec_ev'])
            terms['curve_rmse']=float(np.sqrt(np.mean((actual-1.424-project.config.energy_shift_ev-xy[:,1])**2))/.05)
        active={k:options.weights.get(k,0) for k in terms if options.weights.get(k,0)>0}
        if not active:raise ValueError('当前目标没有启用的非零评分项')
        score=sum(terms[k]*v for k,v in active.items())/sum(active.values())
    else:score=0;active={};terms={'topology':0.}
    return {'feasible':True,'score':float(score),'contributions':terms,'active_weights':active,'unmet':[],'scoring_version':'weighted-target-2.0'}
