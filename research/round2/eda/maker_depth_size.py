import numpy as np, sys
z=np.load(sys.argv[1]); G=5000
def ff(a):
    a=a.astype(float); a[a<=0]=np.nan
    i=np.where(np.isfinite(a),np.arange(len(a)),0); np.maximum.accumulate(i,out=i); a=a[i]
    a[:np.argmax(np.isfinite(a))]=a[np.argmax(np.isfinite(a))]; return a
bb,ba=ff(z["g_bb"]),ff(z["g_ba"]); mid=(bb+ba)/2; n=len(mid)
gi=lambda t: np.clip(np.ceil(t/G).astype(np.int64)-1,0,n-1)
at=z["ag_t"]; abb=z["ag_bb"]; aba=z["ag_ba"]; avol=z["ag_vol"]
mt,ms,mp,mq=z["mk_t"],z["mk_side"],z["mk_px"],z["mk_qty"].astype(float)
k=np.searchsorted(at,mt,side="right")-1
assert (at[k]==mt).all()
best=np.where(ms==0,abb[k],aba[k]); pre_mid=(abb[k]+aba[k])/2
depth=np.where(ms==0,best-mp,mp-best)
sg=np.where(ms==0,1.,-1.)
T=z["g_t"][-1]/1e6
print("depth  vol_share  lots/s  edge_vs_premid  mo1s  mo5s  mo30s   liq5s")
for lo,hi in ((0,0),(1,1),(2,2),(3,5),(6,10),(11,999)):
    m=(depth>=lo)&(depth<=hi)
    if m.sum()==0: continue
    w=mq[m]
    out=[np.average(sg[m]*(pre_mid[m]-mp[m]),weights=w)]
    for h in (1,5,30):
        j=gi(mt[m]+h*1_000_000); out.append(np.average(sg[m]*(mid[j]-mp[m]),weights=w))
    j=gi(mt[m]+5_000_000); liq=np.where(ms[m]==0,bb[j]-mp[m],mp[m]-ba[j]); out.append(np.average(liq,weights=w))
    print(f"{lo:>2}-{hi:<3} {w.sum()/mq.sum():8.4f} {w.sum()/T:7.2f} "+" ".join(f"{x:+7.3f}" for x in out))
print("\nby aggressor size (depth 0 only): vol_share mo1s mo5s")
for lo,hi in ((1,20),(21,60),(61,150),(151,500),(501,1500),(1501,10**9)):
    m=(depth==0)&(avol[k]>=lo)&(avol[k]<=hi); w=mq[m]
    r=[]
    for h in (1,5):
        j=gi(mt[m]+h*1_000_000); r.append(np.average(sg[m]*(mid[j]-mp[m]),weights=w))
    print(f"F {lo}-{hi}: {w.sum()/mq.sum():.4f} {r[0]:+.3f} {r[1]:+.3f}")
print("\ndeep fills: distinct aggressor events & 30s-clusters, per-event 5s markout")
for lo in (3,6,11):
    m=depth>=lo
    ev=np.unique(k[m]); cl=np.unique(mt[m]//30_000_000)
    j=gi(mt[m]+5_000_000); mo=sg[m]*(mid[j]-mp[m])
    # per-event volume-weighted
    evm=np.array([np.average(mo[k[m]==e],weights=mq[m][k[m]==e]) for e in ev])
    print(f"depth>={lo}: events={len(ev)} clusters30s={len(cl)} lots={mq[m].sum():.0f} event-mean mo5s={evm.mean():+.2f} median={np.median(evm):+.2f} frac>0={np.mean(evm>0):.2f}")
