import hard
from hard2 import *
B3=lambda r:mix(r,windows,.34,.33,.33)
def scope_on():
    hard.DIS=globals()['DIS2']; hard.TAIL=globals()['TAIL2']
DIS1,TAIL1=hard.DIS,hard.TAIL
DIS2=re.compile(DIS1.pattern.replace('|already',''),re.I); TAIL2=re.compile(r"\s+(?:instead of|rather than)\s+.{3,60}$",re.I)
import hard2
def narrow(f):
    def g(r):
        for m in (hard,hard2): m.DIS,m.TAIL=DIS2,TAIL2
        try: return f(r)
        finally:
            for m in (hard,hard2): m.DIS,m.TAIL=DIS1,TAIL1
    return g
N=narrow(lambda r:mix(r,scoped,.34,.33,.33))
def blend(r): return .5*B3(r)+.5*N(r)
def short_only(r): P=B3(r);Q=N(r);g=np.array([len(enc(x['text']))<=62 for x in r]);return np.where(g[:,None],Q,P)
def veto(r): # keep B3 unless filter disagrees; then use filtered label at capped confidence (mixture)
    P=B3(r);Q=N(r);d=P.argmax(1)!=Q.argmax(1); return np.where(d[:,None],.5*P+.5*Q,P)
C3={'raw_head':C2['raw_head'],'prev winner (win+LR)':C2['prev winner (win+LR)'],'win+LR+probe':B3,'narrow':N,'blend':blend,'short_only':short_only,'veto':veto}
if __name__=='__main__':
    d=ROWS('dev'); base=[dict(r,sens=int(LI[r['intent']] in SENS)) for r in dev()]; rep(d,{n:f(d) for n,f in C3.items()}); table([line(n,base,f(base)) for n,f in C3.items()])
    a=base+d; ss=np.array([r['sens'] for r in a])==1
    for n in ('win+LR+probe','short_only','blend'): x=auth(C3[n](a)); print(n,[(t,round((x[ss]>=t).mean(),3),round((x[~ss]>=t).mean(),3)) for t in (.1,.12,.13,.15,.2)])
    m=sum(len(windows(r['text']))>1 for r in d); print(m)
