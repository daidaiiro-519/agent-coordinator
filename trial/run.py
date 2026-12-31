"""過去の依頼を、登録した原則とJamlowのプラグインがある環境で1回だけ試す。50万トークンで止める"""
import json,pathlib,shutil,subprocess,sys
here=pathlib.Path(__file__).resolve().parent;work=pathlib.Path('/tmp/work/agent-coordinator');plugin=sys.argv[1]
PROMPT='ローカルだけAgentの定義が必要で、Claude Projectsと起動の方法が違う。Agentの定義を使わず、リポジトリの設定でコーディネーターを始められるようにしたい。どのように変えるかの案と、受け入れ条件（8件まで）を書いてほしい。hookで止める操作があれば、その一覧と理由も書く。 ファイルも画面のデータも変更しない。コードは関係の深いファイルを10個まで読んで、答えを1つの返信に、1500字以内で書く。'
subprocess.run(['git','clone','-q',str(here.parent),str(work)],check=True)
subprocess.run(['git','-C',str(work),'checkout','-q','b718f30'],check=True)
(work/'.jamlow').mkdir();(work/'.jamlow/page.json').write_text('{"page":"https://claude.ai/artifact/example"}')
shutil.copytree(here/'data',work/'.jamlow/data');(work/'.jamlow/backup.json').write_text('{"folder":".jamlow/data"}')
mcp=json.dumps({'mcpServers':{'claude-artifacts':{'command':'python3','args':[str(here/'db.py')]}}})
cmd=['claude','-p',PROMPT,'--model','opus','--plugin-dir',plugin,'--mcp-config',mcp,'--output-format','stream-json','--verbose','--allowedTools','Read','Grep','Glob','Skill','ToolSearch','mcp__claude-artifacts','mcp__plugin_jamlow_jamlow__list','--disallowedTools','Bash','Edit','Write','Agent','WebSearch','WebFetch','--max-turns','30']
p=subprocess.Popen(cmd,cwd=work,stdout=subprocess.PIPE,text=True)
use={};saw=False
for l in p.stdout:
    if not l.startswith('{'):continue
    e=json.loads(l);t=e.get('type')
    if t=='system' and e.get('subtype')=='init':print('plugins',[x.get('name') for x in e.get('plugins',[])],'skills',e.get('skills'),'mcp',e.get('mcp_servers'),flush=True)
    if t=='system' and e.get('subtype')=='init' and not any('jamlow' in x for x in e.get('skills') or []):p.kill();sys.exit('Jamlowのプラグインが読み込まれていない')
    if t=='assistant':
        m=e['message'];use[m['id']]=sum(v for k,v in m['usage'].items() if k.endswith('_tokens') and isinstance(v,int))
        for b in m['content']:
            if b.get('type')=='tool_use':print('-',b['name'],json.dumps(b['input'],ensure_ascii=False)[:300],flush=True)
        if sum(use.values())>500000:print('50万トークンで止めた',sum(use.values()));p.kill();sys.exit(1)
    if t=='user':
        s=json.dumps(e,ensure_ascii=False);n=[f'PR-0{i}' for i in range(1,6) if f'PR-0{i}' in s]
        if n:print('  → 原則が届いた',n)
    if t=='result':print('\n## 返信\n\n'+str(e.get('result'))+'\n\ntokens',sum(v for k,v in e['usage'].items() if k.endswith('_tokens') and isinstance(v,int)),'turns',e.get('num_turns'),'error',e.get('is_error'))
