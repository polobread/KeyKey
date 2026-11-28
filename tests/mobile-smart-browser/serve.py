#!/usr/bin/env python3
"""Loopback-only browser fixture for manual Android/iOS keyboard host checks."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import re

PAGE = '''<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
<title>KeyKey local composition test</title>
<style>body{font:20px sans-serif;padding:16px}input,textarea,button{font:24px sans-serif;width:95%;margin:12px 0}pre{white-space:pre-wrap}</style>
<h1 style="font-size:22px;margin:8px 0">Local composition</h1>
<form id="form"><input id="text" aria-label="Local input" placeholder="Local input" autocomplete="off" enterkeyhint="search"><div id="suggestions" role="listbox" aria-label="Live suggestions"></div><button>Search</button></form>
<pre id="report"></pre>
<script>
const params=new URLSearchParams(location.search);
const client=params.get('client')||'default';
const input=document.getElementById('text'), form=document.getElementById('form');
let submits=0, events=[], renderEvents=[], suggestionUpdates=0, revision=0;
const live=params.has('live'), controlled=params.has('controlled');
const renderDelay=Number(params.get('delay')||0);
function report(){if(input.tagName==='TEXTAREA'){input.style.height='auto';input.style.height=input.scrollHeight+'px';}const state={value:input.value,submits,events,suggestionUpdates,renderEvents,controlled,renderDelay,fieldKind:input.tagName.toLowerCase(),userAgent:navigator.userAgent,layoutWidth:innerWidth,visualScale:visualViewport?.scale||1};document.getElementById('report').textContent=JSON.stringify(state,null,2);fetch('/state/'+client,{method:'POST',body:JSON.stringify(state)});}
for(const kind of ['input','compositionstart','compositionupdate','compositionend'])input.addEventListener(kind,e=>{events.push({type:kind,value:input.value,data:e.data,at:Date.now()});events=events.slice(-50);report();});
input.addEventListener('input',()=>{
 if(!live)return;
 const request=++revision, query=input.value;
 // Vary the completion delay and replace the entire suggestion list. Typing
 // must survive stale responses and DOM layout changes after prefix eviction.
 setTimeout(()=>{
  if(request!==revision)return;
  if(controlled&&document.activeElement===input&&input.value===query){const start=input.selectionStart,end=input.selectionEnd;input.value=query;input.setSelectionRange(start,end);}
  const list=document.getElementById('suggestions');list.replaceChildren();
  for(const suffix of ['天氣','新聞','怎麼去']){
   const button=document.createElement('button');button.type='button';button.textContent=query+suffix;
   button.addEventListener('click',()=>{input.value=button.textContent;input.focus();input.setSelectionRange(input.value.length,input.value.length);input.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertReplacementText',data:input.value}));});
   list.appendChild(button);
  }
  suggestionUpdates++;renderEvents.push({query,at:Date.now()});renderEvents=renderEvents.slice(-50);report();
 },renderDelay||(request%2?180:40));
});
form.addEventListener('submit' ,e=>{e.preventDefault();submits++;report();});report();
</script>'''

class Handler(BaseHTTPRequestHandler):
    states = {}
    def do_GET(self):
        if self.path.startswith('/state/'):
            data = json.dumps(self.states.get(self.path.split('/')[-1], {})).encode()
        else:
            params = parse_qs(urlsplit(self.path).query)
            page = PAGE
            if params.get('kind') == ['textarea']:
                page = re.sub(r'<input id="text"[^>]*>', '<textarea id="text" aria-label="Local input" placeholder="Local input" rows="1"></textarea>', page, count=1)
            if 'desktop' in params:
                page = page.replace('</style>', 'body{min-width:1000px}input{width:640px;font-size:12px}textarea{width:160px;font-size:12px}</style>')
            data = page.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json' if self.path.startswith('/state/') else 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)
    def do_POST(self):
        self.states[self.path.split('/')[-1]] = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.send_response(204); self.end_headers()
    def log_message(self, *args): pass

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8877)
    args = parser.parse_args()
    print(f'Browser fixture: http://127.0.0.1:{args.port}/?client=ios', flush=True)
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
