from round2 import *
import time, resource, os
def locked(rows): return both(rows,S.lr,.5,p_ent)
METH={'raw_head':lambda r:direct(r,ME.raw_head),'tail_64':lambda r:direct(r,ME.tail_64),'head_tail_guarded':lambda r:direct(r,ME.head_tail_guarded),
'A conservative_disc':lambda r:direct(r,ME.conservative_discourse),'A head31+tail31':lambda r:probs([ht(31)(q['text']) for q in r]),'A cue-sent select':lambda r:probs([cuesel(q['text']) for q in r]),
'B LRw whole msg':lambda r:S.lr([norm(q['text']) for q in r]),'B LRw per window':lambda r:both(r,S.lr,1.,p_ent),'B raw+LRw whole':lambda r:.5*direct(r,ME.raw_head)+.5*S.lr([norm(q['text']) for q in r]),
'C bm25':lambda r:S.bm25([norm(q['text']) for q in r]),'C proto':lambda r:S.proto([norm(q['text']) for q in r]),
'D top1<.7->LRw':lambda r:(lambda a:np.where((a.max(1)<.7)[:,None],S.lr([norm(q['text']) for q in r]),a))(direct(r,ME.raw_head)),
'E windows only ent':lambda r:both(r,None,0,p_ent),'E windows only max':lambda r:both(r,None,0,p_max),
'LOCKED win+LRw ent':locked,'H win+LRw max':lambda r:both(r,S.lr,.5,p_max),'H win+LRw mean':lambda r:both(r,S.lr,.5,p_mean)}
def cluster_ci(rows,a,b,n=4000):
    u=np.array([r.get('unit',r['id']) for r in rows]); U=np.unique(u); d=np.array([ (a-b)[u==k].sum() for k in U]); c=np.array([(u==k).sum() for k in U]); g=np.random.default_rng(1)
    x=[(lambda i:d[i].sum()/c[i].sum())(g.integers(0,len(U),len(U))) for _ in range(n)]; return np.percentile(x,[2.5,97.5]).round(3)
D={'ACM':acm(),'UNSEEN':unseen()}
sens=[LI[i] for i in ('cancel_order','request_refund','return_product','payment_issue')]
for nm,rows in D.items():
    o={n:f(rows) for n,f in METH.items()}; print('\n##',nm); table([line(n,rows,P) for n,P in o.items()])
    y=np.array([LI[r['intent']] for r in rows]); ok={n:(P.argmax(1)==y) for n,P in o.items()}; L='LOCKED win+LRw ent'
    for n in ('raw_head','tail_64','head_tail_guarded','E windows only ent','B LRw per window','B raw+LRw whole','B LRw whole msg'):
        w=int((ok[L]&~ok[n]).sum());l=int((~ok[L]&ok[n]).sum()); print('LOCKED vs',n,w,'wins',l,'losses p',f'{mcnemar_exact(w,l):.1e}','clusterCI',cluster_ci(rows,ok[L]*1.,ok[n]*1.))
    ss=np.isin(y,sens); lng=np.array([len(enc(r['text']))>62 for r in rows])
    for n in ('raw_head','tail_64','head_tail_guarded','E windows only ent','LOCKED win+LRw ent','H win+LRw max'):
        P=o[n];c=P.max(1);f=P[:,sens].max(1)>=.1; q=ok[n]
        print(f'{n:22} auth recall {f[ss].mean():.3f} falseflag {f[~ss].mean():.3f} | correct/wrong @.7 {(q&(c>=.7)).sum()}/{(~q&(c>=.7)).sum()} @.95 {(q&(c>=.95)).sum()}/{(~q&(c>=.95)).sum()} | >62tok acc {q[lng].mean():.3f} n{lng.sum()} short {q[~lng].mean():.3f}')
    if nm=='UNSEEN':
        al=[i for i,r in enumerate(rows) if not r['slice'].startswith('pos')]+[i for i,r in enumerate(rows) if r['slice']=='pos_alone']; print('short+alone raw/LOCKED',ok['raw_head'][al].mean(),ok[L][al].mean(),len(al))
    Y=[LAB[i] for i in y]; pc={n:per_class(Y,[LAB[i] for i in o[n].argmax(1)]) for n in ('raw_head','tail_64','head_tail_guarded',L)}
    for k in pc[L]: print(f'  {k:24}',pc[L][k]['support'],*[f"{pc[n][k]['f1']:.2f}" for n in pc])
    print('LOCKED remaining errors');
    for i in np.where(~ok[L])[0][:200]:
        if nm=='UNSEEN' and (rows[i]['slice'] in('indirect','ambiguous','pos_alone')): print('  ',rows[i]['slice'],LAB[y[i]],'->',LAB[o[L][i].argmax()],f'{o[L][i].max():.2f}',rows[i]['request'][:80])
    print('losses vs raw',[(rows[i]['id'],LAB[y[i]],LAB[o[L][i].argmax()]) for i in np.where(~ok[L]&ok['raw_head'])[0]][:25])
# preservation
print('\n## preservation on UNSEEN long: share of messages whose full request reaches model')
lr=[r for r in D['UNSEEN'] if r['slice'].startswith('pos') and r['slice']!='pos_alone']
def seen(ids,rq):
    s=' '.join(map(str,ids)); return f' {" ".join(map(str,enc(rq)))} ' in f' {s} '
F={'raw_head':lambda t:[ME.raw_head(t,tok).content_ids],'tail_64':lambda t:[ME.tail_64(t,tok).content_ids],'htg':lambda t:[ME.head_tail_guarded(t,tok).content_ids],'cons_disc':lambda t:[ME.conservative_discourse(t,tok).content_ids],'ht31':lambda t:[ht(31)(t)],'cue-select':lambda t:[cuesel(t)],'LOCKED':windows}
for n,f in F.items():
    print(n,'request kept',round(np.mean([any(seen(w,r['request']) for w in f(r['text'])) for r in lr]),3),'control(request deleted) kept',np.mean([any(seen(w,r['request']) for w in f(r['text'].replace(r['request'],''))) for r in lr]),
      'token coverage',round(np.mean([min(1,len(set(x for w in f(r['text']) for x in w)&set(enc(r['text'])))/len(set(enc(r['text'])))) for r in D['ACM']]),3))
# latency
torch.set_num_threads(2); texts=[r['text'] for r in D['ACM']]+[r['text'] for r in D['UNSEEN']]
def fwd(b,n):
    ids=torch.zeros((len(b),n),dtype=torch.long);am=torch.zeros((len(b),n),dtype=torch.long)
    for j,k in enumerate(b): s=[101,*k,102];ids[j,:len(s)]=torch.tensor(s);am[j,:len(s)]=1
    with torch.no_grad(): return torch.softmax(model(input_ids=ids,attention_mask=am).logits,-1).numpy()
def lat(pre,pad64):
    a,b=[],[]
    for t in texts:
        s=time.perf_counter();w=pre(t);e=time.perf_counter()
        n=64 if pad64 else max(map(len,w))+2; fwd([list(x) for x in w],n)
        if not pad64: e2=time.perf_counter();S.lr([tok.decode(x) for x in w]);lrms=(time.perf_counter()-e2)*1e3
        z=time.perf_counter();a.append((e-s)*1e3+(0 if pad64 else lrms));b.append((z-s)*1e3)
    return np.percentile(a,[50,95]).round(2),np.percentile(b,[50,95]).round(1)
for n in ('raw_head','tail_64','htg'): lat(F[n],True); print(n,'pre p50/p95, total',*lat(F[n],True))
print('LOCKED (pre incl. LR)',*lat(windows,False),'windows/message',np.percentile([len(windows(t)) for t in texts],[50,95,100]))
import pickle; b=len(pickle.dumps((S.w,S.lw))); print('LRw artifact MB',b/1e6,'coef MB',S.lw.coef_.nbytes/1e6,'feats',S.lw.coef_.shape)
