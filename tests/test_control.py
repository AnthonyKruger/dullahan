import os, subprocess, tempfile, zlib
from pathlib import Path

root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as d:
    exe=Path(d)/'test'
    subprocess.run(['cc','-Wall','-Werror','-DFIXTURE',root/'recovery/control.c','-o',exe],check=True)
    path=Path(d)/'fixture'
    def record(a=0x5f,b=0x9e):
        page=bytearray(os.urandom(4096))
        page[2048:2080]=bytes(32)
        page[2052:2058]=b'BCAB\x01\x02'
        page[2060]=a
        page[2062]=b
        page[2076:2080]=zlib.crc32(page[2048:2076]).to_bytes(4,'little')
        return page
    def run(data,slot,success,action='confirm'):
        path.write_bytes(data)
        result=subprocess.run([exe,action],cwd=d,env={'SLOT':slot},capture_output=True)
        assert (result.returncode==0)==success,result.stdout
        if action=='status' or not success or data[2060 if slot=="a" else 2062]&128:
            assert path.read_bytes()==data
        return path.read_bytes()
    data=record()
    run(data,'a',True,'status')
    updated=run(data,'a',True)
    assert updated[2060]==0xdf and updated[:2060]==data[:2060] and updated[2061:2076]==data[2061:2076] and updated[2080:]==data[2080:]
    assert zlib.crc32(updated[2048:2076])==int.from_bytes(updated[2076:2080],'little')
    run(updated,'a',True)
    for slot in ('b','?'): run(data,slot,False)
    for bad in [data[:100],record(0),record(15),record(0x5f,0x1e),record(0x5f,0x80),record(0x51)]:
        run(bad,'a',False)
    for i in range(2048,2080):
        bad=data.copy()
        bad[i]^=1
        run(bad,'a',False)
    print('PASS active A only, preservation, idempotence, CRC and fallback guards')
    subprocess.run(['cc','-Wall','-Werror','-DFIXTURE','-DSERVER_SLOT',root/'recovery/control.c','-o',exe],check=True)
    data=record(0xde,0x5f)
    run(data,'b',True,'status')
    run(data,'a',False)
    run(data,'?',False)
    updated=run(data,'b',True)
    assert updated[2062]==0xdf and updated[:2062]==data[:2062] and updated[2063:2076]==data[2063:2076] and updated[2080:]==data[2080:]
    assert zlib.crc32(updated[2048:2076])==int.from_bytes(updated[2076:2080],'little')
    run(updated,'b',True)
    for bad in [data[:100],record(0xde,0),record(0xde,15),record(0x1e,0x5f),record(0x80,0x5f),record(0xdf,0x51)]:
        run(bad,'b',False)
    for i in range(2048,2080):
        bad=data.copy()
        bad[i]^=1
        run(bad,'b',False)
    print('PASS active B only, preservation, idempotence, CRC and fallback guards')
