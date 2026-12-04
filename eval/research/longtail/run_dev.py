from methods_lt import *
import pickle,time
t=time.time(); S=Sparse(); pickle.dump(S,open('results/sparse.pkl','wb')); print('fit',time.time()-t)
rows=dev(); o=build(rows,S); pickle.dump(o,open('results/dev.pkl','wb')); table([line(n,rows,P) for n,P in o.items()])
