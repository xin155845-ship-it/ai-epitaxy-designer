"""Transactional editing without mixing the ordinary and exploration schemas."""
from copy import deepcopy
from backend.app.physics.exploration import ExplorationInput


class ExplorationDocument:
    def __init__(self,value):
        self.value=value.model_copy(deep=True);self.past=[];self.future=[]

    def replace(self,value):
        value=ExplorationInput.model_validate(value.model_dump() if hasattr(value,'model_dump') else value)
        if value==self.value:return False
        for index,old in enumerate(self.value.layers):
            if not old.locked:continue
            if index>=len(value.layers):raise ValueError('请先解除层锁定')
            before=old.model_dump();after=value.layers[index].model_dump();before.pop('locked');after.pop('locked')
            if before!=after:raise ValueError('修改涉及锁定层，请先解锁')
        self.past.append(self.value.model_copy(deep=True));self.past=self.past[-100:]
        self.future.clear();self.value=value.model_copy(deep=True);return True

    def history(self,redo=False):
        source,target=(self.future,self.past) if redo else (self.past,self.future)
        if not source:return False
        target.append(self.value.model_copy(deep=True));self.value=source.pop();return True

    def layers(self,operation,index,*,end=None,count=2,material=None):
        data=self.value.model_dump();old=data['layers'];order=list(range(len(old)))
        if not 0<=index<len(old):raise ValueError('请先选择一层')
        if operation=='duplicate':order.insert(index+1,None);new=deepcopy(old[index]);new['locked']=False
        elif operation=='add':
            order.insert(index+1,None);new=deepcopy(old[index]);new.update(material=material or old[index]['material'],thickness_nm=5.,donors_cm3=0.,acceptors_cm3=0.,locked=False,notes='用户新增层')
        elif operation=='delete':order.pop(index)
        elif operation in ('up','down'):
            other=index+(-1 if operation=='up' else 1)
            if not 0<=other<len(old):return False
            order[index],order[other]=order[other],order[index]
        elif operation=='repeat':
            end=index if end is None else end
            if not index<=end<len(old) or not 2<=count<=100:raise ValueError('请选择有效层块和2～100个周期')
            # Internal interfaces of the copied block are kept; newly formed edges are neutral.
            block=deepcopy(old[index:end+1]);block[-1]['sheet_density_cm2']=0.;block[-1]['grading_width_nm']=0.
            for layer in block:layer['locked']=False
            data['layers']=old[:end+1]+[deepcopy(layer) for _ in range(count-1) for layer in block]+old[end+1:]
            data['layers'][end]['sheet_density_cm2']=0.;data['layers'][end]['grading_width_nm']=0.
            from backend.app.periods import mark_repeated_layers
            mark_repeated_layers(data['layers'],index,len(block),count)
            from backend.app.periods import clear_broken_groups
            clear_broken_groups(data['layers'])
            return self.replace(data)
        else:raise ValueError('未知层操作')
        layers=[]
        for pos,key in enumerate(order):
            record=deepcopy(new if key is None else old[key])
            if key is None:
                record.pop('period',None)
            adjacent=pos+1<len(order) and key is not None and order[pos+1]==key+1
            if not adjacent:record.update(sheet_density_cm2=0.,grading_width_nm=0.)
            layers.append(record)
        data['layers']=layers
        from backend.app.periods import clear_broken_groups
        clear_broken_groups(layers)
        return self.replace(data)

    def edit_period(self, index, scope, key, value):
        from backend.app.periods import edit_rows
        if key not in {'thickness_nm','donors_cm3','acceptors_cm3'}:
            raise ValueError('不支持的周期层参数')
        rows = edit_rows(self.value.layers, index, scope)
        data = self.value.model_dump()
        for row in rows:
            data['layers'][row][key] = value
        return self.replace(data)
