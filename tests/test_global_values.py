"""Check the private RAM initializer proof against linked C and its address escapes."""
import shutil
import subprocess

import pytest
from elftools.elf.elffile import ELFFile

from firminspector.global_values import private_pointer_values
from firminspector.thumb_sites import Image
from firminspector.workload import analyze_workload


@pytest.mark.parametrize(("mutation", "extra", "recover"), [
    ("", "", True),
    ('label = "new";', "", False),
    ('if (gate) label = "new";', "", False),
    ("alias = &label;", "const char **volatile alias;", False),
    ("((volatile unsigned char *)&label)[2] = 0;", "", False),
    ("", 'const char **volatile escaped = &label;', False),
    ("unsigned i = gate; ((volatile unsigned char *)&label)[i & 3] = 0;", "", False),
    ("*(volatile unsigned char *)((unsigned)&neighbor - 3) = 0;", 'unsigned neighbor = 8;', False),
    ("", 'extern const char *alias __attribute__((alias("label")));', False),
])
def test_private_pointer_initializer(tmp_path, mutation, extra, recover):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires the Arm GNU embedded compiler")
    src = tmp_path / "unit.c"
    src.write_text('''
        static const char *label = "initial";
        volatile unsigned gate;
        ''' + extra + '''
        const char *task_name(void) {
            ''' + mutation + '''
            return label;
        }

        void xTaskCreate(void (*entry)(void), const char *name, unsigned stack,
                         void *ctx, unsigned priority, void *out) {}
        void start(void) {
            xTaskCreate(start, label, 128, (void *)0, 2, (void *)0);
        }
    ''')
    ld = tmp_path / "target.ld"
    ld.write_text('''
        SECTIONS {
            . = 0x10000;
            .text : { *(.text*) }
            .rodata : { *(.rodata*) }
            . = 0x20000000;
            .data.label : { *(.data.label) }
            .data : { *(.data*) }
            .bss : { *(.bss*) }
        }
    ''')
    out = tmp_path / "app.elf"
    subprocess.run([cc, "-mcpu=cortex-m3", "-mthumb", "-g3", "-O0", "-fdata-sections",
                    "-ffunction-sections", "-nostdlib", "-Wl,-e,task_name", "-T", ld, src, "-o", out],
                   check=True)
    with out.open("rb") as stream:
        image, elf = Image(stream, {}), ELFFile(stream)
        slot = elf.get_section_by_name(".data.label")["sh_addr"]
        result = private_pointer_values(elf, image, {slot})
        assert (slot in result) is recover
        if recover:
            value, evidence = result[slot]
            assert image.string(value) == "initial"
            assert evidence["reads"]
    if recover:
        task, = analyze_workload(out, {}, "FreeRTOS")["tasks"]
        assert task["name"] == "initial" and task["name_evidence"] == evidence
        disabled, = analyze_workload(out, {}, "FreeRTOS", use_dwarf=False)["tasks"]
        assert disabled["name"] is None
        assert "name_evidence" not in disabled
