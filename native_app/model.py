from backend.app.schemas import Project, Layer
from uuid import uuid4

class Document:
    """All edits validate a fresh snapshot before replacing the current document."""
    def __init__(self, project):
        self.session_id=uuid4().hex
        self.project=Project.model_validate(project.model_dump())
        self.past=[]; self.future=[]; self.result=None; self.dirty=False
    def replace(self, project):
        value=Project.model_validate(project.model_dump() if isinstance(project,Project) else project)
        self.past.append(self.project.model_copy(deep=True)); self.past=self.past[-100:]
        self.project=value; self.future=[]; self.dirty=True
    def change(self, mutation):
        value=self.project.model_dump(); mutation(value); value['revision']+=1
        self.replace(value)
    def edit_layer(self,index,**changes):
        if self.project.structure.layers[index].locked and set(changes)!={'locked'}:
            raise ValueError('此层已锁定，请先取消锁定')
        self.change(lambda p:p['structure']['layers'][index].update(changes))

    def replace_layers(self,values,*,copied_interfaces=()):
        layers=[Layer.model_validate(v).model_dump(mode='json') for v in values]
        from backend.app.periods import clear_broken_groups
        clear_broken_groups(layers)
        old=self.project.structure.layers;old_by_id={l.id:l for l in old};new_by_id={l['id']:l for l in layers}
        for i,layer in enumerate(old):
            if layer.locked and (layer.id not in new_by_id or new_by_id[layer.id]!=layer.model_dump(mode='json') or next(j for j,l in enumerate(layers) if l['id']==layer.id)!=i):
                raise ValueError('层序修改涉及锁定层，请先解锁')
        pairs={(a['id'],b['id']) for a,b in zip(layers,layers[1:])};kept=[]
        for interface in self.project.interfaces:
            pair=(interface.left_layer_id,interface.right_layer_id)
            if pair in pairs:kept.append(interface.model_dump(mode='json'))
            elif any(old_by_id[key].locked for key in pair):raise ValueError('层序修改涉及锁定界面，请先解锁')
        removed=len(self.project.interfaces)-len(kept)
        kept.extend(copied_interfaces)
        def mutate(p):p['structure']['layers']=layers;p['interfaces']=kept
        self.change(mutate);return removed

    def repeat_layers(self,start,end,count):
        if not 0<=start<=end<len(self.project.structure.layers) or not 2<=count<=40:raise ValueError('层块或周期数无效')
        values=[l.model_dump(mode='json') for l in self.project.structure.layers];block=values[start:end+1]
        copies=[]
        for _ in range(count-1):
            for layer in block:copies.append(dict(layer,id=Layer().id,locked=False))
        from backend.app.periods import mark_repeated_layers
        layers = values[:end+1] + copies + values[end+1:]
        if any(layer['locked'] for layer in block):
            raise ValueError('创建周期块涉及锁定层，请先解锁')
        mark_repeated_layers(layers,start,len(block),count)
        within={(l['id'],r['id']):i for i,(l,r) in enumerate(zip(block,block[1:]))}
        additions=[]
        for edge in self.project.interfaces:
            slot=within.get((edge.left_layer_id,edge.right_layer_id))
            if slot is None:continue
            for cycle in range(1,count):
                pos=start+cycle*len(block)+slot
                additions.append(edge.model_dump() | {'left_layer_id':layers[pos]['id'],'right_layer_id':layers[pos+1]['id']})
        return self.replace_layers(layers,copied_interfaces=additions)

    def edit_period(self, index, scope, key, value):
        from backend.app.periods import edit_rows
        if key not in {'thickness_nm','al_fraction','donors_cm3','acceptors_cm3'}:
            raise ValueError('不支持的周期层参数')
        rows = edit_rows(self.project.structure.layers, index, scope)
        def mutate(project):
            for row in rows:
                project['structure']['layers'][row][key] = value
        self.change(mutate)
    def set_interfaces(self,records):
        """Edit physical interfaces atomically; either adjoining layer can lock them."""
        values=[r.model_dump(mode='json') if hasattr(r,'model_dump') else dict(r) for r in records]
        from backend.app.schemas import InterfaceParameters
        values=[InterfaceParameters.model_validate(r).model_dump(mode='json') for r in values]
        previous={(r.left_layer_id,r.right_layer_id):r.model_dump(mode='json') for r in self.project.interfaces}
        updated={(r['left_layer_id'],r['right_layer_id']):r for r in values}
        locked={l.id for l in self.project.structure.layers if l.locked}
        for pair in previous.keys()|updated.keys():
            if previous.get(pair)!=updated.get(pair) and locked.intersection(pair):raise ValueError('界面相邻层已锁定，请先解锁')
        self.change(lambda p:p.update(interfaces=values))
    def undo(self):
        if self.past:
            self.future.append(self.project); self.project=self.past.pop(); self.dirty=True
    def redo(self):
        if self.future:
            self.past.append(self.project); self.project=self.future.pop(); self.dirty=True
