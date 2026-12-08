"""Canonical identities shared by UI, solver, cache and persistence."""
from dataclasses import dataclass
from uuid import uuid4
import hashlib,json
from backend.app.schemas import Project

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def normalized_physics_key(p: Project) -> str:
    """Internal fast path; caller has already validated the complete Project."""
    from backend.app.physics.core import MATERIAL_VERSION,SOLVER_VERSION
    return digest({'structure':p.structure.model_dump(mode='json'),'config':p.config.model_dump(mode='json'),'boundary':p.boundary.model_dump(mode='json'),'electrostatics':p.electrostatics.model_dump(mode='json'),'interfaces':[i.model_dump(mode='json') for i in p.interfaces],'material_set_id':p.material_set_id,'materials':MATERIAL_VERSION,'solver':SOLVER_VERSION})

def physics_key(project: Project) -> str:
    return normalized_physics_key(Project.model_validate(project.model_dump()))


def design_key(project: Project,search_options: dict | None=None) -> str:
    p=Project.model_validate(project.model_dump())
    return digest({'physics':physics_key(p),'target':p.target.model_dump(mode='json'),'search_options':search_options})

@dataclass(frozen=True)
class TaskContext:
    task_id: str
    document_session_id: str
    physics_key: str
    design_key: str
    @classmethod
    def create(cls,project,session_id,options=None):
        return cls(uuid4().hex,session_id,physics_key(project),design_key(project,options))
    def matches(self,project,session_id,require_design=True,options=None):
        return self.document_session_id==session_id and self.physics_key==physics_key(project) and (not require_design or self.design_key==design_key(project,options))

def result_matches(project,result,require_design=True):
    from backend.app.results import is_predictive_result
    if not is_predictive_result(result):return False
    if result.get('input_hash')!=physics_key(project):return False
    try:snapshot=Project.model_validate(result['input_snapshot'])
    except (KeyError,ValueError):return False
    return snapshot.id==project.id and (not require_design or snapshot.target==project.target)
