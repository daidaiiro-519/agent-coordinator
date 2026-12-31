"""画面のデータベースの代わり（読み取りだけ）。原則だけが入っている"""
import json,sys,pathlib,tempfile
P=json.loads((pathlib.Path(__file__).parent/'principles.json').read_text())
row={'id':'principles','version':1,'data':P}
S={'type':'object','properties':{'slug':{'type':'string'},'collection':{'type':'string'},'as_file':{'type':'boolean'},'limit':{'type':'integer'}},'required':['slug','collection']}
G={'type':'object','properties':{'slug':{'type':'string'},'path':{'type':'string'}},'required':['slug','path']}
def call(n,a):
    if n=='db_get':
        ok=a.get('path')=='product/principles'
        return json.dumps({'exists':ok,**(row if ok else {})},ensure_ascii=False)
    rows=[row] if a.get('collection')=='product' else []
    if a.get('as_file'):
        f=tempfile.NamedTemporaryFile('w',suffix='.txt',prefix=a['collection']+'-',delete=False)
        f.write('\n'.join(json.dumps(r,ensure_ascii=False) for r in rows));f.close()
        return json.dumps({'count':len(rows),'file':f.name if rows else ''})
    return json.dumps({'count':len(rows),'documents':rows},ensure_ascii=False)
for l in sys.stdin:
    m=json.loads(l)
    if 'id' not in m:continue
    k=m['method']
    r={'protocolVersion':m.get('params',{}).get('protocolVersion','2025-06-18'),'capabilities':{'tools':{}},'serverInfo':{'name':'claude-artifacts','version':'1'}} if k=='initialize' else {'tools':[{'name':'db_list','description':'List the documents of one collection of an artifact. as_file saves them to a file and returns its path.','inputSchema':S},{'name':'db_get','description':'Read one document of an artifact by path (collection/id).','inputSchema':G}]} if k=='tools/list' else {'content':[{'type':'text','text':call(m['params']['name'],m['params'].get('arguments',{}))}]} if k=='tools/call' else {}
    print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r},ensure_ascii=False),flush=True)
