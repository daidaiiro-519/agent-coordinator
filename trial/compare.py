"""変更の前の版で、要点が無いときの最初の依頼を1回動かし、使用量を出す（検証 first と同じ依頼）。不合格は、変更の前なので想定どおり"""
import pathlib,sys,time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'tests'))
import smoke_choices,talk,verify
talk.PLUGIN=pathlib.Path(sys.argv[1]);began=time.time()
smoke_choices.main('sonnet','first')
print('会話、入力、キャッシュの読み込み、書き込み、出力',verify.tokens(began),'合計',sum(verify.tokens(began)[1:]))
