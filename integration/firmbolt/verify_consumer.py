"""Compare released and extracted FirmBOLT inference on the same real linked images."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def read_json(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_trial(command, source, image, output, *, inspector=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join(str(p) for p in (source, inspector) if p))
    if command == "workload":
        argv = ["-m", "firmbolt.rtos_specialization.workload", str(image),
                "--immutable-literals", "--aapcs-calls", "--aapcs-stack-arguments"]
        with (output / "workload.json").open("w") as stream:
            subprocess.run([sys.executable, *argv], env=env, stdout=stream, check=True)
    elif command == "specialize":
        argv = ["-m", "firmbolt.rtos_specialization", image, output / "firmware.elf",
                output / "plan.json", "--report", output / "receipt.json"]
        subprocess.run([sys.executable, *argv], env=env, check=True)


def compare_one(original, patched, inspector, image):
    with TemporaryDirectory() as tmp:
        out = Path(tmp)
        fp = digest(image)
        for label, src in (("baseline", original), ("external", patched)):
            target = out / label
            target.mkdir()
            plan = {"passes": {"freertos-task-discovery": {},
                               "freertos-list-init-item": {"aapcs_calls": True},
                               "freertos-service-constants": {"aapcs_calls": True, "immutable_literals": True}},
                    "flash": ["0x10000", "0x3fff0"]}
            if label == "external":
                subprocess.run([sys.executable, "-m", "firminspector", "inspect", str(image),
                                "--no-dwarf", "-o", str(target / "profile.json")], check=True,
                               env=dict(os.environ, PYTHONPATH=str(inspector)))
                plan["inspection"] = "profile.json"
            (target / "plan.json").write_text(json.dumps(plan))
            run_trial("workload", src, image, target, inspector=inspector if label == "external" else None)
            run_trial("specialize", src, image, target, inspector=inspector if label == "external" else None)
        before, after = (out / "baseline", out / "external")
        base = read_json(before / "receipt.json")
        receipt = read_json(after / "receipt.json")
        workload = read_json(after / "workload.json")
        if read_json(before / "workload.json") != workload:
            raise ValueError("workload or service-reduction plan differs")
        for name in ("rtos", "passes", "workload", "reduction_plan", "stage"):
            if base.get(name) != receipt.get(name):
                raise ValueError(f"specialization differs: {name}")
        if digest(before / "firmware.elf") != digest(after / "firmware.elf"):
            raise ValueError("output bytes differ")
        evidence = receipt["inspection"]
        if evidence["report_sha256"] != digest(after / "profile.json") or evidence["input_sha256"] != fp:
            raise ValueError("input/profile binding differs")
        label = str(Path(*image.parts[-4:])) if image.parent.parent.name == "fw" else image.name
        return {"image": label, "input_sha256": fp, "rtos": receipt["rtos"],
                "output_sha256": digest(after / "firmware.elf"), "bytes_changed": receipt["stage"]["patched_spans"],
                "workload_sha256": digest(after / "workload.json"),
                "reported_tasks": len(workload["workload"]["tasks"]),
                "service_calls": len(workload["workload"]["services"])}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("original", "patched", "inspector", "output"):
        cli.add_argument("--" + arg, type=Path, required=True)
    cli.add_argument("--jobs", type=int, default=2)
    cli.add_argument("images", type=Path, nargs="+")
    args = cli.parse_args()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(lambda image: compare_one(args.original, args.patched, args.inspector, image),
                             args.images))
    args.output.write_text(json.dumps(rows, indent=2) + "\n")
