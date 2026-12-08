"""Native Windows visual/functional samples; never calls a commercial endpoint."""
import argparse,os,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
parser=argparse.ArgumentParser();parser.add_argument('--output',default='work/v011-ui');args=parser.parse_args();folder=ROOT/args.output;folder.mkdir(parents=True,exist_ok=True)
os.environ['EPITAXY_DATA_DIR']=str(folder/'user-data');os.environ['MPLCONFIGDIR']=str(folder/'mpl')
from native_app.window import create_app,MainWindow
from native_app.sweep_selftest import run_sweep_selftest
from PySide6 import QtWidgets as W,QtCore as C
app=create_app();report=run_sweep_selftest(app,folder)
w=MainWindow(recovery_prompt=False);w.show();w.run_action.trigger()
end=time.monotonic()+45
while w.job and time.monotonic()<end:app.processEvents();time.sleep(.01)
assert w.doc.result;w.grab().save(str(folder/'compact-main.png'))
f=w.figure_dialog();f.resize(1100,760);app.processEvents();f.grab().save(str(folder/'proportional-figure.png'))
controls=W.QDialog(w);controls.setWindowTitle('参数控件 · 紧凑字体与明确步进按钮');controls.resize(470,360);layout=W.QFormLayout(controls)
for label,value,step,disabled in [('层厚（nm）',8.25,.25,False),('组分x',.3,.01,False),('禁用参数',6,.1,True),('达到上限',10,1,False)]:
    editor=W.QDoubleSpinBox();editor.setRange(0,10);editor.setDecimals(2);editor.setSingleStep(step);editor.setValue(value);editor.setEnabled(not disabled);layout.addRow(label,editor)
count=W.QSpinBox();count.setRange(2,101);count.setValue(21);layout.addRow('扫描点数',count)
mode=W.QComboBox();mode.addItems(['固定电荷Poisson电势','电子平衡自洽']);layout.addRow('模型',mode)
label=W.QLabel('点击箭头按设定步长增减；键盘输入仍可用。\n滚轮不会修改数值或切换下拉选项。');label.setWordWrap(True);layout.addRow(label)
controls.show();app.processEvents();controls.grab().save(str(folder/'parameter-controls.png'));controls.close()
report.update(device_pixel_ratio=w.devicePixelRatioF(),figure_aspect=f.canvas.width()/f.canvas.height(),requested_aspect=f.spec.width_mm/f.spec.height_mm)
f.force_close=True;w.force_close=True;w.close();app.processEvents()
import json
(folder/'visual-check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report))
