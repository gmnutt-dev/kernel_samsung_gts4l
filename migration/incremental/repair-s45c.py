#!/usr/bin/env python3
"""Repair inherited display ESD condition and sidetone input validation."""
import pathlib, hashlib, sys
root=pathlib.Path(sys.argv[1])
plan=[["drivers/video/fbdev/msm/mdss_dsi_status.c","6892492d13cc1e63e3d615a415acfcbe51852566","fe0fab1a7a0984aa4288ca0c405eba92119e8a03",[["if (!ctrl_pdata->status_mode == ESD_REG_IRQ)","if (ctrl_pdata->status_mode != ESD_REG_IRQ)"]]],["sound/soc/msm/qdsp6v2/msm-pcm-voice-v2.c","2615ee61db21e40d189846cf6c2985ba56c6e43a","ff8665011b77bb7585705aadaaa513bb58c916a5",[["bool sidetone_enable = ucontrol->value.integer.value[0];","long sidetone_enable = ucontrol->value.integer.value[0];"],["if (sidetone_enable < 0) {","if (sidetone_enable < 0 || sidetone_enable > 1) {"],["Invalid arguments sidetone enable %d","Invalid arguments sidetone enable %ld"],["AFE Sidetone enable=%d session_id=0x%x ret=%d","AFE Sidetone enable=%ld session_id=0x%x ret=%d"]]]]
def blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
updates={}
for name,before,after,edits in plan:
    p=root/name
    data=p.read_bytes()
    assert blob(data)==before,(name,'input')
    for a,b in edits:
        a,b=a.encode(),b.encode()
        assert data.count(a)==1,(name,a)
        data=data.replace(a,b)
    assert blob(data)==after,(name,'output',blob(data))
    updates[p]=data
for p,data in updates.items():
    p.write_bytes(data)
    print('S45c repaired',p.relative_to(root),blob(data))
