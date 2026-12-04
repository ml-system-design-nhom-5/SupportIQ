from round2 import *
C={'raw_head':lambda r:direct(r,ME.raw_head),'tail_64':lambda r:direct(r,ME.tail_64),'htg':lambda r:direct(r,ME.head_tail_guarded),'windows ent':lambda r:both(r,None,0,p_ent),'windows mean':lambda r:both(r,None,0,p_mean),'locked+LR':lambda r:both(r,S.lr,.5,p_ent)}
def auto(P,t=.95):
    s=np.sort(P,1); return (s[:,-1]>=t)&(s[:,-1]-s[:,-2]>=.05)
D={'ACM':acm(),'UNSEEN':unseen()}; ok={};pr={}
for d,rows in D.items():
    y=np.array([LI[r['intent']] for r in rows]); core=np.array([r['intent'] in CORE for r in rows]); coreL=np.array([l in CORE for l in LAB])
    for n,f in C.items():
        P=f(rows);c=P.max(1);q=P.argmax(1)==y;ok[d,n]=q;o=np.argsort(-c);a=auto(P)&coreL[P.argmax(1)]
        print(d,f'{n:13}','err rate at matched coverage 20/40/60%:',*[f'{1-q[o[:int(k*len(o))]].mean():.3f}' for k in (.2,.4,.6)],'AURC',f'{np.mean(np.cumsum(~q[o])/np.arange(1,len(o)+1)):.3f}','| draft-eligible @tau.95 correct/wrong',(a&q).sum(),(a&~q).sum(),'| rare->core wrong among eligible',(a&~core).sum())
    rr=~core;
    for b in ('raw_head','tail_64','htg','windows ent'):
        for n in ('windows ent','locked+LR'):
            if n!=b: w=int((ok[d,n]&~ok[d,b]&rr).sum());l=int((~ok[d,n]&ok[d,b]&rr).sum());print('  rare',n,'vs',b,w,l,f'p={mcnemar_exact(w,l):.3g}', 'n',rr.sum())
    if d=='UNSEEN':
        ps=np.array([r['slice'] for r in rows]); k=np.isin(ps,['pos_head','pos_mid','pos_tail'])
        for n in C: print('  long per-placement consistency',n,ok[d,n][k].mean().round(3))
mu=psv('data/intent/dev_multi/v1/cases.synthetic-dev-only.psv')
for kd in ('multi','single'):
    R_=[dict(text=t) for k,t in mu if k==kd]; print(kd,len(R_),'windows>1:',sum(len(windows(r['text']))>1 for r in R_),{n:(int((f(R_).max(1)>=.7).sum()),int(auto(f(R_)).sum())) for n,f in C.items()},'(>=.7, pass tau)')
ml=[(t,a,b) for (k,t),(a,b) in zip([m for m in mu if m[0]=='multi'],CTX*4)]
R_=[dict(text=f'{a} {t}. {b}') for t,a,b in ml]; print('multi embedded in long',{n:(int((f(R_).max(1)>=.7).sum()),int(auto(f(R_)).sum())) for n,f in C.items()})
# two requests in two sentences: true multi-intent, short dev_ind pairs with different intents
ind=[r for r in J(R/'data/intent/dev_independent/v1/cases.synthetic-dev-only.jsonl') if r['kind']=='labelled'];g=random.Random(3);pairs=[]
while len(pairs)<150:
    a,b=g.sample(ind,2)
    if a['true_intent']!=b['true_intent']: pairs.append(dict(text=a['text'].rstrip('.')+('' if a['text'][-1]=='?' else '.')+' '+b['text']))
print('pair multi-intent (150)',{n:(int((f(pairs).max(1)>=.7).sum()),int(auto(f(pairs)).sum())) for n,f in C.items()})
# guard: disagreeing confident windows -> flag
def disagree(r):
    P=probs(windows(r['text'])); t={int(p.argmax()) for p in P if p.max()>=.5}; return len(t)>1
for nm,rs in (('pairs',pairs),('ACM',D['ACM']),('UNSEEN',D['UNSEEN'])):
    G=np.array([disagree(r) for r in rs]); print('disagreement guard fires',nm,G.sum(),'/',len(rs),end=' ')
    P=C['windows ent'](rs); print('eligible after guard',(auto(P)&~G).sum(),end=' ')
    if nm!='pairs':
        q=ok[nm,'windows ent']; print('acc guarded',q[G].mean() if G.any() else None,'unguarded',q[~G].mean(),'hc70 wrong left',(~q&~G&(P.max(1)>=.7)).sum(),'correct>=.7 left',(q&~G&(P.max(1)>=.7)).sum())
    else: print()
for s in ('oos',):
    O=[dict(text=t) for _,t in psv('data/intent/dev/v1/oos.synthetic-dev-only.psv')]; print('OOS pass tau',{n:int(auto(f(O)).sum()) for n,f in C.items()})
print('pure small talk long (no request; 10 ctx) >=.7',{n:int((f([dict(text=a+' '+b+' '+a) for a,b in CTX]).max(1)>=.7).sum()) for n,f in C.items()})
