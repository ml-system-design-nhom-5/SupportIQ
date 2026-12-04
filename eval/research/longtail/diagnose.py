from common import *
from collections import Counter
for nm,rows in (('dev',dev()),('acm(previously evaluated)',acm())):
    y=[r['intent'] for r in rows]
    for m in ('raw_head','tail_64','head_tail_guarded'):
        P=probs([getattr(ME,m)(r['text'],tok).content_ids for r in rows]); pr=[LAB[i] for i in P.argmax(1)]; c=P.max(1)
        print(nm,m,f"acc {np.mean([a==b for a,b in zip(y,pr)]):.3f} F1 {macro_f1(y,pr):.3f}",{s:round(np.mean([a==b for a,b,r in zip(y,pr,rows) if r['slice']==s]),3) for s in dict.fromkeys(r['slice'] for r in rows)},'hc.7',sum((c>=.7)&(np.array(y)!=np.array(pr))))
    if nm=='dev':
        sup=Counter(t for t,_ in train()[1]); print('supplement counts',sup)
        sh=[r for r in rows if r['slice'].startswith('short')]; P=probs([enc(r['text']) for r in sh]); e=[(r['intent'],LAB[p.argmax()]) for r,p in zip(sh,P)]
        n=Counter(a for a,_ in e); ok=Counter(a for a,b in e if a==b)
        print('short per intent',sorted([(round(ok[k]/n[k],2),n[k],k) for k in n])[:20]); print('confusions',Counter(x for x in e if x[0]!=x[1]).most_common(15))
        top2=np.mean([r['intent'] in [LAB[i] for i in np.argsort(-p)[:2]] for r,p in zip(sh,P)]); print('short top2',top2)
    L=[len(enc(r['text'])) for r in rows]; print('over62',sum(l>62 for l in L),'p50',np.median(L))
    # dilution: same request alone vs with context that fits in 62 tokens
