"""Transport-only explicit five-minute breakpoints, compatible with SDK 0.49."""
import copy

CONFIG={'version':'meridian-prompt-cache-1.0','type':'ephemeral','ttl':'5m','strategy':'last-tool-and-last-two-message-blocks'}

def request_with_cache(kwargs,config):
    if config is None: return kwargs
    if config!=CONFIG: raise ValueError('Unsupported caching configuration')
    result=copy.deepcopy(kwargs)
    result['tools'][-1]['cache_control']={'type':'ephemeral'}
    for message in result['messages'][-2:]:
        if isinstance(message['content'],str): message['content']=[{'type':'text','text':message['content']}]
        eligible=[b for b in message['content'] if b.get('type') in {'text','tool_use','tool_result'}]
        if eligible: eligible[-1]['cache_control']={'type':'ephemeral'}
    return result
