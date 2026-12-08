"""Append verbatim license files from the installed pinned plotting/validation wheels."""
from importlib.metadata import distribution
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
marker='NATIVE DESKTOP 0.7.0 — plotting and structured-output validation dependencies'
path=ROOT/'packaging/THIRD_PARTY_NOTICES.txt'
text=path.read_text(encoding='utf-8').split(marker)[0].rstrip()+'\n\n'+marker+'\n'
for name in ['matplotlib','contourpy','cycler','fonttools','kiwisolver','pyparsing','python-dateutil','tzdata','six','jsonschema','jsonschema-specifications','attrs','referencing','rpds-py']:
    dist=distribution(name);text+='\n'+'='*72+'\n'+dist.metadata['Name']+' '+dist.version+'\n'
    text+='License metadata: '+str(dist.metadata.get('License-Expression') or dist.metadata.get('License') or 'see distributed license')+'\n'
    files=[f for f in dist.files or [] if '.dist-info/' in str(f).replace('\\','/') and ('/licenses/' in str(f).replace('\\','/').lower() or Path(f).name.lower() in {'license','license.txt','copying','authors','authors.txt'})]
    for f in files:
        source=Path(dist.locate_file(f))
        if source.is_file():text+='\n'+str(f)+'\n'+source.read_text(encoding='utf-8',errors='replace')+'\n'
    if not files:raise RuntimeError('License file missing for '+name)
path.write_text(text,encoding='utf-8')
print('Pinned wheel license texts appended: 14 distributions')
