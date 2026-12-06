"""Fetch official linked product releases; write an immutable file/hash receipt."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

NORDIC = "https://api.github.com/repos/nrfconnect/Asset-Tracker-Template/releases/tags/v1.6.1"
FLIPPER = "https://update.flipperzero.one/builds/firmware/1.5.1/"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    args.destination.mkdir(parents=True, exist_ok=True)
    with urlopen(NORDIC, timeout=45) as s:
        nordic = json.load(s)
    urls = [(a["browser_download_url"], "Zephyr", "nrf-asset-tracker") for a in nordic["assets"]
            if a["name"].endswith((".config", ".elf"))]
    for board in ("f7", "f18"):
        for app in ("firmware", "updater"):
            urls.append((f"{FLIPPER}flipper-z-{board}-{app}-1.5.1.elf", "FreeRTOS", "flipper-" + app))

    def fetch(row):
        url, family, project = row
        name = url.rsplit("/", 1)[1]
        dst = args.destination / name
        if not dst.is_file():
            with urlopen(url, timeout=90) as res:
                data = res.read()
            if name.endswith(".elf") and not data.startswith(b"\x7fELF"):
                raise ValueError(f"invalid ELF from {url}")
            dst.write_bytes(data)
        return dict(name=name, url=url, family=family, project=project,
                    sha256=hashlib.sha256(dst.read_bytes()).hexdigest())
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(fetch, urls))
    (args.destination / "manifest.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
