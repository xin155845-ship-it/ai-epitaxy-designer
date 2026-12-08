"""Bounded, local-only readers. PDF page numbers are 1-based; OOXML has no pages."""
from __future__ import annotations
import base64
from dataclasses import dataclass, field
import hashlib
from io import BytesIO
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

MAX_BYTES=32_000_000
MAX_TEXT=2_000_000
MAX_CHUNKS=1000

class SourceCapabilityError(ValueError):
    """An optional local reader is unavailable; no hidden download is attempted."""

@dataclass(frozen=True)
class SourceChunk:
    id: str
    title: str
    source_path: str
    page: int | None
    text: str
    digest: str
    kind: str='text'
    metadata: dict=field(default_factory=dict)


def _file(path):
    p=Path(path).expanduser().resolve(strict=True)
    if not p.is_file() or p.stat().st_size>MAX_BYTES: raise ValueError('Source file too large or not a file')
    data=p.read_bytes()
    if len(data)>MAX_BYTES: raise ValueError('Source file too large')
    return p,data


def _chunks(p,data,parts,kind='text'):
    digest=hashlib.sha256(data).hexdigest();result=[];total=0
    for page,text,meta in parts:
        total+=len(text)
        if total>MAX_TEXT: raise ValueError('Extracted text exceeds limit')
        for offset in range(0,max(1,len(text)),16000):
            id=hashlib.sha256(f'{p}\0{digest}\0{page}\0{offset}\0{len(result)}'.encode()).hexdigest()
            result.append(SourceChunk(id,p.name,str(p),page,text[offset:offset+16000],digest,kind,dict(meta,offset=offset)))
            if len(result)>MAX_CHUNKS: raise ValueError('Too many source chunks')
    return result


def _xml(z,name):
    data=z.read(name)
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper(): raise ValueError('XML entities are not permitted')
    return ET.fromstring(data)


def _office(data,suffix):
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            infos=z.infolist()
            if len(infos)>2000 or sum(i.file_size for i in infos)>64_000_000: raise ValueError('ZIP expansion limit')
            if any(i.file_size>16_000_000 or (i.file_size>1_000_000 and i.file_size/max(1,i.compress_size)>200) for i in infos): raise ValueError('ZIP expansion ratio limit')
            if len({i.filename for i in infos})!=len(infos): raise ValueError('Duplicate ZIP entries')
            if suffix=='.docx':
                ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
                root=_xml(z,'word/document.xml')
                if root.tag!='{'+ns['w']+'}document' or root.find('w:body',ns) is None:raise ValueError('Malformed DOCX document body')
                def paragraph_text(p):
                    values=[]
                    for run in p.findall('.//w:r',ns):
                        align=run.find('w:rPr/w:vertAlign',ns)
                        mode=align.get('{'+ns['w']+'}val') if align is not None else None
                        for element in run.iter():
                            tag=element.tag.rsplit('}',1)[-1]
                            if tag=='t':
                                value=element.text or ''
                                if mode in ('superscript','subscript'):
                                    mapping='⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺⁽⁾' if mode=='superscript' else '₀₁₂₃₄₅₆₇₈₉₋₊₍₎'
                                    value=value.translate(str.maketrans('0123456789-+()',mapping))
                                values.append(value)
                            elif tag=='tab':values.append('\t')
                            elif tag in ('br','cr'):values.append('\n')
                    return ''.join(values)
                text='\n'.join(paragraph_text(p) for p in root.findall('.//w:p',ns))
                return [(None,text,{'pagination':'unavailable','format':'docx'})]
            ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            strings=[]
            if 'xl/sharedStrings.xml' in z.namelist(): strings=[''.join(x.itertext()) for x in _xml(z,'xl/sharedStrings.xml').findall('s:si',ns)]
            sheets=sorted(i.filename for i in infos if i.filename.startswith('xl/worksheets/') and i.filename.endswith('.xml'))
            if not sheets:raise ValueError('XLSX has no worksheets')
            if len(sheets)>100: raise ValueError('Worksheet limit')
            parts=[]
            for sheet in sheets:
                rows=[]
                for row in _xml(z,sheet).findall('.//s:sheetData/s:row',ns):
                    cells=[]
                    for c in row.findall('s:c',ns):
                        value=c.findtext('s:v','',ns);typ=c.get('t','n')
                        if typ=='s':
                            index=int(value)
                            if not 0<=index<len(strings):raise ValueError('Invalid shared string index')
                            value=strings[index]
                        elif typ=='inlineStr': value=''.join(c.find('s:is',ns).itertext())
                        elif typ=='b': value={'1':'TRUE','0':'FALSE'}[value]
                        if c.find('s:f',ns) is not None and c.find('s:v',ns) is None:value='[not calculated: formula has no cached value]'
                        cells.append(f'{c.get("r", "?")}={value}')
                    rows.append('\t'.join(cells))
                parts.append((None,'\n'.join(rows),{'sheet':sheet,'formula_values':'cached only'}))
            return parts
    except (zipfile.BadZipFile,KeyError,ET.ParseError,IndexError,TypeError,RuntimeError) as exc:
        raise ValueError('Malformed OOXML source') from exc


def _pdf(data):
    try: import fitz
    except ImportError as exc: raise SourceCapabilityError('PDF support unavailable: install packaged PyMuPDF capability') from exc
    try:
        doc=fitz.open(stream=data,filetype='pdf')
        if doc.needs_pass: doc.close();raise ValueError('Encrypted PDF requires an unlocked local copy')
        return doc
    except Exception as exc: raise ValueError('Malformed or unsupported PDF') from exc


def _pages(pages):
    if pages is None:return None
    values=list(pages)
    if not values or len(values)>200 or any(type(x) is not int or x<1 for x in values): raise ValueError('Select 1-based PDF pages, maximum 200')
    return list(dict.fromkeys(values))


def read_source(path,*,pages=None):
    """Read only this explicit file. No OCR, external links, recursive discovery or HTTP."""
    selected=_pages(pages);p,data=_file(path);suffix=p.suffix.lower()
    if selected is not None and suffix!='.pdf': raise ValueError('Page selection is PDF-only')
    if suffix in ('.txt','.md','.csv','.tsv'):
        try: text=data.decode('utf-8-sig')
        except UnicodeDecodeError:
            try: text=data.decode('gb18030')
            except UnicodeDecodeError as exc: raise ValueError('Unsupported text encoding') from exc
        return _chunks(p,data,[(None,text,{'format':suffix[1:]})])
    if suffix in ('.docx','.xlsx'): return _chunks(p,data,_office(data,suffix))
    if suffix=='.pdf':
        with _pdf(data) as doc:
            selected=selected if selected is not None else list(range(1,min(doc.page_count,200)+1))
            if pages is None and doc.page_count>200: raise ValueError('Select at most 200 PDF pages')
            if any(x>doc.page_count for x in selected): raise ValueError('PDF page out of range')
            return _chunks(p,data,[(n,doc[n-1].get_text(),{'format':'pdf','ocr_performed':False}) for n in selected])
    if suffix in ('.png','.jpg','.jpeg','.webp'):
        image_data(p)
        return _chunks(p,data,[(None,'',{'ocr_performed':False})],'image')
    raise SourceCapabilityError('Unsupported source format')


def image_data(path):
    """Validate selected raster locally and encode it; this does not send it anywhere."""
    from PIL import Image
    p,data=_file(path)
    if len(data)>8_000_000:raise ValueError('Image exceeds size limit')
    try:
        with Image.open(BytesIO(data)) as im:
            if im.format not in ('PNG','JPEG','WEBP') or im.width*im.height>25_000_000:raise ValueError('Unsupported or oversized image')
            mime={'PNG':'png','JPEG':'jpeg','WEBP':'webp'}[im.format];im.verify()
    except Exception as exc:raise ValueError('Invalid image') from exc
    return f'data:image/{mime};base64,'+base64.b64encode(data).decode('ascii')


def render_pdf_page(path,page):
    _pages([page]);p,data=_file(path)
    with _pdf(data) as doc:
        if page>doc.page_count:raise ValueError('PDF page out of range')
        selected=doc[page-1]
        if selected.rect.width*selected.rect.height>10_000_000:raise ValueError('PDF page dimensions exceed limit')
        raw=selected.get_pixmap().tobytes('png')
        if len(raw)>8_000_000:raise ValueError('Rendered PDF page exceeds limit')
        return 'data:image/png;base64,'+base64.b64encode(raw).decode('ascii')
