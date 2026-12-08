"""Bounded SSE framing and protocol accumulation; only public answer text is emitted."""
import codecs
import json
import time
from dataclasses import asdict
from uuid import uuid4
from .events import RunEvent


def decode_sse(chunks,check):
    decoder=codecs.getincrementaldecoder('utf-8')('strict');buffer='';lines=[];total=0
    for chunk in chunks:
        check();total+=len(chunk)
        if total>8*1024*1024:raise ValueError('Stream size limit exceeded')
        buffer+=decoder.decode(chunk)
        # CRLF and LF are both accepted; retain a trailing CR until its LF arrives.
        while '\n' in buffer:
            line,buffer=buffer.split('\n',1);line=line.removesuffix('\r')
            if not line:
                if lines:yield '\n'.join(lines);lines=[]
            elif line.startswith('data:'):lines.append(line[5:].removeprefix(' '))
        if len(buffer)>1_000_000:raise ValueError('SSE line limit exceeded')
    buffer+=decoder.decode(b'',final=True)
    if buffer or lines:raise ValueError('Incomplete SSE frame')


class Accumulator:
    def __init__(self,protocol):
        self.protocol=protocol;self.text='';self.usage={};self.done=False;self.stop=False;self.payload=None

    def feed(self,raw):
        if raw=='[DONE]':
            if self.protocol!='chat' or not self.stop:raise ValueError('Premature stream terminator')
            self.done=True;return ''
        p=json.loads(raw,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
        if not isinstance(p,dict) or p.get('error') or p.get('type')=='error':raise ValueError('Provider stream error')
        if self.done:return ''
        delta=''
        if self.protocol=='responses':
            kind=p.get('type','')
            if kind in {'response.failed','response.incomplete','response.refusal.delta','response.refusal.done'}:raise ValueError('Refused or incomplete stream')
            if kind=='response.output_text.delta':delta=p['delta']
            elif kind=='response.completed':
                self.payload=p['response'];self.done=True
                if self.payload.get('status')!='completed':raise ValueError('Response incomplete')
        elif self.protocol=='chat':
            if p.get('usage') is not None:self.usage=p['usage']
            choices=p.get('choices',[])
            if len(choices)>1:raise ValueError('Only a single answer is supported')
            if choices:
                c=choices[0]
                if c.get('index',0)!=0:raise ValueError('Unexpected choice index')
                d=c.get('delta',{})
                if self.stop and (d.get('content') or d.get('tool_calls')):raise ValueError('Text arrived after completion')
                if d.get('refusal') or d.get('tool_calls'):raise ValueError('Refusal or unexpected tool call')
                delta=d.get('content') or ''
                reason=c.get('finish_reason')
                if reason is not None:
                    if reason!='stop':
                        if isinstance(delta,str):self.text+=delta
                        raise ValueError('Stream truncated')
                    self.stop=True
        elif self.protocol=='anthropic':
            kind=p.get('type')
            if kind=='message_start':self.usage.update(p.get('message',{}).get('usage',{}))
            elif kind=='content_block_start':
                block=p.get('content_block',{})
                if block.get('type') in {'tool_use','refusal'}:raise ValueError('Unexpected tool or refusal')
                if block.get('type')=='text':delta=block.get('text','')
            elif kind=='content_block_delta':
                if p['delta'].get('type')=='text_delta':delta=p['delta'].get('text','')
                elif p['delta'].get('type')=='input_json_delta':raise ValueError('Unexpected tool call')
            elif kind=='message_delta':
                self.usage.update(p.get('usage',{}));reason=p.get('delta',{}).get('stop_reason')
                if reason is not None:
                    if reason not in {'end_turn','stop_sequence'}:raise ValueError('Stream incomplete')
                    self.stop=True
            elif kind=='message_stop':
                if not self.stop:raise ValueError('Missing successful stop reason')
                self.done=True
        else:
            if p.get('promptFeedback',{}).get('blockReason'):raise ValueError('Prompt blocked')
            self.usage.update(p.get('usageMetadata',{}));candidates=p.get('candidates',[])
            if len(candidates)>1:raise ValueError('Unexpected candidate count')
            if candidates:
                c=candidates[0]
                if c.get('index',0)!=0:raise ValueError('Unexpected candidate index')
                parts=c.get('content',{}).get('parts',[])
                if any('functionCall' in part for part in parts):raise ValueError('Unexpected tool call')
                delta=''.join(part.get('text','') for part in parts if not part.get('thought'))
                reason=c.get('finishReason')
                if reason is not None:
                    if reason!='STOP':raise ValueError('Stream incomplete')
                    self.stop=True;self.done=True
        if not isinstance(delta,str):raise ValueError('Invalid answer text')
        self.text+=delta
        return delta

    def finish(self):
        if not self.done:raise ValueError('Stream disconnected before completion')
        if self.protocol=='responses':return self.payload
        if self.protocol=='chat':return {'choices':[{'finish_reason':'stop','message':{'content':self.text}}],'usage':self.usage}
        if self.protocol=='anthropic':return {'stop_reason':'end_turn','content':[{'type':'text','text':self.text}],'usage':self.usage}
        return {'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':self.text}]}}],'usageMetadata':self.usage}


def stream_generate(client,config,prompt,context,*,schema=None,images=(),cancel=None,complete_structure=False):
    import httpx
    from .providers import AIError, _cancelled
    from .settings import ProviderConfig
    from datetime import datetime,timezone
    c=ProviderConfig.model_validate(config);start=time.monotonic();run=uuid4().hex;seq=0;attempt_id=None;finalized=False;status='failed';acc=None
    def event(kind,**payload):
        nonlocal seq
        seq+=1
        return RunEvent(run_id=run,task_id=run,seq=seq,kind=kind,stage='inference',payload=payload,monotonic_elapsed_s=time.monotonic()-start)
    def check():
        if _cancelled(cancel):raise AIError('Request cancelled')
        if time.monotonic()-start>=c.timeout_seconds:raise TimeoutError()
    yield event('queued',model=c.model,provider_id=c.id)
    try:
        check();url,headers,body=client._request(c,prompt,context,schema,images,complete_structure=complete_structure)
        if c.protocol=='gemini':url=url.replace(':generateContent',':streamGenerateContent')+'?alt=sse'
        else:body['stream']=True
        if c.protocol=='chat':body['stream_options']={'include_usage':True}
        reservation=client._reservation(c,body,images)
        if client.store:attempt_id=client.store.reserve_attempt(c.id,c.model,reservation)
        timeout=httpx.Timeout(c.timeout_seconds,connect=c.connect_timeout_seconds,read=min(c.read_timeout_seconds,c.timeout_seconds))
        with httpx.Client(transport=client.transport,proxy=c.proxy,trust_env=False,follow_redirects=False,timeout=timeout) as http:
            yield event('stage_started',message='正在等待服务端响应',attempt_id=attempt_id)
            with http.stream('POST',url,headers=headers,json=body) as response:
                yield event('stage_started',message='已收到服务端响应头')
                if not 200<=response.status_code<300:raise AIError('Provider rejected request',http_status=response.status_code)
                is_sse='text/event-stream' in response.headers.get('content-type','')
                if is_sse:
                    acc=Accumulator(c.protocol)
                    for raw in decode_sse(response.iter_bytes(),check):
                        check();delta=acc.feed(raw)
                        if delta:yield event('text_delta',text=delta)
                    payload=acc.finish()
                else:
                    yield event('warning',message='服务端返回完整响应模式，等待接收完成')
                    raw=bytearray()
                    for chunk in response.iter_bytes():
                        check();raw.extend(chunk)
                        if len(raw)>client.MAX_RESPONSE_BYTES:raise ValueError('Response limit')
                    payload=json.loads(raw)
        check();result=client._parse(c,payload,schema)
        if schema is not None and is_sse:
            from jsonschema import Draft202012Validator
            Draft202012Validator(schema).validate(result.data)
        check();client._record_result(c,result,attempt_id);finalized=True
        yield event('usage',**asdict(result.usage))
        yield event('terminal',status='completed',response=asdict(result))
    except Exception as error:
        try:cancel_requested=_cancelled(cancel)
        except TimeoutError:cancel_requested=False;status='timed_out'
        if cancel_requested:status='cancelled'
        elif isinstance(error,(TimeoutError,httpx.TimeoutException)) or time.monotonic()-start>=c.timeout_seconds:status='timed_out'
        from .diagnostics import safe_diagnostic,MESSAGES
        detail=safe_diagnostic(error)
        if status in {'cancelled','timed_out'}:
            detail.update(error_code='cancelled' if status=='cancelled' else 'timeout',message=MESSAGES['cancelled' if status=='cancelled' else 'timeout'])
        partial=acc.text[-100000:] if acc is not None and detail['error_code'] in {'output_limit','disconnected','timeout','connection'} else ''
        yield event('terminal',status=status,error_kind=type(error).__name__,partial_text=partial,**detail)
    finally:
        if client.store and attempt_id and not finalized:client.store.finish_attempt(attempt_id,status)
