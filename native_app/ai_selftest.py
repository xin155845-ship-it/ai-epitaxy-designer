"""Opt-in release QA using a bounded loopback service and the real native AI path.

Never contacts cloud providers or mutates the user's provider settings. Fixtures
are explicitly synthetic inputs; all numerical outputs are locally calculated.
"""
import io
import json
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4


def run_ai_selftest(app, window, path):
    from PySide6 import QtCore
    from backend.app.ai.settings import AISettingsStore, ProviderConfig
    from backend.app.ai.providers import AIClient
    from backend.app.ai.assistant import Assistant
    from backend.app.ai.audit import AuditStore
    from backend.app.ai.knowledge import KnowledgeStore
    from backend.app.design.search import template
    from native_app.model import Document
    from native_app.dialogs.ai_sources import AISourcesDialog
    from native_app.dialogs.ai_research import AIResearchDialog
    from backend.app.ai.reporting import export_report
    folder=Path(path).parent;folder.mkdir(parents=True,exist_ok=True)
    qa=folder/('ai-private-'+uuid4().hex);qa.mkdir()
    panel=window.ai_panel
    original_doc=window.doc
    fields=('settings','client','assistant','knowledge','audit','history','pending','sources','images','explanation','explanation_context','_request_context','_document_session_id')
    original={key:getattr(panel,key) for key in fields}
    visible=panel.isVisible(); original_tab=window.tabs.currentWidget()
    prompt=panel.prompt.toPlainText();original_scope=panel.scope.currentIndex()
    original_profile=panel.profiles.currentData();original_level=panel.level.currentIndex()
    original_request_profile=getattr(panel,'_request_profile',None)
    old_research=getattr(window,'ai_research_result',None)
    replies=[];requests=[];received=threading.Event();release=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert 'Authorization' not in self.headers
            requests.append(body)
            payload,delayed=replies.pop(0)
            received.set()
            if delayed and not release.wait(8):
                self.send_error(504);return
            result={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(payload)}}]}
            data=json.dumps(result).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers()
            try:self.wfile.write(data)
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    report={'success':False,'steps':[],'endpoint_scope':'ephemeral loopback only','cloud_credentials_verified':False}
    def wait(predicate,seconds=65):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        assert predicate(),'AI self-test wait timed out: '+panel.output.toPlainText()
    def idle():return panel.work is None and panel.pool.activeThreadCount()==0
    def request(button,payload,delayed=False):
        received.clear();release.clear();replies.append((payload,delayed));button.click()
        if delayed:wait(received.is_set,35)
        else:wait(idle)
    def proposal(operations,title):return dict(title=title,summary='Explicit synthetic QA fixture',operations=operations,questions=[],assumptions=[],sources=[])
    research=None;sources_dialog=None
    try:
        settings=AISettingsStore(qa/'settings.json')
        settings.profiles=[ProviderConfig(name='Release QA loopback',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='controlled-fixture',auth_kind='none',output_mode='json_object',timeout_seconds=60,connect_timeout_seconds=30,read_timeout_seconds=30)]
        settings.budgets={'max_calls':4};settings.save()
        panel.settings=settings;panel.client=AIClient(settings);panel.assistant=Assistant(panel.client)
        panel.audit=AuditStore(qa/'audit.sqlite3');panel.knowledge=KnowledgeStore(qa/'knowledge.sqlite3')
        panel.history=[];panel.sources=[];panel.images=[];panel.pending=None
        window.doc=Document(template());window.refresh();panel.reload_profiles();panel.scope.setCurrentIndex(0);panel.level.setCurrentIndex(0);panel.show()
        layers=[dict(material='AlGaAs',al_fraction=.3,thickness_nm=20)]
        for i in range(3):
            layers.append(dict(material='GaAs',thickness_nm=8))
            if i<2:layers.append(dict(material='AlGaAs',al_fraction=.3,thickness_nm=3))
        layers.append(dict(material='AlGaAs',al_fraction=.3,thickness_nm=20))
        create=proposal([dict(op='create_structure',layers=layers)],'Three-well QA structure')
        before=window.doc.project.model_dump()
        panel.generation_target.setCurrentIndex(panel.generation_target.findData('numerical'))
        panel.prompt.setPlainText('Generate three 8nm wells, 3nm internal barriers and 20nm outer barriers. Al=0.3.')
        request(panel.generate_structure,create)
        assert panel.pending and panel.adopt.isEnabled(),panel.output.toPlainText()
        assert window.doc.project.model_dump()==before
        panel.adopt.click();assert len(window.doc.project.structure.layers)==7
        assert sum(l.thickness_nm for l in window.doc.project.structure.layers)==70
        window.history(False);assert len(window.doc.project.structure.layers)==3
        window.history(True);assert len(window.doc.project.structure.layers)==7
        report.update(layers=7,total_thickness_nm=sum(l.thickness_nm for l in window.doc.project.structure.layers))
        report['steps'].append('actual loopback AIClient + native generation button + proposal preview/adopt + undo/redo')
        window.layers.selectRow(3);identifier=window.doc.project.structure.layers[3].id
        fill=proposal([dict(op='set_layer',layer_id=identifier,changes={'donors_cm3':1e16}),dict(op='set_electrostatics',changes={'mode':'external_potential'}),dict(op='set_simulation',changes={'grid_scheme':'aligned_fv','dz_nm':.2,'heavy_holes':False,'refine_check':True,'domain_check':False})],'Fill charge and grid')
        panel.prompt.setPlainText('Set selected well donors=1e16cm^-3; fixed charge external potential, aligned grid 0.2nm.')
        request(panel.fill_parameters,fill)
        assert panel.pending and panel.adopt.isEnabled(),panel.output.toPlainText()
        panel.adopt.click();assert window.doc.project.structure.layers[3].donors_cm3==1e16
        panel.check_and_calculate();wait(lambda:window.job is None and window.pool.activeThreadCount()==0)
        assert window.current_result(),getattr(window,'last_diagnostic',None)
        assert window.doc.result['electrostatics']['mode']=='external_potential'
        assert any(abs(v)>0 for v in window.doc.result['electrostatics']['potential_v'])
        audit=panel.audit.list(window.doc.project.id);assert len(audit)==2
        window.save()
        from backend.app.storage import store
        assert len(store.load(window.doc.project.id).structure.layers)==7
        report.update(fill_success=True,audit_records=len(audit),ai_grid_points=window.doc.result['diagnostics']['grid_points'])
        window.tabs.setCurrentWidget(window.levels);window.fit_plots();app.processEvents()
        screenshot=folder/'ai-structure.png';assert window.grab().save(str(screenshot))
        report['screenshot']=str(screenshot)
        report['steps'].append('native fill button + real fixed-charge Poisson + grid + persisted adoption audit and project')
        panel.discard();baseline=window.doc.project.model_dump()
        request(panel.fill_parameters,fill,True);panel.cancel_button.click();release.set();wait(idle)
        assert window.doc.project.model_dump()==baseline and not panel.adopt.isEnabled()
        report['cancel_discarded']=True
        request(panel.fill_parameters,fill,True)
        window.doc.edit_layer(3,thickness_nm=8.1);window.refresh();release.set();wait(idle)
        assert not panel.adopt.isEnabled() and '过期' in panel.output.toPlainText()
        window.history(False);assert window.current_result()
        report['stale_discarded']=True
        assert len(requests)==4 and settings.attempt_totals['calls']==4
        panel.fill_parameters.click();wait(idle);assert len(requests)==4
        report['budget_blocked']=True
        report['steps'].append('delayed actual HTTP cancellation and stale-output discard + persisted four-call budget')
        import fitz
        pdf=qa/'synthetic-two-page-fixture.pdf'
        with fitz.open() as doc:
            for text in ('QA synthetic source: three 8nm GaAs wells.','QA synthetic source: 3nm barriers, Al fraction 0.3.'):
                page=doc.new_page();page.insert_text((50,80),text)
            doc.save(pdf)
        sources_dialog=AISourcesDialog(window,project_id=window.doc.project.id,store=panel.knowledge)
        chunks=sources_dialog.add_file(pdf,pages=[1,2]);assert sorted(c.page for c in chunks)==[1,2]
        sources_dialog.show();sources_dialog.source_list.setCurrentRow(1);sources_dialog.preview_image();app.processEvents()
        assert not sources_dialog.image_preview.pixmap().isNull()
        for row in range(sources_dialog.source_list.count()):sources_dialog.source_list.item(row).setCheckState(QtCore.Qt.CheckState.Checked)
        sources_dialog.select_for_context();assert len(sources_dialog.selected_sources)==2 and sources_dialog.selected_images==[]
        panel.sources=list(sources_dialog.selected_sources)
        assert sources_dialog.grab().save(str(folder/'ai-pdf-sources.png'));sources_dialog.close()
        report['pdf_pages']=sorted(c.page for c in chunks)
        report['steps'].append('real two-page local PDF import + native original-page preview + explicit source-only selection')
        research=AIResearchDialog(window)
        plan=dict(mode='search',variables=[dict(key='well_width',scope='layer',layer_id=identifier,field='thickness_nm',lower=7.9,upper=8.1,unit='nm')],objectives=[dict(metric='electron_energy_ev',target=window.doc.result['electrons'][0]['energy_ev'],scale=.01)],max_evaluations=8,seed=7,sampling='grid',timeout_seconds=45)
        research.load_plan(plan);research.show();research.run_button.click()
        wait(lambda:not research.manager.pending_count and research.manager.pool.activeThreadCount()==0,55)
        assert research.result,research.status.text()
        assert 0<research.result['solver_calls']<=8
        assert any(e['status']=='success' for e in research.result['evaluations'])
        assert research.grab().save(str(folder/'ai-research.png'))
        research.export_history(folder/'ai-research.json')
        report['research_solver_calls']=research.result['solver_calls']
        research.close()
        report['steps'].append('native finite-budget research + actual local solver evaluations + original research history export')
        data=export_report(window.doc.project,window.doc.result,sources=panel.sources,history=audit,research=research.result)
        target=folder/'ai-report.zip';target.write_bytes(data)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert {'report.docx','project.json','subbands.csv','electrostatics.csv','research.json'}<=set(z.namelist())
            with zipfile.ZipFile(io.BytesIO(z.read('report.docx'))) as docx:assert b'<w:t' in docx.read('word/document.xml')
            assert json.loads(z.read('project.json'))['structure']['layers'][3]['donors_cm3']==1e16
        report['report_zip']=str(target)
        report['steps'].append('editable DOCX reproduction ZIP + actual original numerical CSV + selected source manifest')
        report.update(success=True,request_count=len(requests),settings_path=str(settings.path))
    except Exception:
        import traceback
        report['error']=traceback.format_exc()
    finally:
        release.set();panel.cancel()
        wait(idle,15)
        if research is not None:research.close()
        if sources_dialog is not None:sources_dialog.close()
        server.shutdown();server.server_close();thread.join(2)
        window.doc=original_doc
        for key,value in original.items():setattr(panel,key,value)
        window.ai_research_result=old_research
        panel.reload_profiles();panel.prompt.setPlainText(prompt);panel.scope.setCurrentIndex(original_scope);panel.level.setCurrentIndex(original_level)
        index=panel.profiles.findData(original_profile)
        if index>=0:panel.profiles.setCurrentIndex(index)
        if original_request_profile is None:
            if hasattr(panel,'_request_profile'):del panel._request_profile
        else:panel._request_profile=original_request_profile
        window.refresh();window.tabs.setCurrentWidget(original_tab);panel.setVisible(visible)
        (folder/'ai-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report
