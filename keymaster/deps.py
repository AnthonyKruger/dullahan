from pathlib import Path
import re,subprocess as sp
root=Path("root")
def file(img,name,target):
    if not target.exists():
        data=sp.check_output(['debugfs','-R','cat '+name,img],stderr=sp.DEVNULL)
        if not data.startswith(b'\x7fELF'):raise ValueError(name)
        target.write_bytes(data)
        target.chmod(0o700)
    return target
def requires(f):
    return re.findall(r'Shared library: \[(.*?)\]',sp.check_output(['readelf','-d',f],text=True))
file('com.android.runtime.img','/bin/linker64',root/'apex/com.android.runtime/bin/linker64')
queue=['android.hardware.keymaster@4.0.so','libc++.so','libhidlbase.so','libutils.so','libc.so','libdl.so','libm.so']
queue+=requires(file('system.img','/system/bin/hwservicemanager',root/'system/bin/hwservicemanager'))
seen=set()
while queue:
    name=queue.pop()
    if name in seen:continue
    seen.add(name)
    if name in ('libc.so','libm.so','libdl.so','libdl_android.so'):
        target=file('com.android.runtime.img','/lib64/bionic/'+name,root/'apex/com.android.runtime/lib64/bionic'/name)
    else:
        target=file('system.img','/system/lib64/'+name,root/'system/lib64'/name)
    queue.extend(requires(target))
print(len(seen),'libraries')
dst=root/'vendor/lib64'
dst.mkdir(parents=True,exist_ok=True)
hw=root/'vendor/bin/hw'
hw.mkdir(parents=True,exist_ok=True)
svc='android.hardware.keymaster@4.0-service.beanpod'
vimg='../storage/vendor.img'
target=file(vimg,'/bin/hw/'+svc,hw/svc)
queue=requires(target)
while queue:
    name=queue.pop()
    if (root/'system/lib64'/name).exists() or (root/'apex/com.android.runtime/lib64/bionic'/name).exists() or (dst/name).exists():continue
    try: t=file(vimg,'/lib64/'+name,dst/name)
    except ValueError: t=file('system.img','/system/lib64/'+name,dst/name)
    queue.extend(requires(t))
for partition, image, prefix, kind in [
        ('system', 'system.img', '/system', 'plat'),
        ('vendor', vimg, '', 'vendor')]:
    for rel in ('/etc/selinux/'+kind+'_hwservice_contexts', '/etc/vintf/manifest.xml'):
        dest=root/partition/rel.lstrip('/')
        dest.parent.mkdir(parents=True, exist_ok=True)
        data=sp.check_output(['debugfs','-R','cat '+prefix+rel,image],stderr=sp.DEVNULL)
        if not data: raise ValueError(rel)
        dest.write_bytes(data)
