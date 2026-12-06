"""Generate Cortex-M constructor fingerprints from counterfactual FreeRTOS SDK builds.

Only the upstream kernel and a synthetic SDK configuration enter this build.
Changing the synthetic task-name length changes the TCB size and field offsets.
Functions must keep the same instruction widths, registers, opcode sequence,
local branches and direct-callee relationships to share a fingerprint.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from capstone import arm as A
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

from firminspector.layout_signatures import stable_bytes

NAMES = {
    "xTaskCreate", "xTaskCreateStatic",
    "xQueueGenericCreate", "xQueueGenericCreateStatic",
    "xQueueCreateCountingSemaphore", "xQueueCreateCountingSemaphoreStatic",
    "xQueueCreateMutex", "xQueueCreateMutexStatic",
}
FORMAT = "firminspector-thumb-layout-v1"
# These sizes sample bit carries in offsetof/sizeof on 32-bit Cortex-M.
NAME_LENGTHS = (4, 9, 18, 35, 68)
CONFIGURATIONS = (("both", 1, False), ("dynamic", 0, False), ("both-assert", 1, True))


def shape(raw, holes):
    """Group only immediate moves and fixed-displacement memory operands by shape."""
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    key = []
    end = 0
    for ins in decoder.disasm(raw, 0):
        end = ins.address + ins.size
        operand_mask = 0
        half = int.from_bytes(ins.bytes[:2], "little")
        if ins.address in holes:
            if ins.id != A.ARM_INS_BL or ins.size != 4:
                return None
            token = "bl"
        else:
            if (ins.id == A.ARM_INS_MOV and len(ins.operands) == 2 and
                    ins.operands[1].type == A.ARM_OP_IMM):
                if ins.size == 2 and half & 0xf800 == 0x2000:
                    operand_mask = 0xff
                elif ins.size == 4 and half & 0xfbff == 0xf04f:
                    # Thumb-2 modified immediate (i:imm3:imm8).
                    operand_mask = 0x70ff0400
            elif (ins.id in {A.ARM_INS_LDR, A.ARM_INS_STR, A.ARM_INS_STRB, A.ARM_INS_LDRB,
                             A.ARM_INS_STRH, A.ARM_INS_LDRH} and len(ins.operands) == 2 and
                    ins.operands[1].type == A.ARM_OP_MEM and not ins.operands[1].mem.index and
                    ins.operands[1].mem.base not in {A.ARM_REG_SP, A.ARM_REG_PC} and not ins.writeback):
                if ins.size == 2 and half & 0xe000 in (0x6000, 0x8000):
                    operand_mask = 0x07c0
                elif ins.size == 4 and half & 0xff80 == 0xf880:
                    operand_mask = 0x0fff0000
            token = int.from_bytes(ins.bytes, "little") & ~operand_mask
        key.append((ins.size, token, operand_mask))
    return tuple(key) if end == len(raw) else None


def definitions(path):
    with path.open("rb") as f:
        elf = ELFFile(f)
        rel = {s["sh_info"]: s for s in elf.iter_sections() if isinstance(s, RelocationSection)}
        for sym in elf.get_section_by_name(".symtab").iter_symbols():
            if sym.name not in NAMES or sym["st_info"]["type"] != "STT_FUNC":
                continue
            idx = sym["st_shndx"]
            if idx not in rel:
                continue
            start = sym["st_value"] & ~1
            size = sym["st_size"]
            raw = elf.get_section(idx).data()[start:start + size]
            refs = sorted((r["r_offset"] - start, r["r_info_type"], r["r_info_sym"])
                          for r in rel[idx].iter_relocations() if start <= r["r_offset"] < start + size)
            # Direct Thumb BL relocations only. Literal pointers and tail jumps
            # require different linked-image validation.
            if not refs or any(kind != 10 or offset + 4 > size for offset, kind, _ in refs):
                continue
            holes = tuple(off for off, _, _ in refs)
            aliases = {}
            groups = tuple(aliases.setdefault(dest, len(aliases)) for _, _, dest in refs)
            key = shape(raw, holes)
            if key:
                yield (sym.name, holes, groups, key), bytes(stable_bytes(raw, holes, ()))


def compile_variant(args):
    root, kernel, header, cc, opt, config, length, queue_features = args
    tag, support_static, defined_assert = config
    build = root / f"{tag}-{opt}-{length}-{queue_features}"
    build.mkdir()
    settings = [header, "#undef configMAX_TASK_NAME_LEN", f"#define configMAX_TASK_NAME_LEN {length}",
                "#undef configSUPPORT_STATIC_ALLOCATION", f"#define configSUPPORT_STATIC_ALLOCATION {support_static}"]
    if queue_features is not None:
        queue_sets, trace = queue_features
        settings.extend((f"#define configUSE_QUEUE_SETS {queue_sets}", f"#define configUSE_TRACE_FACILITY {trace}"))
    if defined_assert:
        settings.append("#define configASSERT(x) ((void)0)")
    (build / "FreeRTOSConfig.h").write_text("\n".join(settings) + "\n")
    rows = []
    for unit in (("queue",) if queue_features is not None else ("tasks", "queue")):
        obj = build / f"{unit}.o"
        subprocess.run([cc, "-mthumb", "-mcpu=cortex-m3", opt, "-ffunction-sections",
                        "-fdata-sections", "-ffreestanding", "-I", build, "-I", kernel / "include",
                        "-I", kernel / "portable/GCC/ARM_CM3", "-c", kernel / f"{unit}.c", "-o", obj],
                       check=True)
        for key, raw in definitions(obj):
            rows.append(((tag, opt, queue_features, *key), raw))
    return rows


def fingerprint(name, holes, groups, shape_key, variants):
    first = min(variants)
    # Generalize a field only when two independently generated target layouts
    # produced different immediate operands. Registers, control flow and
    # every instruction outside the identified operand remain byte exact.
    changed = {}
    at = 0
    for size, _, field_mask in shape_key:
        if field_mask and any(raw[at:at+size] != first[at:at+size] for raw in variants):
            for offset, bits in enumerate(field_mask.to_bytes(size, "little"), at):
                if bits:
                    changed[offset] = bits
        at += size
    hidden = set(changed)
    for off in holes:
        hidden.update(range(off, off + 4))
    ranges = zip([-1, *sorted(hidden)], [*sorted(hidden), len(first)])
    start, stop = max(((lo + 1, hi) for lo, hi in ranges), key=lambda span: span[1] - span[0])
    fixed = 8 * (len(first) - 4 * len(holes)) - sum(n.bit_count() for n in changed.values())
    if stop - start < 12 or fixed < 256:
        return None
    bits = sorted(changed.items())
    body = stable_bytes(first, holes, bits)
    return dict(name=name, size=len(first), offset=start, anchor=first[start:min(start + 20, stop)].hex(),
                holes=holes, variable_bits=bits, call_groups=groups, sha256=sha256(body).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path, help="upstream FreeRTOS-Kernel git checkout")
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--cc", default="arm-none-eabi-gcc")
    parser.add_argument("--queue-options", action="store_true",
                        help="build supplementary queue constructors with queue sets and trace configurations")
    args = parser.parse_args()
    kernel = args.kernel.resolve(strict=True)
    header = Path(__file__).with_name("freertos-reference.h").read_text()
    tag = subprocess.check_output(["git", "-C", kernel, "rev-parse", "HEAD"], text=True).strip()
    compiler = subprocess.check_output([args.cc, "-dumpfullversion"], text=True).strip()
    patterns = defaultdict(set)
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(args.jobs) as pool:
        # Queue structure sizes do not depend on task-name length. For this
        # supplementary library vary the upstream options that change queue
        # data structures and constructors.
        variants = ((12, features) for features in ((0, 1), (1, 0), (1, 1))) if args.queue_options else (
            (length, None) for length in NAME_LENGTHS)
        jobs = [(Path(tmp), kernel, header, args.cc, opt, config, length, features)
                for opt, config, (length, features) in product(("-O0", "-Os", "-O2"), CONFIGURATIONS, variants)]
        for rows in pool.map(compile_variant, jobs):
            for key, raw in rows:
                patterns[key].add(raw)
    unique = {}
    for (_, _, _, name, holes, groups, shape_key), variants in patterns.items():
        p = fingerprint(name, holes, groups, shape_key, variants)
        if p is not None:
            unique[json.dumps(p, sort_keys=True)] = p
    pack = dict(format=FORMAT, source="FreeRTOS-Kernel@" + tag, compiler=compiler,
                functions=[unique[k] for k in sorted(unique)])
    args.output.write_text(json.dumps(pack, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
