from types import SimpleNamespace

from firminspector.configuration import infer
from firminspector.families import identify
from firminspector.image import Object
from firminspector.zephyr_objects import inspect_tables
import struct


def image(names=(), loaded=()):
    return SimpleNamespace(names={k:{"symbol"} for k in names},loaded=loaded,objects={},exec_sections=[],
                           static_sections={},sections=[],constants={},machine="EM_ARM",order="little",
                           elf=SimpleNamespace(elfclass=32),fn={})


def test_identity_requires_independent_evidence_and_reports_conflict():
    assert identify(image(["xTaskCreate"]))["family"] is None
    im=image(["xTaskCreate","xTaskIncrementTick","z_cstart","z_ready_thread"])
    r=identify(im)
    assert r["status"]=="ambiguous" and r["family"] is None
    assert identify(image(loaded=[(0,b"see manual for FreeRTOS or Zephyr")]))["family"] is None


def test_extents_agree_and_do_not_imply_absent_features():
    im=image(["xTaskCreate"]); im.objects={
        "pxReadyTasksLists":[Object("pxReadyTasksLists",0,180,"section")],
        "xDelayedTaskList1":[Object("xDelayedTaskList1",200,20,"symbol")]}
    config=infer(im,"FreeRTOS",{})
    assert config["configMAX_PRIORITIES"]["value"]==9
    assert config["configSUPPORT_DYNAMIC_ALLOCATION"]["value"]==1
    assert "configUSE_TIMERS" not in config
    im.objects["xDelayedTaskList1"].append(Object("xDelayedTaskList1",224,24,"symbol"))
    assert "configMAX_PRIORITIES" not in infer(im,"FreeRTOS",{})


class Section(dict):
    def __init__(self,data):
        super().__init__(sh_addr=0x20000000)
        self.raw=data
    def data(self):
        return self.raw


def test_anonymous_sem_table_requires_one_structurally_valid_section():
    im = image()
    def table(base):
        s = Section(struct.pack("<4I", base, base, 1, 3))
        s.update(sh_type="SHT_PROGBITS", sh_flags=3, sh_addr=base, sh_size=16)
        return s

    im.sections = [table(0x20000000)]
    rows, meta = inspect_tables(im)
    assert meta["semaphores"]["evidence"] == "unique_section_layout"
    assert rows["semaphores"][0]["initial_count"] == 1
    im.sections.append(table(0x20010000))
    rows, meta = inspect_tables(im)
    assert rows["semaphores"] == []
    assert meta["semaphores"]["status"] == "unsupported_or_ambiguous_layout"


def test_static_sem_table_validates_every_record_including_tail():
    im=image()
    a=0x20000000
    im.static_sections["k_sem_area"]=Section(struct.pack("<8I",a,a,1,1,a+16,a+16,0,4))
    rows,meta=inspect_tables(im)
    assert [r["kind"] for r in rows["semaphores"]]==["binary","counting"]
    assert meta["semaphores"]["count"]==2
    im.static_sections["k_sem_area"].raw+=b"\xff"
    rows,meta=inspect_tables(im)
    assert meta["semaphores"]["count"] is None and rows["semaphores"]==[]


def test_independent_library_matches_and_ambiguity():
    im=image()
    matches=[dict(address=n,bundled_reference_families=["FreeRTOS-Kernel"]) for n in (20,64,114)]
    assert identify(im,matches)["family"]=="FreeRTOS"
    assert identify(im,matches[:2]+matches[:1])["family"] is None
    matching_other=[dict(address=n,bundled_reference_families=["Zephyr"]) for n in (224,368,540)]
    assert identify(im,matches+matching_other)["status"]=="ambiguous"
