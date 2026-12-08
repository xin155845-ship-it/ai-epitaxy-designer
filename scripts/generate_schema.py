from pathlib import Path
from backend.app.schemas import Project, SimulationResult
import json
s=Project.model_json_schema()
r=SimulationResult.model_json_schema()
definitions={**s.get('$defs',{}),**r.get('$defs',{}),'Project':s,'SimulationResult':r}
def ts(v):
    if isinstance(v,bool): return 'unknown' if v else 'never'
    if '$ref' in v: return v['$ref'].split('/')[-1]
    if 'anyOf' in v: return ' | '.join(ts(a) for a in v['anyOf'])
    if 'const' in v: return json.dumps(v['const'],ensure_ascii=False)
    if 'enum' in v: return ' | '.join(json.dumps(a,ensure_ascii=False) for a in v['enum'])
    t=v.get('type')
    if t=='array':
        if 'prefixItems' in v: return '['+', '.join(ts(a) for a in v['prefixItems'])+']'
        return '('+ts(v.get('items',{}))+')[]'
    if t=='object': return 'Record<string, '+ts(v.get('additionalProperties',{}))+'>'
    return {'string':'string','integer':'number','number':'number','boolean':'boolean','null':'null'}.get(t,'unknown')
out=['// Generated from backend Pydantic output schema. Do not edit by hand.']
for name,v in list(definitions.items()):
    fields=[f"  {key}{'?' if field.get('x-omit-if-none') else ''}: {ts(field)};" for key,field in v.get('properties',{}).items()]
    out.append('export interface '+name+' {\n'+'\n'.join(fields)+'\n}')
Path('frontend/src/schema.ts').write_text('\n\n'.join(out),encoding='utf-8')
Path('docs/project.schema.json').write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8')
