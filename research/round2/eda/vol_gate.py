import numpy as np, sys
z=np.load(sys.argv[1]); G=5000
def ff(a):
    a=a.astype(float); a[a<=0]=np.nan
    i=np.where(np.isfinite(a),np.arange(len(a)),0); np.maximum.accumulate(i,out=i); a=a[i]
    a[:np.argmax(np.isfinite(a))]=a[np.argmax(np.isfinite(a))]; return a
bb,ba=ff(z["g_bb"]),ff(z["g_ba"]); mid=(bb+ba)/2; n=len(mid)
gi=lambda t: np.clip(np.ceil(t/G).astype(np.int64)-1,0,n-1)
mt,ms,mp,mq=z["mk_t"],z["mk_side"],z["mk_px"],z["mk_qty"].astype(float)
sg=np.where(ms==0,1.,-1.); mo=sg*(mid[gi(mt+5_000_000)]-mp)
for B in (10,30,60):
    nb=n//(B*200); blk=(mt//(B*1_000_000)).astype(int); okk=blk<nb
    vol=np.bincount(blk[okk],weights=mq[okk],minlength=nb); pnl=np.bincount(blk[okk],weights=(mq*mo)[okk],minlength=nb)
    m1=mid[:nb*B*200:200].reshape(nb,B)  # 1s samples per block
    rv=np.sqrt((np.diff(m1,axis=1)**2).mean(1))
    prev=rv[:-1]; nxt=pnl[1:]/np.maximum(vol[1:],1); w=vol[1:]
    qs=np.quantile(prev,[.25,.5,.75,.9])
    out=[]
    for lo,hi in ((-1,qs[0]),(qs[0],qs[1]),(qs[1],qs[2]),(qs[2],qs[3]),(qs[3],1e9)):
        m=(prev>lo)&(prev<=hi); out.append(f"{(pnl[1:][m].sum()/vol[1:][m].sum()):+.3f}")
    print(f"block {B}s: trailing-vol quartiles(+q90) -> next-block maker mo5s per lot:",out," corr(prev_rv, next_mo)=",np.corrcoef(prev,nxt)[0,1].round(3))
