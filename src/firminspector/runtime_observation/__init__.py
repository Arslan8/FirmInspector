"""Opt-in execution evidence collected from stock QEMU and GDB."""

import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from .. import __version__
from .port import find_restore_pair


def _config(path):
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if (
            elf["e_machine"] != "EM_ARM"
            or not elf.little_endian
            or elf.elfclass != 32
            or elf["e_type"] != "ET_EXEC"
        ):
            raise ValueError("requires a linked 32-bit little-endian Arm executable")
        segments = [seg for seg in elf.iter_segments() if seg["p_type"] == "PT_LOAD"]
        length = os.fstat(stream.fileno()).st_size
        for seg in segments:
            if (seg["p_filesz"] > seg["p_memsz"]
                    or seg["p_offset"] + seg["p_filesz"] > length
                    or seg["p_paddr"] + seg["p_memsz"] > 1 << 32
                    or seg["p_vaddr"] + seg["p_memsz"] > 1 << 32):
                raise ValueError("invalid ELF load span")
        # QEMU loads ELF bytes at their physical segment addresses. Inspection
        # of vectors, literals and executable bytes must use that same mapping.
        file_segments = [seg for seg in segments if seg["p_filesz"]]
        loaded = sorted(
            ((seg["p_paddr"], seg.data()) for seg in file_segments), key=lambda r: r[0]
        )
        previous_base, previous_data = 0, b""
        for base, data in loaded:
            end = base + len(data)
            previous_end = previous_base + len(previous_data)
            shared = min(end, previous_end) - base
            if shared > 0:
                previous_offset = base - previous_base
                if data[:shared] != previous_data[previous_offset:previous_offset + shared]:
                    raise ValueError("overlapping ELF load spans disagree on physical bytes")
            if end > previous_end:
                previous_base, previous_data = base, data
        executable = []
        for sec in elf.iter_sections():
            if sec["sh_flags"] & 6 != 6 or sec["sh_type"] == "SHT_NOBITS" or not sec["sh_size"]:
                continue
            offset, addr, size = sec["sh_offset"], sec["sh_addr"], sec["sh_size"]
            if not any(
                0 <= offset - seg["p_offset"] <= seg["p_filesz"] - size
                and seg["p_paddr"] + offset - seg["p_offset"] == addr
                for seg in file_segments
            ):
                raise ValueError("executable section is not loaded at its declared guest address")
            executable.append((addr, sec.data()))
        ram = [
            (s["p_vaddr"], s["p_vaddr"] + s["p_memsz"])
            for s in segments
            if s["p_flags"] & 2
            and s["p_memsz"]
            and 0x20000000 <= s["p_vaddr"] < 0x20400000
        ]
        if any(e > 0x20400000 or a % 4 for a, e in ram) or not ram:
            raise ValueError("requires writable ELF load spans in MPS2 AN385 SRAM")
        # Capture each guest address once, including adjacent SRAM ranges whose
        # shared boundary can split a task record or a frame.
        spans = []
        for addr, end in sorted(ram):
            if spans and addr <= spans[-1][1]:
                spans[-1] = (spans[-1][0], max(spans[-1][1], end))
            else:
                spans.append((addr, end))
        ram = spans
        pair = find_restore_pair(loaded, executable)
        if (
            not pair
            or pair["profile"] != "cortex-m3-integer"
            or pair["vector_base"] != 0
        ):
            raise ValueError(
                "requires the MPS2 AN385 integer SVC/PendSV port and reset vectors at zero"
            )
        if not any(
            a <= pair["current_tcb_slot"] and pair["current_tcb_slot"] + 4 <= e
            for a, e in ram
        ):
            raise ValueError(
                "current task pointer lies outside captured writable ELF spans"
            )
        return dict(pair=pair, ram=ram, code=[(a, a + len(b)) for a, b in executable])


def observe_tasks(
    elf_path,
    *,
    qemu="qemu-system-arm",
    gdb="gdb-multiarch",
    max_dispatches=64,
    timeout=20.0,
):
    """Observe a bounded execution. Candidate entries and confirmed dispatches are separate."""
    if not isinstance(max_dispatches, int) or not 1 <= max_dispatches <= 100000:
        raise ValueError("max_dispatches must be between 1 and 100000")
    if not math.isfinite(timeout) or not 0 < timeout <= 3600:
        raise ValueError("timeout must be greater than 0 and at most 3600 seconds")
    with tempfile.TemporaryDirectory(prefix="fi-tasks-") as temp:
        work = Path(temp)
        snapshot = work / "firmware.elf"
        # The caller can replace or rebuild its file while QEMU is starting.
        # Hash, inspect and execute exactly one private copy for attribution.
        shutil.copyfile(elf_path, snapshot)
        return _observe_snapshot(snapshot, work, qemu, gdb, max_dispatches, timeout)


def _observe_snapshot(path, work, qemu, gdb, max_dispatches, timeout):
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    report = dict(
        schema_version=1,
        tool="FirmInspector",
        tool_version=__version__,
        mode="dynamic_task_observation",
        input_sha256=sha,
        machine="mps2-an385",
        cpu="cortex-m3",
        max_dispatches=max_dispatches,
        timeout_seconds=timeout,
        scope="initial software-built frames in linked startup TCBs and a bounded sequence of thread-context restores",
        lifetime_task_count=None,
        startup_candidates=[],
        observed_tasks=[],
        validated_restores=0,
        unmatched_contexts=[],
        startup_candidate_count=0,
        confirmed_entry_count=0,
        observed_context_count=0,
    )
    try:
        config = _config(path)
    except (ValueError, ELFError) as error:
        return dict(report, status="unsupported", detail=str(error))
    report["port"] = config["pair"]
    if not shutil.which(qemu) or not shutil.which(gdb):
        return dict(
            report,
            status="observation_error",
            detail="QEMU or Python-enabled gdb-multiarch unavailable",
        )
    deadline = time.monotonic() + timeout
    sock, cfg, out = (
        work / "gdb.sock",
        work / "config.json",
        work / "observation.json",
    )
    config.update(
        max_dispatches=max_dispatches,
        frame_decoder=str(Path(__file__).with_name("frames.py")),
    )
    cfg.write_text(json.dumps(config))
    qargv = [
        qemu,
        "-M",
        "mps2-an385",
        "-cpu",
        "cortex-m3",
        "-kernel",
        str(path),
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "none",
        "-S",
        "-gdb",
        f"unix:{sock},server=on,wait=off",
    ]
    # GDB receives no firmware path, debug info, or symbol file.
    gargv = [
        gdb,
        "-nx",
        "-nh",
        "-batch",
        "-iex",
        "set auto-load off",
        "-ex",
        "set pagination off",
        "-ex",
        f"target remote {sock}",
        "-x",
        str(Path(__file__).with_name("gdb_probe.py")),
        "-ex",
        "disconnect",
    ]
    env = dict(
        os.environ,
        FIRMINSPECTOR_PROBE_CONFIG=str(cfg),
        FIRMINSPECTOR_PROBE_OUTPUT=str(out),
    )
    try:
        with (work / "qemu.log").open("w+") as log:
            proc = subprocess.Popen(qargv, stdout=subprocess.DEVNULL, stderr=log)
            try:
                while (
                    not sock.exists()
                    and proc.poll() is None
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.01)
                if proc.poll() is not None:
                    log.seek(0)
                    return dict(
                        report,
                        status="observation_error",
                        detail=log.read()[-1000:],
                    )
                run = subprocess.run(
                    gargv,
                    env=env,
                    text=True,
                    capture_output=True,
                    timeout=max(0.001, deadline - time.monotonic()),
                )
                if run.returncode or not out.exists():
                    return dict(
                        report,
                        status="observation_error",
                        detail=(run.stderr + run.stdout)[-1000:],
                    )
                report.update(json.loads(out.read_text()))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
    except subprocess.TimeoutExpired:
        if out.exists():
            report.update(json.loads(out.read_text()))
        report.update(status="partial_timeout", detail="wall-clock budget expired")
    except OSError as error:
        report.update(status="observation_error", detail=str(error))
    report["startup_candidate_count"] = len(report["startup_candidates"])
    report["confirmed_entry_count"] = len(report["observed_tasks"])
    report["observed_context_count"] = len(report["observed_tasks"]) + len(
        report["unmatched_contexts"]
    )
    return report
