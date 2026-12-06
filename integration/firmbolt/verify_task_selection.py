"""Recheck inspector root restrictions through FirmBOLT on a symbolized FreeRTOS image."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import argparse


def check(image, src, inspector):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(src), str(inspector)]))
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        base = [sys.executable, "-m", "firmbolt.rtos_specialization", str(image),
                str(work / "output.elf"), str(work / "plan.json"), "--report", str(work / "receipt.json")]
        profile = work / "profile.json"
        subprocess.run([sys.executable, "-m", "firminspector", "inspect", str(image), "--no-dwarf",
                        "-o", str(profile)], env=env, check=True)
        facts = json.loads(profile.read_bytes())
        plan = {"passes": {"freertos-task-discovery": {}, "freertos-service-constants": {}},
                "service_policy": {"name": "firmlooper", "task_scope": "inspected_application"},
                "inspection": profile.name}
        (work / "plan.json").write_text(json.dumps(plan))
        def run(record):
            profile.write_text(json.dumps(record))
            return subprocess.run(base, env=env, text=True, capture_output=True)
        run(facts).check_returncode()
        orig = json.loads((work / "receipt.json").read_bytes())["service_policy"]
        verified = orig["verified_application_entries"]
        if not verified or not orig["eligible_call_sites"]:
            raise ValueError("the requested guest has no eligible verified task call sites")
        rows = [{"case": "original", "verified_entries": verified, "eligible_sites": len(orig["eligible_call_sites"])}]
        no_match = deepcopy(facts)
        no_match["workload"]["tasks"] = [{"scope": "application", "entry": int(verified[0], 16), "site": 0}]
        run(no_match).check_returncode()
        reduced = json.loads((work / "receipt.json").read_bytes())["service_policy"]
        assert not reduced["eligible_call_sites"] and not reduced["verified_application_entries"]
        rows.append({"case": "invented_registration", "verified_entries": [], "eligible_sites": 0})
        for name, section, key, value, diagnostic in (
            ("stale", "input", "sha256", "1" * 64, "different input"),
            ("mismatched_rtos", "rtos", "family", "Zephyr", "conflicts"),
        ):
            changed = deepcopy(facts)
            changed[section][key] = value
            result = run(changed)
            if result.returncode == 0 or diagnostic not in result.stderr:
                raise ValueError(f"missing refusal for {name}")
            rows.append({"case": name, "returncode": result.returncode, "reason": result.stderr.strip()})
        return {"input_sha256": facts["input"]["sha256"], "cases": rows}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("elf", "patched", "inspector", "output"):
        p.add_argument("--" + key, required=True, type=Path)
    a = p.parse_args()
    a.output.write_text(json.dumps(check(a.elf, a.patched, a.inspector), indent=2) + "\n")
