import socket, struct, random, sys, concurrent.futures as cf
SRV=("192.168.0.121",53)
def q(name):
    tid=random.randint(0,65535)
    pkt=struct.pack(">HHHHHH",tid,0x0100,1,0,0,0)+b"".join(bytes([len(p)])+p.encode() for p in name.split("."))+b"\0"+struct.pack(">HH",1,1)
    for attempt in range(2):
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(3)
        try:
            s.sendto(pkt,SRV); r,_=s.recvfrom(1500)
        except socket.timeout: continue
        finally: s.close()
        rc=r[3]&0xF; an=struct.unpack(">H",r[6:8])[0]
        if rc==3: return "NXDOMAIN"
        if an==0: return "NOANSWER"
        # find first A record
        i=12
        while r[i]: i+=r[i]+1
        i+=5
        for _ in range(an):
            if r[i]&0xC0==0xC0: i+=2
            else:
                while r[i]: i+=r[i]+1
                i+=1
            t,c,ttl,l=struct.unpack(">HHIH",r[i:i+10]); i+=10
            if t==1: return ".".join(map(str,r[i:i+4]))
            i+=l
        return "CNAME-only"
    return "TIMEOUT"
for f in sys.argv[1:]:
    ds=[l.strip() for l in open(f) if l.strip() and l.strip() not in ("www.w3.org",)]
    with cf.ThreadPoolExecutor(6) as ex: res=list(ex.map(q,ds))
    blk=[d for d,r in zip(ds,res) if r=="0.0.0.0"]
    nx=[d for d,r in zip(ds,res) if r in("NXDOMAIN","NOANSWER")]
    to=[d for d,r in zip(ds,res) if r=="TIMEOUT"]
    ok=[(d,r) for d,r in zip(ds,res) if r not in("0.0.0.0","NXDOMAIN","NOANSWER","TIMEOUT")]
    print(f"\n=== {f.split('/')[-1]}: {len(ds)} | BLOCKED {len(blk)} ({len(blk)*100//len(ds)}%) | resolves real IP {len(ok)} | NXDOMAIN/empty {len(nx)} | timeout {len(to)}")
    print("  passed (real IP):", " ".join(d for d,_ in ok))
    if to: print("  timeout:", " ".join(to))
