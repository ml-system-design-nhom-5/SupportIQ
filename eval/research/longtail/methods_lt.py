"""Candidates. Each maps rows -> prob matrix (n,46). Params set on dev only."""
from common import *
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.preprocessing import normalize
import scipy.sparse as sp
SENT=re.compile(r'(?<=[.!?;])\s+|\n+|\s+[—–]\s+|\s--\s')
REQ=re.compile(r"\?|\b(can|could|would|will) (you|i|someone|somebody)\b|\bplease\b|\bi('d| would)? (want|need|like|wish|expect)\b|\bhow (do|can|long|much|many)\b|\b(where|when|why|what|which|is there|do you|are you|has my|is my)\b|\bhelp\b|\bmy (order|refund|payment|package|parcel|card)\b|\[ORDER_ID\]|\b(never|not|n't|still|wrong|missing|broken|damaged|cracked)\b",re.I)
def sents(t):
    s=[x.strip() for x in SENT.split(norm(t)) if x and x.strip()]; o=[]
    for x in s:
        if o and len(x.split())<3: o[-1]+=' '+x
        else: o.append(x)
    return o or [norm(t)]
def windows(t,w=24,step=12):
    """Sentences; any sentence over 2w tokens becomes sliding windows of w tokens."""
    out=[]
    for s in sents(t):
        e=enc(s)
        if len(e)<=int(1.5*w): out.append(e)
        else: out+=[e[i:i+w] for i in range(0,max(1,len(e)-w+step),step)]
    return out
class Sparse:
    def __init__(s):
        bt,sup=train(); g=random.Random(0); g.shuffle(bt)
        s.X=[norm(x) for _,x in bt]+[x for _,x in sup]; s.y=np.array([LI[y] for y,_ in bt]+[LI[y] for y,_ in sup]); wt=np.array([1.]*len(bt)+[8.]*len(sup))
        s.w=TfidfVectorizer(ngram_range=(1,2),sublinear_tf=True,min_df=2); s.c=TfidfVectorizer(analyzer='char_wb',ngram_range=(3,5),sublinear_tf=True,min_df=5,max_features=60000)
        W=s.w.fit_transform(s.X); C=s.c.fit_transform(s.X)
        s.lw=LogisticRegression(C=10,max_iter=200).fit(W,s.y,wt)
        s.lh=LogisticRegression(C=10,max_iter=100).fit(sp.hstack([W,C]).tocsr(),s.y,wt)
        I=[np.where(s.y==k)[0] for k in range(46)]
        s.P=normalize(sp.vstack([sp.csr_matrix(W[i].multiply(wt[i][:,None]).mean(0)) for i in I]))
        u=s.uv=TfidfVectorizer(ngram_range=(1,1),min_df=2,use_idf=True,norm=None); TF=sp.csr_matrix(u.fit_transform(s.X));
        tf=TF.copy(); tf.data=tf.data/np.repeat(1,tf.nnz); idf=u.idf_; tf=tf@sp.diags(1/idf); dl=np.asarray(tf.sum(1)).ravel(); rows=np.repeat(np.arange(tf.shape[0]),np.diff(tf.indptr))
        tf.data=tf.data*2.2/(tf.data+1.2*(.25+.75*dl[rows]/dl.mean())); s.B=(tf@sp.diags(idf)).tocsr(); s.wt=wt
    def lr(s,T): return s.lw.predict_proba(s.w.transform(T))
    def hyb(s,T): return s.lh.predict_proba(sp.hstack([s.w.transform(T),s.c.transform(T)]).tocsr())
    def proto(s,T):
        x=(s.w.transform(T)@s.P.T).toarray(); return torch.softmax(torch.tensor(x*20),-1).numpy()
    def bm25(s,T,k=20):
        q=s.uv.transform(T); q.data[:]=1; S=(q@s.B.T).toarray(); out=[]
        for r in S:
            i=np.argpartition(-r,k)[:k]; v=np.bincount(s.y[i],weights=r[i],minlength=46); out.append(v/max(v.sum(),1e-9))
        return np.array(out)
    def phrase(s,T):
        if not hasattr(s,'R'):  # phrases with >=.9 purity and >=8 support in supplement+train
            v=TfidfVectorizer(ngram_range=(2,3),min_df=15,use_idf=False,norm=None,binary=True); X=v.fit_transform(s.X); N=np.array(X.sum(0)).ravel()
            K=np.stack([np.asarray(X[s.y==k].sum(0)).ravel() for k in range(46)]); s.R=(v,np.where((K/N)>=.9,np.log1p(K),0))
        x=s.R[0].transform(T)@s.R[1].T; x=np.asarray(x); t=x.sum(1,keepdims=True); return np.where(t>0,x/np.maximum(t,1e-9),1/46)
def direct(rows,f): return probs([f(r['text'],tok).content_ids for r in rows])
def multi(rows,fn,pool):
    """fn(text)->list of windows; pool(P,texts)->46"""
    W=[fn(r['text']) for r in rows]; flat=[w for x in W for w in x]; P=probs(flat); o=[];i=0
    for x,r in zip(W,rows): o.append(pool(P[i:i+len(x)],x,r)); i+=len(x)
    return np.stack(o)
ent=lambda P:-(P*np.log(P+1e-12)).sum(1)
def p_mean(P,x,r): return P.mean(0)
def p_max(P,x,r): return P[P.max(1).argmax()]
def p_noisy(P,x,r): q=1-np.prod(1-P,0); return q/q.sum()
def p_ent(P,x,r):
    w=np.exp(-2*ent(P)); w/=w.sum(); return (w[:,None]*P).sum(0)
def p_cue(P,x,r):
    w=np.array([1+ .0*0 for _ in x]);k=np.array([bool(REQ.search(tok.decode(e))) for e in x])
    w=np.exp(-2*ent(P))*np.where(k,1.,.35); w/=w.sum(); return (w[:,None]*P).sum(0)
def p_cuemax(P,x,r):
    k=np.array([1. if REQ.search(tok.decode(e)) else .6 for e in x]); return P[(P.max(1)*k).argmax()]
def cuesel(t):
    S=sents(t); k=[s for s in S if REQ.search(s)] or S; e=enc(' '.join(k)); return e if len(e)<=62 else e[:31]+e[-31:]
def ht(h): return lambda t:(lambda e:e if len(e)<=62 else e[:h]+e[-(62-h):])(enc(t))
def gated(rows,base,alt,min_tok=0):
    g=np.array([len(enc(r['text']))>min_tok and len(sents(r['text']))>1 or len(enc(r['text']))>62 for r in rows]); return np.where(g[:,None],alt,base)
def build(rows,S):
    T=[norm(r['text']) for r in rows]; o={}
    raw=o['raw_head']=direct(rows,ME.raw_head); o['tail_64']=direct(rows,ME.tail_64); o['head_tail_guarded']=direct(rows,ME.head_tail_guarded)
    o['A conservative_discourse']=direct(rows,ME.conservative_discourse)
    o['A head31+tail31']=probs([ht(31)(t) for t in T]); o['A head44+tail18']=probs([ht(44)(t) for t in T]); o['A cue-sentence select']=probs([cuesel(t) for t in T])
    def sel(t):
        x=sents(t); q=S.lr(x).max(1); keep=set();
        for i in np.argsort(-q):
            if sum(len(enc(x[j])) for j in keep|{i})<=40 or not keep: keep.add(i)
        return enc(' '.join(x[j] for j in sorted(keep)))
    o['A tfidf-sentence select']=probs([sel(t) for t in T])
    for n,f in (('B word tfidf LR',S.lr),('B word+char LR',S.hyb),('B phrase',S.phrase),('C bm25',S.bm25),('C prototypes',S.proto)): o[n+' alone']=f(T)
    hw=S.hyb(T)
    def maxs(f): return np.stack([(lambda P:P[P.max(1).argmax()])(f(sents(t))) for t in T])
    hs=o['B word+char LR best-sentence']=maxs(S.hyb); o['C bm25 best-sentence']=maxs(S.bm25)
    for w in (.2,.35,.5): o[f'B raw+LR w{w}']=(1-w)*raw+w*hw
    for w in (.1,.3): o[f'C raw+bm25 w{w}']=(1-w)*raw+w*o['C bm25 alone']; o[f'C raw+proto w{w}']=(1-w)*raw+w*o['C prototypes alone']
    o['B raw+phrase w.2']=.8*raw+.2*o['B phrase alone']
    srt=np.sort(raw,1)
    for th in (.3,.5,.7): o[f'D top1<{th}->LR']=np.where((srt[:,-1]<th)[:,None],hw,raw)
    for m in (.1,.2,.4): o[f'D margin<{m}->LR among top2']=np.stack([ (lambda q:(lambda z:z/z.sum())(np.where(np.isin(np.arange(46),np.argsort(-p)[:2]),p*(q+1e-3),1e-6)))(q) if b[-1]-b[-2]<m else p for p,q,b in zip(raw,hw,srt)])
    for n,f in (('mean',p_mean),('max',p_max),('noisyor',p_noisy),('entropy',p_ent),('cue-ent',p_cue),('cue-max',p_cuemax)): o['E sent '+n]=multi(rows,windows,f)
    for n,f in (('max',p_max),('entropy',p_ent)):
        o[f'E slide62 {n}']=multi(rows,lambda t:(lambda e:[e] if len(e)<=62 else [e[:62],e[-62:]])(enc(t)),f)
        o[f'E slide24 {n}']=multi(rows,lambda t:(lambda e:[e] if len(e)<=24 else [e[i:i+24] for i in range(0,len(e)-12,12)])(enc(t)),f)
    for g in (30,45,62): o[f'E sent entropy if>{g}']=gated(rows,raw,o['E sent entropy'],g); o[f'E sent max if>{g}']=gated(rows,raw,o['E sent max'],g)
    o['E sent entropy + raw']=.5*raw+.5*o['E sent entropy']
    S_=o['E sent entropy']
    for w in (.2,.35,.5): o[f'H sent-ent+LRbest w{w}']=(1-w)*S_+w*hs
    for w in (.2,.35,.5): o[f'H sent-max+LRbest w{w}']=(1-w)*o['E sent max']+w*hs
    return o
def line(n,rows,P,mask=None):
    y=np.array([r['intent'] for r in rows]); pr=np.array([LAB[i] for i in P.argmax(1)]); c=P.max(1); ok=y==pr; rare=np.array([i not in CORE for i in y])
    f=lambda m: macro_f1(list(y[m]),list(pr[m]))
    s=[(r['slice']) for r in rows]
    return dict(name=n,acc=ok.mean(),F1=macro_f1(list(y),list(pr)),rare=ok[rare].mean(),rF1=f(rare),hc70=int((~ok&(c>=.7)).sum()),hc95=int((~ok&(c>=.95)).sum()),**{k:ok[np.array(s)==k].mean() for k in dict.fromkeys(s)})
def table(ls):
    print(f"{'':32}"+' '.join(f'{k[:9]:>9}' for k in list(ls[0])[1:]))
    for l in ls: print(f"{l['name']:32}"+' '.join(f'{v:9.3f}' if not isinstance(v,int) else f'{v:9d}' for v in list(l.values())[1:]))
