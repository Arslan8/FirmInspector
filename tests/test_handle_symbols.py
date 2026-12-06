"""Only machine-confirmed storage can supply an object handle's name."""
import shutil
import subprocess

import pytest

from firminspector.workload import analyze_workload


@pytest.fixture(scope="module")
def firmware(tmp_path_factory):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires the Arm GNU embedded compiler")
    tmp = tmp_path_factory.mktemp("handle-symbols")
    app, kernel, elf = tmp / "app.c", tmp / "api.c", tmp / "queues.elf"
    app.write_text("""
typedef void *Handle;
extern Handle xQueueGenericCreate(unsigned, unsigned, unsigned);
extern int xQueueReceive(Handle, void *, unsigned);
Handle channel, shared_queue, ambiguous;
extern Handle alias __attribute__((alias("ambiguous")));
void run(void) {
    Handle channel = xQueueGenericCreate(2, 4, 0);
    xQueueReceive(channel, 0, 0);
    shared_queue = xQueueGenericCreate(3, 4, 0);
    ambiguous = xQueueGenericCreate(4, 4, 0);
}
""")
    kernel.write_text("""
void *xQueueGenericCreate(unsigned n, unsigned width, unsigned kind) { return (void *)n; }
int xQueueReceive(void *q, void *buffer, unsigned ticks) { return !!q; }
""")
    subprocess.run([cc, "-O0", "-gdwarf-4", "-mthumb", "-mcpu=cortex-m3", "-nostdlib",
                    "-Wl,-Ttext=0x10000,-e,run", app, kernel, "-o", elf], check=True)
    return elf


@pytest.mark.parametrize("debug", [True, False])
def test_scoped_handle_names(firmware, debug):
    graph = analyze_workload(firmware, {}, "FreeRTOS", use_dwarf=debug)["object_graph"]
    by_length = {o["attributes"]["length"]: o for o in graph["objects"]}
    assert by_length[3]["handle_symbols"] == ["shared_queue"]
    assert "handle_symbols" not in by_length[4]
    if debug:
        local, = by_length[2]["handle_symbol_evidence"]
        assert (local["name"], local["scope"], local["function"]) == ("channel", "local", "run")
        assert local["decl_file"] == "app.c" and local["decl_line"] == 8
    else:
        assert "handle_symbols" not in by_length[2]
