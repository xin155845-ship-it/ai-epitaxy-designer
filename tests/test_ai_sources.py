import hashlib
import importlib
import io
import zipfile
import pytest
from PIL import Image


def api():
    return importlib.import_module('backend.app.ai.sources')


def archive(path, entries):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, content in entries.items(): z.writestr(name, content)
    return path


def test_text_units_digest_and_stable_provenance(tmp_path):
    p=tmp_path/'参数.txt'; p.write_text('密度1×10¹²cm⁻²\n宽度20nm',encoding='utf-8',newline='')
    chunks=api().read_source(p)
    assert chunks[0].text=='密度1×10¹²cm⁻²\n宽度20nm'
    assert chunks[0].page is None
    assert chunks[0].source_path==str(p.resolve())
    assert chunks[0].digest==hashlib.sha256(p.read_bytes()).hexdigest()
    assert chunks[0].id==api().read_source(p)[0].id


def test_docx_paragraphs_tables_and_xlsx_cell_types(tmp_path):
    doc=archive(tmp_path/'test.docx',{'word/document.xml':'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>20nm</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>300K</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>'})
    assert '20nm' in api().read_source(doc)[0].text
    assert '300K' in api().read_source(doc)[0].text
    xlsx=archive(tmp_path/'test.xlsx',{'xl/sharedStrings.xml':'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>密度</t></si></sst>','xl/worksheets/sheet1.xml':'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>cm⁻²</t></is></c><c r="C1" t="b"><v>1</v></c><c r="D1"><f>2+3</f><v>5</v></c></row></sheetData></worksheet>'})
    text=api().read_source(xlsx)[0].text
    assert all(v in text for v in ['密度','cm⁻²','TRUE','5'])


def test_malformed_archive_and_expansion_bomb_rejected(tmp_path):
    bad=tmp_path/'bad.docx';bad.write_bytes(b'bad zip')
    with pytest.raises(ValueError): api().read_source(bad)
    bomb=archive(tmp_path/'bomb.docx',{'word/document.xml':'a'*2_000_000})
    with pytest.raises(ValueError,match='limit|large|ratio|限制|过大'): api().read_source(bomb)


def test_file_size_and_nonpdf_page_selection_are_rejected(tmp_path):
    p=tmp_path/'large.txt'
    with p.open('wb') as f: f.truncate(33_000_000)
    with pytest.raises(ValueError): api().read_source(p)
    p.write_text('small')
    with pytest.raises(ValueError): api().read_source(p,pages=[1])


def test_image_validated_and_never_invented_ocr(tmp_path):
    p=tmp_path/'pixel.png';Image.new('RGB',(4,4)).save(p)
    assert api().image_data(p).startswith('data:image/png;base64,')
    chunk=api().read_source(p)[0]
    assert chunk.text=='' and chunk.kind=='image'
    assert chunk.metadata['ocr_performed'] is False
    p.write_bytes(b'not an image')
    with pytest.raises(ValueError): api().image_data(p)


def test_pdf_capability_is_explicit_when_missing(tmp_path):
    p=tmp_path/'test.pdf'; p.write_bytes(b'%PDF-1.4\n%%EOF')
    if importlib.util.find_spec('fitz') is None:
        with pytest.raises(api().SourceCapabilityError,match='PDF'): api().read_source(p,pages=[1])
    with pytest.raises(ValueError): api().read_source(p,pages=[0])

def test_xlsx_missing_cache_and_error_cells_are_explicit(tmp_path):
    xlsx=archive(tmp_path/'formula.xlsx',{'xl/worksheets/sheet1.xml':'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1"><f>SUM(B1:B2)</f></c><c r="B1" t="e"><v>#DIV/0!</v></c></row></sheetData></worksheet>'})
    text=api().read_source(xlsx)[0].text
    assert 'not calculated' in text and '#DIV/0!' in text


def test_docx_tabs_breaks_preserved(tmp_path):
    doc=archive(tmp_path/'layout.docx',{'word/document.xml':'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>20</w:t><w:tab/><w:t>nm</w:t><w:br/><w:t>300K</w:t></w:r></w:p></w:body></w:document>'})
    assert api().read_source(doc)[0].text=='20\tnm\n300K'


def test_pdf_selected_page_provenance_and_render(tmp_path):
    fitz=pytest.importorskip('fitz')
    p=tmp_path/'two.pdf';doc=fitz.open()
    doc.new_page().insert_text((30,30),'first 20nm')
    doc.new_page().insert_text((30,30),'second 300K')
    doc.save(p);doc.close()
    chunks=api().read_source(p,pages=[2])
    assert len(chunks)==1 and chunks[0].page==2
    assert 'second 300K' in chunks[0].text and 'first' not in chunks[0].text
    assert api().render_pdf_page(p,2).startswith('data:image/png;base64,')
    with pytest.raises(ValueError):api().read_source(p,pages=[3])


def test_xml_entities_and_malformed_shared_string_rejected(tmp_path):
    evil=archive(tmp_path/'entity.docx',{'word/document.xml':'<!DOCTYPE r [<!ENTITY x "secret">]><r>&x;</r>'})
    with pytest.raises(ValueError):api().read_source(evil)
    malformed=archive(tmp_path/'bad.xlsx',{'xl/worksheets/sheet1.xml':'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c t="s"><v>not-an-index</v></c></row></sheetData></worksheet>'})
    with pytest.raises(ValueError):api().read_source(malformed)

def test_ooxml_missing_document_parts_rejected(tmp_path):
    for extension,entries in [('docx',{'word/document.xml':'<wrong/>'}),('xlsx',{'xl/sharedStrings.xml':'<sst/>'})]:
        p=archive(tmp_path/('empty.'+extension),entries)
        with pytest.raises(ValueError):api().read_source(p)

def test_docx_formatted_unit_superscripts_are_retained(tmp_path):
    doc=archive(tmp_path/'units.docx',{'word/document.xml':'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>1cm</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>-2</w:t></w:r><w:r><w:t> O</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="subscript"/></w:rPr><w:t>2</w:t></w:r></w:p></w:body></w:document>'})
    assert api().read_source(doc)[0].text=='1cm⁻² O₂'


def test_xlsx_negative_shared_index_does_not_read_wrong_value(tmp_path):
    xlsx=archive(tmp_path/'negative.xlsx',{'xl/sharedStrings.xml':'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>unrelated</t></si></sst>','xl/worksheets/sheet1.xml':'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c t="s"><v>-1</v></c></row></sheetData></worksheet>'})
    with pytest.raises(ValueError):api().read_source(xlsx)
