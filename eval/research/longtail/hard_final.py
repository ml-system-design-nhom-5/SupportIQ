from hard3 import *
import time
from collections import Counter
CF={'raw_head':C2['raw_head'],'tail_64':C2['tail_64'],'head_tail_guarded':C2['head_tail_guarded'],'prev winner (win+LR)':C2['prev winner (win+LR)'],'win+LR+probe':B3,'LOCKED narrow':N,'probe alone':C['probe alone'],'ablate: prev+narrow':narrow(lambda r:mix(r,scoped)),'LOCKED+rules':narrow(lambda r:rules(mix(r,scoped,.34,.33,.33),r)),'veto':veto}
t=ROWS('test'); o={n:f(t) for n,f in CF.items()}; print('HARD TEST (frozen, unseen)'); rep(t,o)
y=np.array([LI.get(r['intent'],-1) for r in t]); ok={n:P.argmax(1)==y for n,P in o.items()}; lb=y>=0; sl=np.array([r['slice'] for r in t])
def cmp(a,b,m=lb): w=int((ok[a]&~ok[b]&m).sum());l=int((~ok[a]&ok[b]&m).sum());return f'{w}W/{l}L p={mcnemar_exact(w,l):.2g}'
for b in ('raw_head','prev winner (win+LR)','win+LR+probe'):
    print('LOCKED vs',b,cmp('LOCKED narrow',b),{s:cmp('LOCKED narrow',b,sl==s) for s in ('neg','ind','sim','prim')})
print('macroF1',{n:round(macro_f1([LAB[i] for i in y[lb]],[LAB[i] for i in P.argmax(1)[lb]]),3) for n,P in o.items()})
for g,(A,B) in {'track':('track_delivery','track_order'),'refund/return':None or ('request_refund','return_product'),'deliv/damage':('delivery_issue','damaged_delivery'),'change/cancel':('change_order','cancel_order')}.items():
    print(g,{n:f"{[ (int(((P.argmax(1)==LI[q])&(y==LI[p])).sum()),int((y==LI[p]).sum())) for p,q in ((A,B),(B,A))]}" for n,P in o.items() if n in('raw_head','prev winner (win+LR)','win+LR+probe','LOCKED narrow','LOCKED+rules')},'(wrong as neighbour, total)')
ss=np.array([r['sens'] for r in t])==1
print('AUTHORITY hard test  recall/FPR');
for n in ('raw_head','tail_64','head_tail_guarded','prev winner (win+LR)','win+LR+probe','LOCKED narrow'):
    a=auth(o[n]); print(f'  {n:22}',{th:(f'{(a[ss]>=th).mean():.2f}/{(a[~ss]>=th).mean():.2f}') for th in (.1,.15)},f'n={ss.sum()}/{(~ss).sum()}', 'on single-intent only @.15',f'{(a[ss&lb]>=.15).mean():.2f}/{(a[~ss&lb]>=.15).mean():.2f}','neg-only FPR@.1',f"{(a[~ss&(sl=='neg')]>=.1).mean():.2f}")
h=sets('dev');cl=np.array([r['intent']!='NONE' for r in h]); sd=narrow(signals)(h); st=narrow(signals)(t); print('ABSTAIN')
for n in ('window lead','hybrid top1','raw top1'):
    for kp in (.95,.85):
        th=np.quantile(sd[n][cl],1-kp); k=st[n]>=th; q=ok['LOCKED narrow']; pr=sl=='prim'
        print(f'  {n:14} keep>={kp} AUC test {auc(lb,st[n]):.3f} | none abstained {(~k[~lb]).mean():.2f} | clear kept {k[lb].mean():.2f} acc kept {q[lb&k].mean():.3f} vs {q[lb].mean():.3f} | prim kept {k[pr].mean():.2f} | hc70 wrong left {(~q&lb&k&(o["LOCKED narrow"].max(1)>=.7)).sum()} | none hc70 left {(~lb&k&(o["LOCKED narrow"].max(1)>=.7)).sum()} (raw none hc70 {(~lb&(o["raw_head"].max(1)>=.7)).sum()})')
vg=np.array([r['slice']=='none' for r in t]); vague=vg&np.array([len(r['text'].split())<13 and not re.search(r'cancel|return|refund|order\?|delivery,|express|track|account|password|plate|payment',r['text'],re.I) for r in t]); print('vague n',vague.sum(),'hc50 LOCKED',(o['LOCKED narrow'].max(1)[vague]>=.5).sum(),'multi hc50',(o['LOCKED narrow'].max(1)[vg&~vague]>=.5).sum(),(vg&~vague).sum())
print('LOCKED errors at >=.5'); P=o['LOCKED narrow']
for i in np.where(lb&~ok['LOCKED narrow'])[0]: print('  ',sl[i],t[i]['intent'],'->',LAB[P[i].argmax()],f'{P[i].max():.2f}',t[i]['text'][:85])
print('REGRESSION')
for nm,rows in (('ACM',acm()),('OLD UNSEEN (now seen)',unseen())):
    print(nm); table([line(n,rows,f(rows)) for n,f in CF.items()]); yy=np.array([LI[r['intent']] for r in rows]); s=np.isin(yy,SENS)
    for n in ('raw_head','tail_64','head_tail_guarded','prev winner (win+LR)','LOCKED narrow'): a=auth(CF[n](rows)); print('   auth',n,{th:f'{(a[s]>=th).mean():.2f}/{(a[~s]>=th).mean():.2f}' for th in (.1,.15)})
    R0=CF['raw_head'](rows).argmax(1)==yy;R1=CF['LOCKED narrow'](rows).argmax(1)==yy;R2=CF['prev winner (win+LR)'](rows).argmax(1)==yy;R3=CF['head_tail_guarded'](rows).argmax(1)==yy
    print('   LOCKED vs prev',(R1&~R2).sum(),(~R1&R2).sum(),'vs htg',(R1&~R3).sum(),(~R1&R3).sum(),'rare vs htg',*(lambda m:((R1&~R3&m).sum(),(~R1&R3&m).sum()))(np.array([r['intent'] not in CORE for r in rows])))
torch.set_num_threads(2)
def one(tx):
    s=time.perf_counter(); W=narrow(scoped)(tx); m=(time.perf_counter()-s)*1e3; n=max(map(len,W))+2; ids=torch.zeros((len(W),n),dtype=torch.long);am=ids.clone()
    for j,k in enumerate(W): z=[101,*k,102];ids[j,:len(z)]=torch.tensor(z);am[j,:len(z)]=1
    with torch.no_grad(): h=model.distilbert(input_ids=ids,attention_mask=am,output_hidden_states=True).hidden_states; model.classifier(torch.relu(model.pre_classifier(h[-1][:,0])))
    a=time.perf_counter(); f=torch.cat([h[-1][:,0],(h[4]*am[...,None]).sum(1)/am.sum(1,keepdim=True)],1).numpy(); PR.predict_proba(f); S.lr([tok.decode(e) for e in W]); e=time.perf_counter(); return m+(e-a)*1e3,(e-s)*1e3
tx=[r['text'] for r in acm()]+[r['text'] for r in t]; [one(x) for x in tx[:10]]; z=np.array([one(x) for x in tx]); print('LATENCY extra p50/p95',np.percentile(z[:,0],[50,95]).round(2),'total',np.percentile(z[:,1],[50,95]).round(1),'probe MB',len(pickle.dumps(PR))/1e6)
