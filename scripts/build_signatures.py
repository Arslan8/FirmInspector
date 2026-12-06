"""Build reusable Cortex-M kernel fingerprints from independent SDK objects."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

from firminspector.signatures import masked

# GNU ARM ELF relocations of a complete word or a pair of Thumb halfwords.
WORD_RELOCS = {2, 3, 10, 30, 42, 47, 48, 49, 50, 51}
API_PREFIX = ("xTask", "vTask", "xQueue", "vQueue", "uxQueue", "vList", "uxList",
              "vTimer", "xTimer", "pvPort", "vPort", "prvIdleTask", "prvInitialiseNewTask")


def patterns(path, prefixes=API_PREFIX):
    with path.open("rb") as f:
        elf = ELFFile(f)
        if elf["e_machine"] != "EM_ARM" or elf["e_type"] != "ET_REL":
            raise ValueError("expected relocatable Cortex-M kernel object")
        relocs = {s["sh_info"]: list(s.iter_relocations()) for s in elf.iter_sections()
                  if isinstance(s, RelocationSection)}
        for sym in elf.get_section_by_name(".symtab").iter_symbols():
            name, ix = sym.name, sym["st_shndx"]
            if not name.startswith(prefixes) or not isinstance(ix,int) or sym["st_info"]["type"] != "STT_FUNC":
                continue
            start = sym["st_value"] & ~1
            size = sym["st_size"]
            raw = elf.get_section(ix).data()[start:start+size]
            rel = [r for r in relocs.get(ix, ()) if start <= r["r_offset"] < start + size]
            if not raw or any(r["r_info_type"] not in WORD_RELOCS for r in rel):
                continue
            holes = sorted({r["r_offset"] - start for r in rel})
            if any(i+4>size for i in holes):
                continue
            fixed = [(lo, hi) for lo,hi in zip([0]+[i+4 for i in holes], holes+[size]) if hi>lo]
            if not fixed or sum(hi-lo for lo,hi in fixed)<24:
                continue
            lo, hi = max(fixed, key=lambda span: span[1]-span[0])
            if hi-lo<12:
                continue
            yield dict(name=name,size=size,offset=lo,anchor=raw[lo:min(lo+20,hi)].hex(),holes=holes,
                       sha256=hashlib.sha256(masked(raw,holes)).hexdigest())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("kernel", type=Path, help="FreeRTOS-Kernel git checkout")
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--config",type=Path,
                   help="independently supplied SDK build configuration header")
    a=p.parse_args()
    kernel=a.kernel.resolve(strict=True)
    config=a.config or Path(__file__).with_name("freertos-reference.h")
    cc="arm-none-eabi-gcc"
    commit=subprocess.check_output(["git","-C",kernel,"rev-parse","HEAD"],text=True).strip()
    rows={}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        shutil.copy(config,tmp/"FreeRTOSConfig.h")
        for opt in ("-O0","-Os","-O2"):
            for src in ("queue.c","tasks.c","timers.c","list.c"):
                obj=tmp/"kernel.o"
                subprocess.run([cc,"-mcpu=cortex-m3","-mthumb",opt,"-ffreestanding","-ffunction-sections",
                                "-fdata-sections","-I",tmp,"-I",kernel/"include","-I",kernel/"portable/GCC/ARM_CM3",
                                "-c",kernel/src,"-o",obj],check=True)
                for row in patterns(obj):
                    rows[row["name"],row["sha256"]] = row
    pack=dict(format="firminspector-thumb-rel-v1",source="FreeRTOS-Kernel@"+commit,
              **({"config_sha256": hashlib.sha256(config.read_bytes()).hexdigest()} if a.config else {}),
              compiler=subprocess.check_output([cc,"-dumpfullversion"],text=True).strip(),
              functions=[rows[key] for key in sorted(rows)])
    a.output.write_text(json.dumps(pack,separators=(",",":"))+"\n")

if __name__=="__main__":
    main()
