"""Explicit, bounded synchronous REST adapters. Constructing a client never calls a model."""
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote
import httpx
from .settings import ProviderConfig


class AIError(ValueError):
    """Safe UI-facing error: never includes a remote body or transport URL."""
    def __init__(self,message,*,code='request_failed',http_status=None,public_text=''):
        super().__init__(message);self.code=code;self.http_status=http_status;self.public_text=public_text


@dataclass(frozen=True)
class AIUsage:
    input_tokens: int | None = 0
    output_tokens: int | None = 0


@dataclass(frozen=True)
class AIResponse:
    text: str
    data: dict | None
    usage: AIUsage
    model: str
    provider_id: str


def _cancelled(cancel):
    return cancel is not None and (cancel.is_set() if hasattr(cancel,'is_set') else cancel())


class AIClient:
    MAX_RESPONSE_BYTES = 2_000_000

    def __init__(self, store=None, *, transport=None, key_getter=None,analysis_mode=False):
        self.store=store
        self.transport=transport
        self.key_getter=key_getter or (store.get_secret if store is not None else lambda _: '')
        self.event_callback=None
        self.analysis_mode=analysis_mode

    def stream_generate(self,config,prompt,context,*,schema=None,images=(),cancel=None,complete_structure=False):
        from .streaming import stream_generate
        yield from stream_generate(self,config,prompt,context,schema=schema,images=images,cancel=cancel,
                                   complete_structure=complete_structure)

    def _reservation(self,c,body,images):
        if self.store and self.store.budgets.get('max_estimated_cost') is not None:
            if c.input_token_price is None or c.output_token_price is None or images:
                raise AIError('Known token prices and text-only requests required for cost budget')
        if c.input_token_price is not None and c.output_token_price is not None and not images:
            return len(json.dumps(body,ensure_ascii=False).encode())*c.input_token_price+c.max_output_tokens*c.output_token_price
        return None

    def _record_result(self,c,result,attempt_id):
        if self.store is None:return
        estimated=None
        if c.input_token_price is not None and c.output_token_price is not None and result.usage.input_tokens is not None and result.usage.output_tokens is not None:
            estimated=result.usage.input_tokens*c.input_token_price+result.usage.output_tokens*c.output_token_price
        self.store.record_usage({'provider_id':c.id,'model':c.model,'input_tokens':result.usage.input_tokens,'output_tokens':result.usage.output_tokens,'estimated_cost':estimated,'timestamp':datetime.now(timezone.utc).isoformat(),'status':'success'},attempt_id=attempt_id)

    def _request(self,c,prompt,context,schema,images,tool_probe=False,*,complete_structure=False):
        if len(prompt)>100_000:
            raise AIError('Prompt size limit exceeded')
        # JSON-object/text compatible providers do not receive response_format's
        # schema. They still need the actual contract, not just a Python type name.
        if schema is not None and c.output_mode!='json_schema':
            if not isinstance(schema,dict):raise AIError('Expected a JSON object schema')
            contract=json.dumps(schema,ensure_ascii=False,allow_nan=False)
            prompt+='\nReturn only a JSON object matching this output contract:\n'+contract
            if len(prompt)>100_000:raise AIError('Prompt and output contract size limit exceeded')
        if images and not c.vision:
            raise AIError('This profile has no enabled image capability')
        if len(images)>8:
            raise AIError('Image count limit exceeded')
        from .upload_fields import public_upload_value
        context_text=json.dumps(public_upload_value(context),ensure_ascii=False,allow_nan=False)
        if len(context_text)>500_000:
            raise AIError('Context size limit exceeded')
        pictures=[]
        import base64
        for image in images:
            if not isinstance(image,str) or len(image)>8_000_000 or not image.startswith(('data:image/png;base64,','data:image/jpeg;base64,','data:image/webp;base64,')):
                raise AIError('Only bounded PNG/JPEG/WebP data images are accepted')
            mime,encoded=image[5:].split(';base64,',1)
            try:
                base64.b64decode(encoded,validate=True)
            except ValueError:
                raise AIError('Invalid image encoding') from None
            pictures.append((image,mime,encoded))
        if schema is not None and c.output_mode=='json_schema' and not isinstance(schema,dict):
            raise AIError('Expected a JSON object schema')
        try:
            extra_headers=self.store.headers_for(c) if self.store is not None else c.extra_headers
        except ValueError:
            raise AIError('Custom headers require confirmation for changed endpoint') from None
        headers={'Content-Type':'application/json',**extra_headers}
        key=self.key_getter(c.id)
        if not isinstance(key,str) or not key.isascii() or any(ord(v)<32 or ord(v)==127 for v in key):
            raise AIError('Invalid authentication value')
        if key and c.auth_kind!='none':
            name={'bearer':'Authorization','api-key':'api-key','x-api-key':'x-api-key','gemini':'x-goog-api-key'}[c.auth_kind]
            headers[name]='Bearer '+key if c.auth_kind=='bearer' else key
        # No ambient credentials, redirects or provider fallback.
        if c.protocol=='responses':
            content=[{'type':'input_text','text':context_text}]+[{'type':'input_image','image_url':v[0]} for v in pictures]
            body={'model':c.model,'instructions':prompt,'input':[{'role':'user','content':content}],'max_output_tokens':c.max_output_tokens}
            if c.output_mode=='json_schema' and schema is not None:
                body['text']={'format':{'type':'json_schema','name':'result','schema':schema,'strict':True}}
            elif c.output_mode=='json_object':
                body['text']={'format':{'type':'json_object'}}
            path='/responses'
        elif c.protocol=='chat':
            content=[{'type':'text','text':context_text}]+[{'type':'image_url','image_url':{'url':v[0]}} for v in pictures]
            body={'model':c.model,'messages':[{'role':'system','content':prompt},{'role':'user','content':content}],'max_tokens':c.max_output_tokens}
            # Reserve the configured output budget for public analysis or complete layer JSON.
            from urllib.parse import urlsplit
            if (self.analysis_mode or complete_structure) and urlsplit(c.base_url).hostname=='api.deepseek.com' and c.model in {'deepseek-flash','deepseek-v4-pro'}:
                body['thinking']={'type':'disabled'}
            if c.output_mode=='json_schema' and schema is not None:
                body['response_format']={'type':'json_schema','json_schema':{'name':'result','schema':schema,'strict':True}}
            elif c.output_mode=='json_object':
                body['response_format']={'type':'json_object'}
            path='/chat/completions'
        elif c.protocol=='anthropic':
            if c.output_mode=='json_object':
                raise AIError('Anthropic JSON-object mode is unsupported; choose schema or text')
            headers['anthropic-version']='2023-06-01'
            content=[{'type':'text','text':context_text}]+[{'type':'image','source':{'type':'base64','media_type':v[1],'data':v[2]}} for v in pictures]
            body={'model':c.model,'system':prompt,'messages':[{'role':'user','content':content}],'max_tokens':c.max_output_tokens}
            if c.output_mode=='json_schema' and schema is not None:
                body['output_config']={'format':{'type':'json_schema','schema':schema}}
            path='/messages'
        else:
            body={'systemInstruction':{'parts':[{'text':prompt}]},'contents':[{'role':'user','parts':[{'text':context_text}]+[{'inlineData':{'mimeType':v[1],'data':v[2]}} for v in pictures]}], 'generationConfig':{'maxOutputTokens':c.max_output_tokens}}
            if c.output_mode!='text':
                body['generationConfig']['responseMimeType']='application/json'
            if c.output_mode=='json_schema' and schema is not None:
                body['generationConfig']['responseJsonSchema']=schema
            path='/models/'+quote(c.model,safe='')+':generateContent'
        if tool_probe:
            parameters={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}
            tool={'name':'epitaxy_noop','description':'Capability probe only. No operation is executed.'}
            if c.protocol=='responses':
                body['tools']=[dict(tool,type='function',parameters=parameters,strict=True)]
                body['tool_choice']={'type':'function','name':'epitaxy_noop'}
                body['parallel_tool_calls']=False
            elif c.protocol=='chat':
                body['tools']=[{'type':'function','function':dict(tool,parameters=parameters,strict=True)}]
                body['tool_choice']={'type':'function','function':{'name':'epitaxy_noop'}}
                body['parallel_tool_calls']=False
            elif c.protocol=='anthropic':
                body['tools']=[dict(tool,input_schema=parameters)]
                body['tool_choice']={'type':'tool','name':'epitaxy_noop','disable_parallel_tool_use':True}
            else:
                body['tools']=[{'functionDeclarations':[dict(tool,parametersJsonSchema=parameters)]}]
                body['toolConfig']={'functionCallingConfig':{'mode':'ANY','allowedFunctionNames':['epitaxy_noop']}}
        return c.base_url+path,headers,body

    def probe_tools(self,config,*,cancel=None):
        """Explicit metered native argument probe; never executes or dispatches a tool."""
        c=ProviderConfig.model_validate(config).model_copy(update={'output_mode':'text'})
        return self.generate(c,'Call epitaxy_noop exactly once with ok=true. This is only an argument capability test; no action will execute.',{},cancel=cancel,_tool_probe=True)

    def _parse_tool_probe(self,c,payload):
        try:
            if not isinstance(payload,dict):
                raise AIError('Invalid tool probe response')
            if c.protocol=='responses':
                if payload.get('status')!='completed' or payload.get('error'):
                    raise AIError('Tool probe refused or incomplete')
                output=payload['output']
                if any(v.get('type') not in {'function_call','reasoning'} for v in output):
                    raise AIError('Unexpected tool probe output')
                calls=[v for v in output if v.get('type')=='function_call']
                usage=payload.get('usage',{}); inp=usage.get('input_tokens'); out=usage.get('output_tokens')
                if len(calls)!=1:
                    raise AIError('Expected exactly one native tool call')
                name=calls[0].get('name'); args=calls[0].get('arguments')
            elif c.protocol=='chat':
                choices=payload['choices']
                if len(choices)!=1 or choices[0].get('finish_reason')!='tool_calls':
                    raise AIError('Tool probe refused or truncated')
                message=choices[0]['message']; calls=message.get('tool_calls',[])
                if message.get('refusal') or len(calls)!=1 or calls[0].get('type')!='function':
                    raise AIError('Expected exactly one native tool call')
                name=calls[0]['function'].get('name'); args=calls[0]['function'].get('arguments')
                usage=payload.get('usage',{}); inp=usage.get('prompt_tokens'); out=usage.get('completion_tokens')
            elif c.protocol=='anthropic':
                if payload.get('stop_reason')!='tool_use':
                    raise AIError('Tool probe refused or truncated')
                calls=[v for v in payload['content'] if v.get('type')=='tool_use']
                if len(calls)!=1:
                    raise AIError('Expected exactly one native tool call')
                name=calls[0].get('name'); args=calls[0].get('input')
                usage=payload.get('usage',{}); inp=usage.get('input_tokens'); out=usage.get('output_tokens')
            else:
                candidates=payload['candidates']
                if len(candidates)!=1 or candidates[0].get('finishReason')!='STOP' or payload.get('promptFeedback',{}).get('blockReason'):
                    raise AIError('Tool probe refused or truncated')
                calls=[v['functionCall'] for v in candidates[0]['content']['parts'] if 'functionCall' in v]
                if len(calls)!=1:
                    raise AIError('Expected exactly one native tool call')
                name=calls[0].get('name'); args=calls[0].get('args')
                usage=payload.get('usageMetadata',{}); inp=usage.get('promptTokenCount'); out=usage.get('candidatesTokenCount')
            if c.protocol in {'responses','chat'}:
                if not isinstance(args,str):
                    raise AIError('Invalid native argument encoding')
                def unique(pairs):
                    result={}
                    for key,value in pairs:
                        if key in result:
                            raise ValueError('Duplicate argument')
                        result[key]=value
                    return result
                args=json.loads(args,object_pairs_hook=unique)
            if name!='epitaxy_noop' or not isinstance(args,dict) or set(args)!={'ok'} or args['ok'] is not True:
                raise AIError('Tool probe arguments must be exactly ok=true')
            if any(v is not None and (type(v) is not int or v<0) for v in (inp,out)):
                raise AIError('Invalid tool probe usage counters')
            return AIResponse('{"ok":true}',{'ok':True},AIUsage(inp,out),c.model,c.id)
        except (KeyError,IndexError,TypeError,ValueError,AttributeError) as exc:
            if isinstance(exc,AIError):
                raise
            raise AIError('Invalid native tool probe response') from None

    def _parse(self,c,payload,schema):
        try:
            if not isinstance(payload,dict):
                raise AIError('Invalid provider response object')
            if c.protocol=='responses':
                if payload.get('status') not in {None,'completed'} or payload.get('error'):
                    raise AIError('Provider response incomplete or failed')
                parts=[part for row in payload.get('output',[]) for part in row.get('content',[])]
                if any(part.get('type')=='refusal' for part in parts):
                    raise AIError('Provider refused the request')
                text=''.join(part.get('text','') for part in parts if part.get('type')=='output_text')
                usage=payload.get('usage',{}); inp=usage.get('input_tokens'); out=usage.get('output_tokens')
            elif c.protocol=='chat':
                choice=payload['choices'][0]; message=choice['message']
                if choice.get('finish_reason')!='stop' or message.get('refusal'):
                    raise AIError('Provider refused or truncated the response')
                text=message.get('content','')
                usage=payload.get('usage',{}); inp=usage.get('prompt_tokens'); out=usage.get('completion_tokens')
            elif c.protocol=='anthropic':
                if payload.get('stop_reason') not in {'end_turn','stop_sequence'}:
                    raise AIError('Provider refused or truncated the response')
                text=''.join(v.get('text','') for v in payload.get('content',[]) if v.get('type')=='text')
                usage=payload.get('usage',{}); inp=usage.get('input_tokens'); out=usage.get('output_tokens')
            else:
                candidate=payload['candidates'][0]
                if candidate.get('finishReason')!='STOP' or payload.get('promptFeedback',{}).get('blockReason'):
                    raise AIError('Provider refused or truncated the response')
                text=''.join(v.get('text','') for v in candidate['content']['parts'] if not v.get('thought'))
                usage=payload.get('usageMetadata',{}); inp=usage.get('promptTokenCount'); out=usage.get('candidatesTokenCount')
            if not isinstance(text,str) or not text.strip():
                raise AIError('Provider returned empty text')
            data=None
            if schema is not None:
                data=json.loads(text,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                if not isinstance(data,dict):
                    raise AIError('Expected a JSON object')
            if any(v is not None and (type(v) is not int or v<0) for v in (inp,out)):
                raise AIError('Invalid usage counters')
            return AIResponse(text,data,AIUsage(inp,out),c.model,c.id)
        except (KeyError,IndexError,TypeError,ValueError,AttributeError) as exc:
            if isinstance(exc,AIError):
                raise
            raise AIError('Invalid provider response or JSON object') from None

    def generate(self,config,prompt,context,*,schema=None,images=(),cancel=None,progress=None,_tool_probe=False,complete_structure=False):
        if self.event_callback is not None and not _tool_probe:
            terminal=None
            for event in self.stream_generate(config,prompt,context,schema=schema,images=images,cancel=cancel,
                                              complete_structure=complete_structure):
                self.event_callback(event)
                if event.kind=='terminal':terminal=event
            if terminal is None:raise AIError('AI流式任务未完成，草稿不可采用')
            if terminal.payload['status']!='completed':
                p=terminal.payload
                raise AIError(p.get('message','AI流式任务未完成'),code=p.get('error_code','request_failed'),http_status=p.get('http_status'),public_text=p.get('partial_text',''))
            row=terminal.payload['response']
            return AIResponse(row['text'],row['data'],AIUsage(**row['usage']),row['model'],row['provider_id'])
        c=ProviderConfig.model_validate(config)
        deadline=time.monotonic()+c.timeout_seconds
        def check():
            if _cancelled(cancel):
                raise AIError('Request cancelled')
            if time.monotonic()>=deadline:
                raise AIError('Overall request timeout')
        check()
        estimated_reservation=None
        if self.store is not None:
            limit=self.store.budgets.get('max_calls')
            if limit is not None and max(self.store.attempt_totals.get('calls',0),self.store.usage_totals.get('calls',0),len(self.store.usage_history))>=int(limit):
                raise AIError('Configured call budget reached')
            max_cost=self.store.budgets.get('max_estimated_cost')
            if max_cost is not None:
                if c.input_token_price is None or c.output_token_price is None:
                    raise AIError('Token prices required to enforce cost budget')
                if images:
                    raise AIError('Image pricing unavailable for configured cost budget')
        url,headers,body=self._request(c,prompt,context,schema,images,_tool_probe,complete_structure=complete_structure)
        estimated_reservation=self._reservation(c,body,images)
        for attempt in range(c.max_retries+1):
            check()
            if progress:
                progress('requesting')
            remaining=max(0.01,deadline-time.monotonic())
            timeout=httpx.Timeout(remaining,connect=min(c.connect_timeout_seconds,remaining),read=min(c.read_timeout_seconds,remaining),write=min(10,remaining),pool=min(10,remaining))
            attempt_id=None
            finalized=False
            attempt_status='failed'
            try:
                with httpx.Client(transport=self.transport,proxy=c.proxy,trust_env=False,follow_redirects=False,timeout=timeout) as client:
                    check()
                    if self.store is not None:
                        try:
                            attempt_id=self.store.reserve_attempt(c.id,c.model,estimated_reservation)
                        except ValueError as exc:
                            raise AIError(str(exc)) from None
                    with client.stream('POST',url,headers=headers,json=body) as response:
                        if response.status_code==429 or 500<=response.status_code<=599:
                            if attempt<c.max_retries:
                                wait_until=min(deadline,time.monotonic()+min(0.25*2**attempt,1))
                                while time.monotonic()<wait_until:
                                    check(); time.sleep(0.02)
                                continue
                            raise AIError('Provider rate limit or server error')
                        if response.status_code==401 or response.status_code==403:
                            raise AIError('Provider authentication failed')
                        if not 200<=response.status_code<300:
                            raise AIError('Provider rejected request (HTTP '+str(response.status_code)+')')
                        data=bytearray()
                        for chunk in response.iter_bytes(chunk_size=16384):
                            check()
                            data.extend(chunk)
                            if len(data)>self.MAX_RESPONSE_BYTES:
                                raise AIError('Response size limit exceeded')
                        check()
                        payload=json.loads(data,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                result=self._parse_tool_probe(c,payload) if _tool_probe else self._parse(c,payload,schema)
                check()
                if self.store is not None:
                    self._record_result(c,result,attempt_id)
                    finalized=True
                return result
            except httpx.TimeoutException:
                attempt_status='timeout'
                check()
                raise AIError('Provider connect/read timeout') from None
            except httpx.HTTPError:
                raise AIError('Provider network request failed') from None
            except AIError:
                raise
            except (ValueError,UnicodeError):
                raise AIError('Invalid provider JSON response') from None
            finally:
                if self.store is not None and attempt_id is not None and not finalized:
                    if _cancelled(cancel):
                        attempt_status='cancelled'
                    elif time.monotonic()>=deadline:
                        attempt_status='timeout'
                    self.store.finish_attempt(attempt_id,attempt_status)
        raise AIError('Provider request failed')
