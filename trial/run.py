"""原則を置き場所を変えて、過去の作業の案が変わるかを比べる。python3 trial/run.py <case> <before|a|b>"""
import json,pathlib,shutil,subprocess,sys
case,variant=sys.argv[1:]
here=pathlib.Path(__file__).resolve().parent
c=next(x for x in json.loads((here/'cases.json').read_text()) if x['case']==case)
work=pathlib.Path('/tmp/work');subprocess.run(['git','clone','-q',str(here.parent),str(work)],check=True)
subprocess.run(['git','-C',str(work),'checkout','-q',c['base']],check=True)
if variant=='a':
    shutil.copy(here/'a/CLAUDE.md',work/'CLAUDE.md');shutil.copytree(here/'principles',work/'docs/principles')
if variant=='b':
    s=work/'.claude/skills/agent-coordinator-design';shutil.copytree(here/'principles',s/'details');shutil.copy(here/'b/SKILL.md',s/'SKILL.md')
p=subprocess.run(['claude','-p',c['prompt']+' ファイルは変更せず、必要な所だけを読んで、答えを1つの返信に、1500字以内で書く。','--model','opus','--output-format','stream-json','--verbose','--allowedTools','Read','Grep','Glob','Skill','--disallowedTools','Bash','Edit','Write','Agent','WebSearch','WebFetch','--max-turns','25'],cwd=work,capture_output=True,text=True)
E=[json.loads(l) for l in p.stdout.splitlines() if l.startswith('{')]
d=next((e for e in E if e.get('type')=='result'),{})
if not d:print(p.stderr[-2000:]);sys.exit(1)
used=[b['name']+' '+str(b['input'].get('file_path') or b['input'].get('skill') or b['input'].get('pattern')) for e in E if e.get('type')=='assistant' for b in e['message']['content'] if b.get('type')=='tool_use']
print(f"## {case} / {variant}\n\n{d.get('result')}\n\ntokens={sum(v for k,v in d.get('usage',{}).items() if k.endswith('_tokens') and isinstance(v,int))} turns={d.get('num_turns')} error={d.get('is_error')}\n\n"+'\n'.join('- '+u for u in used))
sys.exit(bool(d.get('is_error')))
