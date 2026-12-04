from hard import *
def scoped(t):
    """negation filter only inside/around a sentence with a volitional-negation/contrast cue; other sentences unchanged"""
    S_=sents(t); out=[]
    for s in S_:
        if has_neg(s):
            k=clauses(s); out.append((k,bool(DIS.search(s) and not WANT.search(s)) and len(k)==1 and k[0].rstrip('.?! ')==s.rstrip('.?! ')))
        else: out.append(([s],False))
    live=[k for k,dead in out if not dead] or [k for k,_ in out]
    w=[]
    for k in live:
        for c in k: w+=windows(c)
    return w
C2={'raw_head':C['raw_head'],'tail_64':C['tail_64'],'head_tail_guarded':C['head_tail_guarded'],'prev winner (win+LR)':C['prev winner (win+LR)'],'win+LR+probe':C['win+LR+probe'],
'scoped+LR':lambda r:mix(r,scoped),'scoped+LR+probe':lambda r:mix(r,scoped,.34,.33,.33),'scoped+LR+probe+rules':lambda r:rules(mix(r,scoped,.34,.33,.33),r),'scoped DB':lambda r:mix(r,scoped,1,0)}
def signals(rows):
    from collections import Counter
    W=[scoped(r['text']) for r in rows]; H=C2['scoped+LR+probe'](rows); raw=direct(rows,ME.raw_head); s=lambda P:(lambda q:q[:,-1]-q[:,-2])(np.sort(P,1)); L=S.lr([norm(r['text']) for r in rows]); wp=[]
    dis=[]
    for r,x in zip(rows,W):
        P=.34*probs(x)+.33*S.lr([tok.decode(e) for e in x])+.33*PR.predict_proba(feats(x)); m=P.max(1); wt=np.exp(-2*ent(P)); top=P.argmax(1); b=wt.argmax()
        o=[m[i] for i in range(len(x)) if top[i]!=top[b]]; dis.append(-(max(o) if o else 0)+0*m[b]); wp.append(m[b]-(max(o) if o else 0))
    agree=(raw.argmax(1)==H.argmax(1))*1.
    return {'hybrid margin':s(H),'hybrid top1':H.max(1),'raw margin':s(raw),'raw top1':raw.max(1),'window disagreement':np.array(dis),'window lead':np.array(wp),'min(raw,hyb) margin':np.minimum(s(raw),s(H)),'mean raw+hyb margin':s(.5*raw+.5*H),'raw margin + hyb top1':s(raw)+H.max(1),'hyb top1 + window lead':H.max(1)+np.array(wp),'raw mass on hyb pick':raw[np.arange(len(H)),H.argmax(1)],'sqrt(raw*hyb) pick':np.sqrt(raw[np.arange(len(H)),H.argmax(1)]*H.max(1))}
def sets(n):
    h=ROWS(n)
    if n=='dev': h=h+[dict(text=t,intent='X' if k=='single' else 'NONE',slice='dm',sens=0) for k,t in psv('data/intent/dev_multi/v1/cases.synthetic-dev-only.psv')]
    return h
from sklearn.metrics import roc_auc_score as auc
if __name__=='__main__':
    d=ROWS('dev'); rep(d,{n:f(d) for n,f in C2.items()})
    base=[dict(r,sens=int(LI[r['intent']] in SENS)) for r in dev()]; table([line(n,base,f(base)) for n,f in C2.items()])
    h=sets('dev'); cl=np.array([r['intent']!='NONE' for r in h]); hd=np.array([r['slice']!='dm' for r in h])
    for n,s in signals(h).items(): print(f'{n:24} AUC hard {auc(cl[hd],s[hd]):.3f} dev_multi {auc(cl[~hd],s[~hd]):.3f} all {auc(cl,s):.3f}')
    # authority threshold on old+hard dev: best recall subject to FPR <= raw_head@.1
    a=base+d; ss=np.array([r['sens'] for r in a])==1; raw=auth(C2['raw_head'](a)); fp=(raw[~ss]>=.1).mean(); print('raw FPR',fp,'recall',(raw[ss]>=.1).mean())
    for n in ('win+LR+probe','scoped+LR+probe','prev winner (win+LR)'):
        x=auth(C2[n](a)); print(n,[(t,round((x[ss]>=t).mean(),3),round((x[~ss]>=t).mean(),3)) for t in (.1,.12,.15,.18,.2,.25,.3)])
