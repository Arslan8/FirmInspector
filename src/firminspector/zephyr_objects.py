"""Read Zephyr's linked iterable tables on little-endian, 32-bit Cortex-M.

The two supported static-thread layouts have the same prefix and a 32/64-bit
timeout suffix. Require unique full-table decoding, validated guest pointers
and file-backed descriptors. Refuse unknown semaphore layouts symmetrically.
"""
import struct


def _names(im, lo, hi):
    names={}
    for objects in im.objects.values():
        for obj in objects:
            if obj.source=="symbol" and lo<=obj.addr<hi:
                names.setdefault(obj.addr,set()).add(obj.name)
    return {a:next(iter(n)) for a,n in names.items() if len(n)==1}


def _thread(im, addr, data, stride, name):
    owner,stack,size,entry,*rest = struct.unpack_from("<10I",data)
    priority=int.from_bytes(data[28:32],"little",signed=True)
    label=rest[-1]
    if (not im.contains(owner,1) or not im.contains(stack,1) or not size or size>1<<24
            or not im.contains(stack+size-1,1) or not entry&1 or not im.contains(entry & ~1,4)
            or not -128<=priority<=127):
        return None
    runtime_name = im.cstring(label) if label else None
    if label and runtime_name is None:
        return None
    desc_name=name.removeprefix("_k_thread_data_") if name and name.startswith("_k_thread_data_") else None
    return dict(site=addr,object=owner,entry=entry & ~1,entry_name=im.fn.get(entry & ~1),
                name=runtime_name or desc_name,priority=priority,api="K_THREAD_DEFINE",
                origin="static_descriptor",scope="unknown",evidence="zephyr_thread_initializer",
                stack=stack,stack_size=size)


def _sem(im, addr, data, stride, name):
    left,right,count,limit=struct.unpack_from("<4I",data)
    if left!=addr or right!=addr or limit==0 or count>limit:
        return None
    if stride==24 and struct.unpack_from("<2I",data,16)!=(addr+16,addr+16):
        return None
    return dict(site=addr,object=addr,name=name,initial_count=count,limit=limit,
                kind="binary" if limit==1 else "counting",api="K_SEM_DEFINE",
                origin="static_descriptor",scope="unknown",evidence="zephyr_semaphore_initializer")


def inspect_tables(im):
    result, coverage = {}, {}
    for kind, section, sizes, decode in (
        ("tasks","_static_thread_data_area",(44,48),_thread),
        ("semaphores","k_sem_area",(16,24),_sem),
    ):
        result[kind]=[]
        sec=im.static_sections.get(section)
        status={"section":section,"status":"unavailable","count":None}
        coverage["threads" if kind=="tasks" else kind]=status
        if sec is None or im.machine!="EM_ARM" or im.elf.elfclass!=32 or im.order!="little":
            continue
        start=sec["sh_addr"]
        raw=sec.data()
        names=_names(im,start,start+len(raw))
        alternatives=[]
        for size in sizes:
            if not raw or len(raw)%size:
                continue
            rows=[]
            for off in range(0,len(raw),size):
                row=decode(im,start+off,raw[off:off+size],size,names.get(start+off))
                if row is None:
                    break
                rows.append(row)
            else:
                alternatives.append((size,rows))
        if len(alternatives)==1:
            size,rows=alternatives[0]
            result[kind]=rows
            status.update(status="decoded",record_bytes=size,count=len(rows))
        else:
            status["status"]="unsupported_or_ambiguous_layout"
    return result, coverage
