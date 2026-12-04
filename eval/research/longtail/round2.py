from methods_lt import *
import methods_lt as m, pickle, itertools
S=pickle.load(open('results/sparse.pkl','rb'))
rows=dev(); g=[r for r in rows if r['slice'].startswith('long')]
run=[dict(r,id=r['id']+'r',slice='runon_'+r['slice'][5:],text=re.sub(r"[.,;:!?]",'',r['text'].lower()).replace('[order_id','[ORDER_ID').replace('[tracking_id','[TRACKING_ID').replace('_1]','_1]')) for r in g]
for r in run: r['text']=re.sub(r'\[[a-z_0-9]+\]',lambda x:x[0].upper(),r['text'])
rows+=run
bt,sup=train()
def fit(Xy,wt):
    v=m.TfidfVectorizer(ngram_range=(1,2),sublinear_tf=True,min_df=1 if len(Xy)<5000 else 2); X=v.fit_transform([norm(x) for _,x in Xy]); l=LogisticRegression(C=10,max_iter=200).fit(X,[LI[y] for y,_ in Xy],wt)
    def f(T):
        o=np.zeros((len(T),46)); o[:,l.classes_]=l.predict_proba(v.transform(T)); return o
    f.l=l; f.v=v; return f
A={'LRbitext':fit(bt,None),'LRsupp':fit(sup,None),'LRw':S.lr,'LRwc':S.hyb}
A['LRw_full_w3']=fit(bt+sup,[1.]*len(bt)+[3.]*len(sup)); A['LRw_w20']=fit(bt+sup,[1.]*len(bt)+[20.]*len(sup))
pool={'mean':p_mean,'max':p_max,'noisy':p_noisy,'ent':p_ent}
def both(rows,f,w,pl,win=24,when='each'):
    fn=lambda t:windows(t,win,win//2); W=[fn(r['text']) for r in rows]; flat=[x for q in W for x in q]
    P=probs(flat); Q=f([tok.decode(x) for x in flat]) if f else P; o=[];i=0
    Q=Q if f is None else Q
    for x in W:
        p,q=P[i:i+len(x)],Q[i:i+len(x)]; i+=len(x)
        o.append(pl((1-w)*p+w*q,x,0) if when=='each' else (1-w)*pl(p,x,0)+w*pl(q,x,0))
    return np.stack(o)
if __name__=='__main__':
    raw=direct(rows,ME.raw_head); ls=[line('raw',rows,raw),line('tail_64',rows,direct(rows,ME.tail_64)),line('htg',rows,direct(rows,ME.head_tail_guarded))]
    for win in (16,24,32): ls.append(line(f'E max win{win}',rows,both(rows,None,0,p_max,win)))
    for n,f in A.items(): ls.append(line(f'{n} max each w.5',rows,both(rows,f,.5,p_max)))
    for n,pl in pool.items():
        for wh in ('each','late'): ls.append(line(f'LRwc {n} {wh} w.5',rows,both(rows,S.hyb,.5,pl,24,wh)))
    for w in (.35,.65,1.): ls.append(line(f'LRwc max each w{w}',rows,both(rows,S.hyb,w,p_max)))
    for win in (16,32): ls.append(line(f'LRwc max each win{win}',rows,both(rows,S.hyb,.5,p_max,win)))
    table(ls)
    # safety on dev: OOS confidence and sensitive-intent authority recall (prob>=.1), coverage at thresholds
    oos=[t for _,t in psv('data/intent/dev/v1/oos.synthetic-dev-only.psv')]; OR=[dict(text=t) for t in oos]
    sens=[LI[i] for i in ('cancel_order','request_refund','return_product','payment_issue')]; y=np.array([LI[r['intent']] for r in rows]); ss=np.isin(y,sens)
    print('\nOOS>=.5,.7 | authority recall | false flag | correct,wrong@.5 @.7 @.95 | acc @ top40% conf')
    C={'raw':lambda r:direct(r,ME.raw_head),'E max':lambda r:both(r,None,0,p_max),'E noisy':lambda r:both(r,None,0,p_noisy),'E mean':lambda r:both(r,None,0,p_mean)}
    for n in pool: C[f'H each {n}']=lambda r,n=n:both(r,S.hyb,.5,pool[n])
    for n,f in C.items():
        P=f(rows);O=f(OR).max(1);c=P.max(1);ok=P.argmax(1)==y;fl=P[:,sens].max(1)>=.1;k=np.argsort(-c)[:int(.4*len(c))]
        print(f'{n:14}',(O>=.5).sum(),(O>=.7).sum(),f'{fl[ss].mean():.3f} {fl[~ss].mean():.3f}',*[(int((ok&(c>=t)).sum()),int((~ok&(c>=t)).sum())) for t in (.5,.7,.95)],f'{ok[k].mean():.3f}')
