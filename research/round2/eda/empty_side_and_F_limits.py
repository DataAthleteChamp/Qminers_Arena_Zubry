import numpy as np, sys
z=np.load(sys.argv[1]); G=5000
def ff(a):
    a=a.astype(float); a[a<=0]=np.nan
    i=np.where(np.isfinite(a),np.arange(len(a)),0); np.maximum.accumulate(i,out=i); a=a[i]
    a[:np.argmax(np.isfinite(a))]=a[np.argmax(np.isfinite(a))]; return a
rb, ra = z["g_bb"], z["g_ba"]
bb, ba = ff(rb), ff(ra); mid=(bb+ba)/2; d=np.diff(mid); gt=z["g_t"]; T=gt[-1]/1e6
emp=(rb<=0)|(ra<=0)
# episodes of an empty side
e=emp.astype(int); st=np.where(np.diff(e)==1)[0]+1; en=np.where(np.diff(e)==-1)[0]+1
if en[0]<st[0]: en=en[1:]
L=min(len(st),len(en)); dur=(en[:L]-st[:L])*5
print(f"empty-side episodes: {L}, per 100s {L/T*100:.2f}, dur ms q50/q90/max {np.median(dur):.0f}/{np.quantile(dur,.9):.0f}/{dur.max()}")
# mid change across empty episode: from before start to 5ms after end (ticks), signed by swept side
side_ask = ra[st[:L]]<=0
jump = mid[np.minimum(en[:L]+1,len(mid)-1)] - mid[st[:L]-1]
print("abs mid change across empty episode q50/q90/q99/max:", np.quantile(np.abs(jump),[.5,.9,.99]).round(1), np.abs(jump).max())
print("signed (ask empty -> +): mean", np.mean(np.where(side_ask,jump,-jump)).round(2))
# share of total |RV| from 5ms steps that touch an empty episode
inemp=emp[1:]|emp[:-1]
print("RV share of 5ms steps adjacent to empty side:", ((d[inemp]**2).sum()/(d**2).sum()).round(3), " time share:", inemp.mean().round(5))
big=np.abs(d)>=5
print("|dmid|>=5 steps:",big.sum()," share adjacent to empty side:", inemp[big].mean().round(3))
# F aggressiveness: limit price vs opposite best (ticks through)
px, dr, abb, aba, dep, tr, vol = (z[f"ag_{k}"] for k in ("px","dir","bb","ba","depleted","traded","vol"))
thr=np.where(dr>0, px-aba, abb-px)
u,c=np.unique(np.clip(thr,-5,30),return_counts=True)
print("F limit ticks through opposite best (clipped):",dict(zip(u.tolist(),(c/len(thr)).round(4).tolist())))
print("F fill ratio traded/vol: mean",(tr/np.maximum(vol,1)).mean().round(3)," frac full", (tr==vol).mean().round(3))
# how many F empty the whole side (side empty right after)
gi=np.clip(np.ceil(z["ag_t"]/G).astype(int)-1,0,len(rb)-1)
after_empty=np.where(dr>0, ra[gi]<=0, rb[gi]<=0)
print("F that leave opposite side empty at next grid:", after_empty.sum(), "vol of those: q50", np.median(vol[after_empty]) if after_empty.any() else None)
# top-of-book liquidity relative to F size: P(F vol > L1+L2 opposite)
vb,va=z["g_vb"],z["g_va"]; gpre=np.clip(z["ag_t"]//G-1,0,len(rb)-1)
opp12=np.where(dr>0, va[0][gpre]+va[1][gpre], vb[0][gpre]+vb[1][gpre])
print("P(F vol > opp L1+L2):",(vol>opp12).mean().round(4))
