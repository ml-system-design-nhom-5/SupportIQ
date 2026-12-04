from hard3 import *
W=lambda r:both(r,None,0,p_ent)
t=ROWS('test'); o={'raw_head':C2['raw_head'](t),'windows only':W(t),'win+LR+probe':B3(t)}; rep(t,o)
y=np.array([LI.get(r['intent'],-1) for r in t]);a,b=[o[k].argmax(1)==y for k in('windows only','raw_head')];print('W/L',(a&~b).sum(),(b&~a).sum(),'multi-window msgs',sum(len(windows(r['text']))>1 for r in t))
for nm,rows in (('HARD',t),('ACM',acm()),('OLD',unseen())):
    P=W(rows); s=np.array([r['sens']==1 if 'sens' in r else LI[r['intent']] in SENS for r in rows]);x=auth(P);print(nm,{th:f'{(x[s]>=th).mean():.2f}/{(x[~s]>=th).mean():.2f}' for th in(.1,.15,.2,.3)})
tx=[r['text'] for r in acm()]+[r['text'] for r in unseen()]
import time; torch.set_num_threads(2)
def one(t):
    s=time.perf_counter();w=windows(t);m=(time.perf_counter()-s)*1e3;n=max(map(len,w))+2;i=torch.zeros((len(w),n),dtype=torch.long);am=i.clone()
    for j,k in enumerate(w): z=[101,*k,102];i[j,:len(z)]=torch.tensor(z);am[j,:len(z)]=1
    with torch.no_grad(): model(input_ids=i,attention_mask=am)
    return m,(time.perf_counter()-s)*1e3
[one(x) for x in tx[:10]];z=np.array([one(x) for x in tx]);print(np.percentile(z,[50,95],axis=0).round(2))
