"""Run one debugger probe on a private MPS2-AN385 guest from reset."""
import json
import os
import subprocess
import time


def run_probe(path, work, qemu, gdb, timeout, config, script, *, symbols=False):
    deadline = time.monotonic() + timeout
    sock, cfg, out = (
        work / "gdb.sock",
        work / "config.json",
        work / "observation.json",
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
    # The task observer uses an anonymous session. Typed observers may use the private ELF.
    gargv = [
        gdb,
        "-nx",
        "-nh",
        "-batch",
        "-iex",
        "set auto-load off",
        "-iex",
        "set debuginfod enabled off",
        *([str(path)] if symbols else []),
        "-ex",
        "set pagination off",
        "-ex",
        f"target remote {sock}",
        "-x",
        str(script),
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
                        status="observation_error",
                        detail=(run.stderr + run.stdout)[-1000:],
                    )
                return json.loads(out.read_text())
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
    except subprocess.TimeoutExpired:
        evidence = json.loads(out.read_text()) if out.exists() else {}
        return dict(evidence, status="partial_timeout", detail="wall-clock budget expired")
    except OSError as error:
        return dict(status="observation_error", detail=str(error))
