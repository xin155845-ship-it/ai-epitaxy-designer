import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
def build():
    parser=argparse.ArgumentParser();parser.add_argument('--compiler',default=os.environ.get('INNO_SETUP_COMPILER','C:/Program Files (x86)/Inno Setup 6/ISCC.exe'));args=parser.parse_args()
    compiler=Path(args.compiler)
    if not compiler.is_file():raise SystemExit('请安装Inno Setup6，并用--compiler指定ISCC.exe绝对路径')
    release=json.loads((ROOT/'release.json').read_text(encoding='utf-8'))
    (ROOT/'packaging/release.iss').write_text('#define AppVersion "'+release['version']+'"\n#define InstallerBase "'+Path(release['installer_filename']).stem+'"\n',encoding='utf-8')
    build_env=os.environ.copy();build_env['PYINSTALLER_CONFIG_DIR']=str(ROOT/'work/pyinstaller-cache')
    subprocess.run([sys.executable,'-m','PyInstaller','--clean','--noconfirm','--distpath',str(ROOT/'work/frozen'),'--workpath',str(ROOT/'work/pyinstaller'),str(ROOT/'packaging/desktop.spec')],cwd=ROOT,env=build_env,check=True)
    subprocess.run([str(compiler),'/Qp',str(ROOT/'packaging/installer.iss')],cwd=ROOT,check=True)
if __name__=='__main__':build()
