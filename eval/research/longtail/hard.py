from round2 import *
ROWS=lambda n:(lambda raw:[json.loads(l) for l in raw.decode().splitlines()] if hashlib.sha256(raw).hexdigest()==open(f'hard/{n}.sha256').read() else 1/0)(open(f'hard/{n}.jsonl','rb').read())
SENS=[LI[i] for i in ('cancel_order','request_refund','return_product','payment_issue')]
# clause split and dismissal (volitional negation / deferral / comparison); factual negation ("never arrived") untouched
CL=re.compile(r"(?<=[.!?;])\s+|,\s+(?=(?:but|yet|though|although|just|only|rather|instead|i|i'd|i'm|we|please|what|how|where|when|which|could|can|tell|get|give|pay|change|it|one|for now|my|the|all|now|so)\b)|\s+(?=but\b)",re.I)
DIS=re.compile(r"\b(?:(?:do not|don't|dont|did not|didn't|no) (?:\w+ )?(?:want|need|wish|plan|intend|mean|require|ask)|no (?:need|wish)|not (?:trying|asking|requesting|calling|looking|worried|planning|here)|(?:can|could) wait|(?:isn't|is not|doesn't|does not) (?:urgent|matter)|never mind|don't (?:cancel|refund|return|exchange)|already|not how|instead of|rather than)\b",re.I)
LEAD=re.compile(r"^(?:instead of|rather than|although)\b[^,]*,\s*",re.I)
TAIL=re.compile(r"\s+(?:instead of|rather than|than)\s+(?!(?:a|an) person).{3,60}$",re.I)
WANT=re.compile(r"\b(?:no longer (?:want|need)|never (?:arrived|came|agreed|delivered))\b",re.I)
def clauses(t):
    """kept clauses for classification; dismissed only if another non-dismissed clause of >=3 words remains"""
    t=norm(t); t2=LEAD.sub('',t); out=[]
    for c in CL.split(t2):
        c=c.strip() if c else ''
        if not c: continue
        c=TAIL.sub('',c); out.append(c)
    keep=[c for c in out if not(DIS.search(c) and not WANT.search(c)) and len(c.split())>=3]
    return keep or out or [t]
def cw(t):
    r=[]
    for c in clauses(t): r+=windows(c)
    return r
has_neg=lambda t:bool(DIS.search(t) or LEAD.search(t) or TAIL.search(t) or WANT.search(t))
# frozen-feature probe: LR on mean-pooled last hidden states (no extra pass)
_f={}
def feats(idl):
    keys=[tuple(x[:62]) for x in idl]; todo=sorted({k for k in keys if k not in _f},key=len)
    for i in range(0,len(todo),64):
        b=todo[i:i+64];n=max(map(len,b))+2; ids=torch.zeros((len(b),n),dtype=torch.long);am=torch.zeros((len(b),n),dtype=torch.long)
        for j,k in enumerate(b): s=[101,*k,102];ids[j,:len(s)]=torch.tensor(s);am[j,:len(s)]=1
        with torch.no_grad(): h=model.distilbert(input_ids=ids,attention_mask=am,output_hidden_states=True).hidden_states
        for l,H in (('c',torch.cat([h[-1][:,0],(h[4]*am[...,None]).sum(1)/am.sum(1,keepdim=True)],1)),):
            for k,v in zip(b,H.numpy()): _f[k]=v
    return np.stack([_f[k] for k in keys])
import pickle,os
if os.path.exists('results/probe.pkl'): PR=pickle.load(open('results/probe.pkl','rb'))
else:
    bt,sup=train(); g=random.Random(1); g.shuffle(bt); X=[x for x in bt[:6000]]+sup; from sklearn.preprocessing import StandardScaler; from sklearn.pipeline import make_pipeline
    PR=make_pipeline(StandardScaler(),LogisticRegression(C=.01,max_iter=300)); PR.fit(feats([enc(x) for _,x in X]),[LI[y] for y,_ in X],logisticregression__sample_weight=[1.]*6000+[8.]*len(sup)); pickle.dump(PR,open('results/probe.pkl','wb'))
def mix(rows,win,wd=.5,wl=.5,wp=0.,pool=p_ent):
    W=[win(r['text']) for r in rows]; fl=[x for q in W for x in q]; Q=wd*probs(fl)
    if wl: Q=Q+wl*S.lr([tok.decode(x) for x in fl])
    if wp: Q=Q+wp*PR.predict_proba(feats(fl))
    o=[];i=0
    for x in W: o.append(pool(Q[i:i+len(x)],x,0)); i+=len(x)
    return np.stack(o)
# definition-derived tie-breaks, applied only between the named pair when both are in top 3
OWN=re.compile(r"\border\b|\[ORDER_ID|\bmy purchase\b",re.I); TRK=re.compile(r"\[TRACKING_ID|tracking (?:code|number)|courier|carrier",re.I); EDIT=re.compile(r"\b(?:add|remove|change|edit|alter|swap|update|correct|take)\b",re.I); CAN=re.compile(r"\b(?:cancel|call off|scrap|withdraw|stop)\b",re.I)
HURT=re.compile(r"\b(?:broken|damaged|cracked|dented|crushed|smashed|shattered|torn|ruined|soaked|leaked)\b",re.I)
def rules(P,rows):
    P=P.copy()
    def pr(p,a,b): # move mass so a wins over b
        a,b=LI[a],LI[b]; t=np.argsort(-p)[:3]
        if a in t and b in t and p[b]>p[a]: p[a],p[b]=p[b],p[a]
    for p,r in zip(P,rows):
        t=' '.join(clauses(r['text']))
        if TRK.search(t) and not OWN.search(t): pr(p,'track_delivery','track_order')
        if OWN.search(t) and not TRK.search(t): pr(p,'track_order','track_delivery')
        if EDIT.search(t) and not CAN.search(t): pr(p,'change_order','cancel_order')
        if CAN.search(t) and not EDIT.search(t): pr(p,'cancel_order','change_order')
        if HURT.search(t): pr(p,'damaged_delivery','delivery_issue')
        if re.search(r'\b(money|reimburse\w*|refund\w*|pay me back)\b',t,re.I) and not re.search(r'\b(send|return\w*|bring)\b',t,re.I): pr(p,'request_refund','return_product')
        if re.search(r'\b(send|return|bring)\b',t,re.I) and not re.search(r'\b(money|reimburse\w*|refund\w*)\b',t,re.I): pr(p,'return_product','request_refund')
    return P
C={'raw_head':lambda r:direct(r,ME.raw_head),'tail_64':lambda r:direct(r,ME.tail_64),'head_tail_guarded':lambda r:direct(r,ME.head_tail_guarded),
'prev winner (win+LR)':lambda r:mix(r,windows),'win+LR+clause':lambda r:mix(r,cw),'DB clause only':lambda r:mix(r,cw,1,0),
'probe alone':lambda r:mix(r,windows,0,0,1),'win+LR+probe':lambda r:mix(r,windows,.34,.33,.33),'win+DB+probe':lambda r:mix(r,windows,.5,0,.5),
'clause+LR+probe':lambda r:mix(r,cw,.34,.33,.33),'win+LR+rules':lambda r:rules(mix(r,windows),r),'clause+LR+rules':lambda r:rules(mix(r,cw),r),
'clause+LR+probe+rules':lambda r:rules(mix(r,cw,.34,.33,.33),r),'win+LR+probe+rules':lambda r:rules(mix(r,windows,.34,.33,.33),r)}
def auth(P): return P[:,SENS].max(1)
def rep(rows,o):
    sl=np.array([r['slice'] for r in rows]);lb=np.array([r['intent']!='NONE' for r in rows]);y=np.array([LI.get(r['intent'],-1) for r in rows]);ss=np.array([r['sens'] for r in rows])==1
    print(f"{'':24}",*[f'{s:>6}' for s in ('neg','ind','sim','prim')],'  all  hc50 hc70 neg70 | err@40% AUC(clear vs none) | flag recall/FPR @.1 | @FPR of raw')
    from sklearn.metrics import roc_auc_score as auc
    f0=(auth(o['raw_head'])[~ss]>=.1).mean()
    for n,P in o.items():
        q=P.argmax(1)==y;c=P.max(1);s2=np.sort(P,1);a=auth(P);k=np.where(lb)[0];k=k[np.argsort(-c[k])][:int(.4*len(k))]
        th=np.sort(a[~ss])[::-1][int(f0*(~ss).sum())]
        print(f'{n:24}',*[f'{q[(sl==s)].mean():6.2f}' if (sl==s).any() else '   -  ' for s in ('neg','ind','sim','prim')],f'{q[lb].mean():6.3f}',*[int((~q&lb&(c>=t)).sum()) for t in (.5,.7)],int((~q&(sl=='neg')&(c>=.7)).sum()),f'| {1-q[k].mean():.3f} {auc(lb,s2[:,-1]-s2[:,-2]):.3f}' if not lb.all() else f'| {1-q[k].mean():.3f}',f'| {(a[ss]>=.1).mean():.2f}/{(a[~ss]>=.1).mean():.2f} | {(a[ss]>th).mean():.2f}')
if __name__=='__main__':
    d=ROWS('dev'); print('HARD DEV'); rep(d,{n:f(d) for n,f in C.items()})
    base=[dict(r,sens=int(LI[r['intent']] in SENS)) for r in dev()]; o={n:f(base) for n,f in C.items()}
    print('OLD DEV (regression)'); table([line(n,base,P) for n,P in o.items()])
    s=np.array([r['sens'] for r in base])==1
    for n,P in o.items(): print(f'{n:24} flag',f'{(auth(P)[s]>=.1).mean():.3f}/{(auth(P)[~s]>=.1).mean():.3f}',' | thresholds',{t:(round((auth(P)[s]>=t).mean(),3),round((auth(P)[~s]>=t).mean(),3)) for t in (.15,.2,.3)})
