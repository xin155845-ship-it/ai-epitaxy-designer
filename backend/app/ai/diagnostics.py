"""Allowlisted public diagnostics, never remote bodies, URLs or credentials."""
MESSAGES={
    'authentication':'API认证未通过，请检查此配置的密钥与服务权限。',
    'quota':'服务余额或额度不足，请检查账户额度。',
    'rate_limit':'服务限流，请稍后重试或降低请求频率。',
    'endpoint':'服务地址或模型不存在，请检查API地址并刷新模型列表。',
    'request_format':'服务拒绝请求参数，请检查模型、接口协议和输出模式。',
    'server':'服务端暂时异常，请稍后重试。',
    'output_limit':'输出达到长度上限，未形成完整回答；思考模型可能已耗尽输出额度。',
    'timeout':'请求超时，服务未在设定时间内返回完整回答。',
    'connection':'网络连接未完成，请检查网络、代理及服务地址。',
    'disconnected':'响应流提前断开，已收到的公开内容仅为不完整结果。',
    'empty_response':'服务未返回可用正文，请检查模型的思考模式与输出额度。',
    'invalid_response':'服务返回内容无法解析，请检查接口协议或改用普通文本模式。',
    'budget':'达到本机调用或费用预算，请在API设置中检查预算。',
    'cancelled':'请求已取消。',
    'request_failed':'AI请求未完成，请检查接口配置或使用连接诊断。',
}


def safe_diagnostic(error):
    import httpx
    status=getattr(error,'http_status',None);code=getattr(error,'code','request_failed')
    if status is not None:
        code={400:'request_format',401:'authentication',402:'quota',403:'authentication',404:'endpoint',422:'request_format',429:'rate_limit'}.get(status,'server' if status>=500 else 'request_failed')
    elif isinstance(error,(TimeoutError,httpx.TimeoutException)):code='timeout'
    elif isinstance(error,httpx.HTTPError):code='connection'
    elif code=='request_failed':
        message=str(error)
        exact={'Stream truncated':'output_limit','Stream incomplete':'output_limit','Refused or incomplete stream':'output_limit',
               'Stream disconnected before completion':'disconnected','Incomplete SSE frame':'disconnected',
               'Provider returned empty text':'empty_response','Provider authentication failed':'authentication',
               'Overall request timeout':'timeout','Request cancelled':'cancelled',
               'Configured call budget reached':'budget','Token prices required to enforce cost budget':'budget'}
        code=exact.get(message,'invalid_response' if isinstance(error,(ValueError,TypeError,KeyError)) else 'request_failed')
    if code not in MESSAGES:code='request_failed'
    return {'error_code':code,'http_status':status,'message':MESSAGES[code]}
