"""Bounded two-axis scans with individually persisted, lazily loaded frames."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import zipfile

from .band_sweep import (MAX_SWEEP_BYTES, SweepOptions, _preflight, _prepare_point,
                         axis_values, solve_point)
from .search import Cancelled
from .sweep_export import frame_metrics
from backend.app.fingerprints import digest, physics_key
from backend.app.physics.exploration import ExplorationInput
from backend.app.schemas import Project


MAX_GRID_POINTS = 101
FORMAT = 'epitaxy-sweep-grid-1'
MODELS = {'project': Project, 'exploration': ExplorationInput}


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',',':')).encode('utf8')


def _atomic(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_bytes(data)
    os.replace(temp, path)


class SweepGrid:
    def __init__(self, folder, kind, source, x_axis, y_axis):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True,exist_ok=True)
        self.kind = kind
        self.source = MODELS[kind].model_validate(source.model_dump(mode='json') if hasattr(source,'model_dump') else source)
        self.axes = tuple(SweepOptions.model_validate(axis) for axis in (x_axis,y_axis))
        x,y = self.axes
        if x.points*y.points > MAX_GRID_POINTS:
            raise ValueError(f'二维扫描总点数上限为{MAX_GRID_POINTS}')
        if x.parameter == y.parameter:
            raise ValueError('请选择两个独立参数')
        if x.electrostatic_mode != y.electrostatic_mode:
            raise ValueError('两个扫描轴须使用相同电势模型')
        for axis in self.axes:
            _preflight(kind,self.source,axis)
        self.x, self.y = map(axis_values,self.axes)
        self.snapshot = self.source.model_dump(mode='json')
        self.source_hash = digest(self.snapshot)
        self.records = {}
        self.selected = 0

    @property
    def total(self):
        return len(self.x)*len(self.y)

    def _coords(self,index):
        return [(self.axes[0],self.x[index%len(self.x)]),(self.axes[1],self.y[index//len(self.x)])]

    def manifest(self):
        return dict(format=FORMAT,kind=self.kind,input_snapshot=self.snapshot,source_hash=self.source_hash,
                    axes=[axis.model_dump(mode='json') for axis in self.axes],records=self.records,
                    selected=self.selected)

    def compute(self, progress=None, cancel=None, on_cell=None):
        size = sum(r['bytes'] for r in self.records.values())
        for index in range(self.total):
            if cancel and cancel():
                break
            key=str(index);old=self.records.get(key)
            if not old or old['status']!='succeeded':
                try:
                    frame=solve_point(self.kind,self.snapshot,self._coords(index),index,cancel)
                except Cancelled:
                    break
                frame['y_value']=self.y[index//len(self.x)]
                payload=encode(frame)
                new_size=size+len(payload)-(old['bytes'] if old else 0)
                if new_size+len(encode(self.manifest()))+4096 > MAX_SWEEP_BYTES:
                    raise ValueError('二维图集达到128MiB预算，已完成点已保留')
                e,t,w=frame_metrics(frame)
                record=dict(status=frame['status'],error=frame['error'],electron_ev=e,transition_ev=t,
                            wavelength_nm=w,bytes=len(payload),sha256=hashlib.sha256(payload).hexdigest())
                _atomic(self.folder/f'{index}.json',payload)
                self.records[key]=record
                size=new_size
                if on_cell:on_cell(index,dict(record))
            if progress:progress(index+1,self.total)

    def frame(self,index):
        if not 0<=index<self.total or str(index) not in self.records:
            raise ValueError('该点尚未计算')
        record=self.records[str(index)]
        payload=(self.folder/f'{index}.json').read_bytes()
        if len(payload)!=record['bytes'] or hashlib.sha256(payload).hexdigest()!=record['sha256']:
            raise ValueError('扫描点数据校验失败')
        frame=json.loads(payload);coord=self._coords(index)
        if (frame.get('index')!=index or frame.get('status')!=record['status'] or
            frame.get('value')!=coord[0][1] or frame.get('y_value')!=coord[1][1]):
            raise ValueError('扫描点坐标校验失败')
        expected=self.snapshot
        for axis,number in coord:expected=_prepare_point(self.kind,expected,axis,number)
        if expected!=frame.get('input_snapshot'):
            raise ValueError('扫描点与源结构及参数不一致')
        result=frame.get('result')
        if result:
            point=MODELS[self.kind].model_validate(expected)
            result_key=physics_key(point) if self.kind=='project' else digest(expected)
            if result_key!=frame.get('input_hash') or result.get('input_hash')!=result_key:
                raise ValueError('扫描点输入与结果不匹配')
            z=result.get('z_nm',[])
            if not 2<=len(z)<=12001 or any(a>=b for a,b in zip(z,z[1:])):
                raise ValueError('扫描点网格无效')
            for field in ('z_nm','ec_ev','ev_ev'):
                data=result.get(field,[])
                if len(data)!=len(z) or not all(math.isfinite(v) for v in data):
                    raise ValueError('扫描点曲线无效')
        elif frame['status']!='failed':
            raise ValueError('扫描点缺少结果')
        if tuple(record[k] for k in ('electron_ev','transition_ev','wavelength_nm'))!=frame_metrics(frame):
            raise ValueError('扫描指标与原始结果不一致')
        return frame

    def save(self,path):
        path=Path(path)
        fd,temp=tempfile.mkstemp(dir=path.parent,suffix='.tmp');os.close(fd)
        try:
            with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as output:
                output.writestr('grid.json',encode(self.manifest()))
                for index in self.records:
                    output.write(self.folder/f'{index}.json',f'frames/{index}.json')
            os.replace(temp,path)
        finally:
            Path(temp).unlink(missing_ok=True)

    @classmethod
    def load(cls,path,folder):
        try:
            with zipfile.ZipFile(path) as archive:
                infos=archive.infolist()
                if (len(infos)>MAX_GRID_POINTS+1 or len({i.filename for i in infos})!=len(infos)
                    or sum(i.file_size for i in infos)>MAX_SWEEP_BYTES or archive.getinfo('grid.json').file_size>4*1024**2):
                    raise ValueError('二维图集超出限制或包含重复记录')
                data=json.loads(archive.read('grid.json'))
                if data.get('format')!=FORMAT or len(data['axes'])!=2:
                    raise ValueError('未知二维扫描图集')
                grid=cls(folder,data['kind'],data['input_snapshot'],*data['axes'])
                if grid.source_hash!=data['source_hash']:raise ValueError('二维源结构校验失败')
                selected=data['selected']
                if type(selected) is not int or not 0<=selected<grid.total:raise ValueError('选中点无效')
                records=data['records'];expected={'grid.json'}
                for key,r in records.items():
                    i=int(key)
                    if str(i)!=key or not 0<=i<grid.total or r['status'] not in ('failed','invalid','succeeded'):
                        raise ValueError('扫描点索引或状态无效')
                    name=f'frames/{i}.json';expected.add(name)
                    if archive.getinfo(name).file_size!=r['bytes']:raise ValueError('扫描点尺寸无效')
                    _atomic(grid.folder/f'{i}.json',archive.read(name))
                    grid.records[key]=r
                    grid.frame(i)   # sequential integrity check; retain one full frame at most
                if set(archive.namelist())!=expected:raise ValueError('二维图集包含未登记数据')
                grid.selected=selected
                return grid
        except (KeyError,TypeError,AttributeError,OverflowError,RuntimeError,zipfile.BadZipFile) as e:
            raise ValueError('二维扫描图集格式无效') from e
