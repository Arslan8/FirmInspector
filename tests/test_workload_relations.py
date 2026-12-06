"""Use linked calls and distinct handles to check task/object identity resolution."""
import shutil
import subprocess

import pytest

from elftools.elf.elffile import ELFFile

from firminspector.thumb_sites import Image, find_calls
from firminspector.workload import analyze_workload
from firminspector.workload_relations import object_relationships


@pytest.fixture(scope="module")
def firmware(tmp_path_factory):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires the Arm GNU embedded compiler")
    tmp = tmp_path_factory.mktemp("relations")
    src = tmp / "w.s"
    src.write_text(r"""
.syntax unified
.cpu cortex-m3
.thumb
.macro function name
.global \name
.type \name,%function
.thumb_func
\name:
.endm
.macro endfunc name
.size \name, .-\name
.endm
.macro create
 movs r0,#8
 movs r1,#1
 movs r2,#0
 bl xQueueGenericCreate
.endm
.macro task entry,name
 ldr r0,=\entry
 ldr r1,=\name
 movs r2,#128
 movs r4,#1
 str r4,[sp]
 movs r4,#0
 str r4,[sp,#4]
 bl xTaskCreate
.endm
.text
function main
 push {r4,lr}
 sub sp,#8
 create
 mov r3,r0
 task shared,Aname
 create
 mov r3,r0
 task shared,Bname
 create
 ldr r1,=slot
 str r0,[r1]
 create
 ldr r1,=slot
 str r0,[r1]
 mov r3,r1
 task ambiguous,Cname
 movs r3,#0
 task reach_task,Rname
 add sp,#8
 pop {r4,pc}
 .ltorg
endfunc main
function shared
 b helper
endfunc shared
function helper
 push {lr}
 bl xQueueReceive
 pop {pc}
endfunc helper
function ambiguous
 push {lr}
 ldr r0,[r0]
 bl xQueueGenericSend
 pop {pc}
endfunc ambiguous
function frame_parent
 push {r4,lr}
 sub sp,#24
 create
 str r0,[sp,#12]
 create
 str r0,[sp,#16]
 add r3,sp,#12
 task frame_child,Fname
 add sp,#24
 pop {r4,pc}
 .ltorg
endfunc frame_parent
function frame_child
 push {r4,lr}
 mov r4,r0
 ldr r0,[r4,#0]
 bl xQueueReceive
 ldr r0,[r4,#4]
 bl xQueueGenericSend
 pop {r4,pc}
endfunc frame_child
function spill_parent
 push {r4,lr}
 sub sp,#8
 create
 mov r3,r0
 task spill_child,Sname
 add sp,#8
 pop {r4,pc}
 .ltorg
endfunc spill_parent
function spill_child
 push {r4,lr}
 sub sp,#8
 str r0,[sp]
 str r0,[sp,#4]
 add r0,sp,#4
 bl opaque
 ldr r0,[sp]
 bl xQueueReceive
 movs r0,#0
 strb r0,[sp,#5]
 bl opaque
 ldr r0,[sp,#4]
 bl xQueueGenericSend
 add sp,#8
 pop {r4,pc}
endfunc spill_child
function heap_parent
 push {r4,r5,r6,lr}
 sub sp,#8
 movs r0,#8
 bl pvPortMalloc
 mov r6,r0
 create
 mov r5,r0
 create
 strd r5,r0,[r6]
 create
 str r0,[r6,#4]
 mov r3,r6
 task heap_child,Hname
 add sp,#8
 pop {r4,r5,r6,pc}
 .ltorg
endfunc heap_parent
function heap_child
 push {r4,lr}
 mov r4,r0
 ldrd r0,r2,[r4]
 bl xQueueReceive
 ldr r0,[r4,#4]
 bl xQueueGenericSend
 ldr r0,[r4,#8]
 bl xQueueReceive
 pop {r4,pc}
endfunc heap_child
function reach_task
 push {r4,lr}
 sub sp,#16
 create
 str r0,[sp,#12]
 add r0,sp,#4
 bl opaque
 ldr r0,[sp,#12]
 bl helper
 create
 str r0,[sp,#12]
 add r0,sp,#4
 bl opaque
 ldr r0,[sp,#12]
 bl helper
 add sp,#16
 pop {r4,pc}
endfunc reach_task
function configure_queue
 push {r4,lr}
 sub sp,#8
 create
 str r0,[sp,#4]
 ldr r0,[sp,#4]
 cbz r0,init_done
 ldr r1,=configured_slot
 str r0,[r1]
 ldr r0,[r1]
 cbz r0,init_done
 bl xQueueGenericSend
 ldr r3,=opaque
 task callback_task,CBname
init_done:
 add sp,#8
 pop {r4,pc}
 .ltorg
endfunc configure_queue
function callback_task
 push {r4,lr}
 mov r4,r0
 ldr r0,=configured_slot
 ldr r0,[r0]
 bl xQueueReceive
 blx r4
 bl xQueueGenericSend
 pop {r4,pc}
 .ltorg
endfunc callback_task
function event_task
 push {lr}
 ldr r0,=control
 bl k_sem_take
 bl _txe_block_release
 pop {pc}
 .ltorg
endfunc event_task
.macro stub name
function \name
 bx lr
endfunc \name
.endm
stub xQueueGenericCreate
stub xTaskCreate
stub xQueueGenericSend
stub xQueueReceive
stub k_sem_take
stub _txe_block_release
stub opaque
stub pvPortMalloc
.section .rodata
Aname: .asciz "producerA"
Bname: .asciz "producerB"
Cname: .asciz "ambiguous"
Fname: .asciz "frame_child"
Sname: .asciz "spill_child"
Hname: .asciz "heap_child"
Rname: .asciz "reach_task"
CBname: .asciz "callback_task"
.section .bss,"aw",%nobits
.align 2
.type slot,%object
slot: .space 4
.size slot,.-slot
.type configured_slot,%object
configured_slot: .space 4
.size configured_slot,.-configured_slot
.global control
.type control,%object
control: .space 4
.size control,.-control
""")
    exe = tmp / "w.elf"
    subprocess.run([cc, "-mcpu=cortex-m3", "-mthumb", "-nostdlib", "-Wl,-e,main", src, "-o", exe], check=True)
    return exe


def test_shared_function_receives_the_handle_of_its_registration(firmware):
    graph = analyze_workload(firmware, {}, "FreeRTOS")["object_graph"]
    sites = sorted(obj["site"] for obj in graph["objects"] if obj["caller"] == "main")
    edges = [r for r in graph["relationships"] if r["task_name"] in ("producerA", "producerB")]
    bound = [(r["task_name"], r["object_site"]) for r in edges]
    assert bound == [("producerA", sites[0]), ("producerB", sites[1])]
    # Both tasks enter the same function and reach the same helper's receive.
    assert len({r["operation_site"] for r in edges}) == 1
    for row in edges:
        assert row["object_resolution"] == "returned_handle"
        assert len(row["evidence"]["call_path"]) == 1
    missing, = [r for r in graph["unresolved"] if r["task_name"] == "ambiguous"]
    assert missing["object_site"] is None
    assert missing["evidence"]["candidate_object_sites"] == sites[2:]


def test_actor_and_handle_are_resolved_independently_across_an_indirect_call(firmware):
    graph = analyze_workload(firmware, {}, "FreeRTOS")["object_graph"]
    queue, = [obj for obj in graph["objects"] if obj["caller"] == "configure_queue"]
    # The second null test reads a mutable global slot.
    assert queue["handle_checks"] == [
        dict(kind="null_check", site=queue["site"] + 8, instruction="cbz")]
    use, = [r for r in graph["relationships"] if r["task_name"] == "callback_task"]
    assert (use["operation"], use["object_site"], use["object_resolution"]) == (
        "receive", queue["site"], "mutable_handle_slot_candidate")
    unattributed, = [r for r in graph["unresolved"] if r["object_site"] == queue["site"]]
    assert unattributed["task_site"] is None
    assert unattributed["object_resolution"] == "no_direct_task_path"
    assert unattributed["evidence"]["handle_resolution"] == "returned_handle"
    after_call, = [r for r in graph["unresolved"] if r["task_name"] == "callback_task"]
    assert after_call["object_site"] is None
    assert (after_call["operation"], after_call["object_resolution"]) == ("send", "unknown_handle")
    assert any(limit["task_site"] == use["task_site"] and limit["reason"] == "unresolved_indirect_callee"
               for limit in graph["traversal_limits"])


def test_static_descriptor_address_and_unknown_payload_owner(firmware):
    with firmware.open("rb") as f:
        image = Image(f, {})
        control = ELFFile(f).get_section_by_name(".symtab").get_symbol_by_name("control")[0]["st_value"]
    symbols = {name: pc for pc, name in image.functions.items()}
    apis = {symbols[n]: n for n in ("k_sem_take", "_txe_block_release")}
    calls = find_calls(image, apis, {}, {})
    task = dict(origin="static_descriptor", site=0xa0000, entry=symbols["event_task"], caller_pc=None, name="reader")
    obj = dict(site=control, storage_address=control, kind="semaphore", family="semaphore",
               handle_source="argument", caller_pc=None)
    ops = [dict(site=pc, api=apis[dst], operation=apis[dst], caller_pc=owner, family=family,
                handle_args=args, roles=("object",) if args else ())
           for pc, owner, dst, *_ in calls
           for family, args in [("semaphore", (0,)) if apis[dst] == "k_sem_take" else ("block_pool", ())]]
    graph = object_relationships(image, calls, [task], [obj], ops)
    edge, = graph["relationships"]
    assert (edge["task_site"], edge["object_site"], edge["object_resolution"]) == (
        task["site"], control, "control_block_address")
    unresolved, = graph["unresolved"]
    assert unresolved["object_resolution"] == "unknown_payload_owner"
    obj["family"] = "timer"
    assert object_relationships(image, calls, [task], [obj], ops)["relationships"] == []


def test_registered_pointer_to_two_frame_fields(firmware):
    graph = analyze_workload(firmware, {}, "FreeRTOS")["object_graph"]
    made = sorted(o["site"] for o in graph["objects"] if o["caller"] == "frame_parent")
    edges = [r for r in graph["relationships"] if r["task_name"] == "frame_child"]
    assert [(r["operation"], r["object_site"]) for r in edges] == [("receive", made[0]), ("send", made[1])]
    assert all(r["object_resolution"] == "mutable_frame_slot_candidate" for r in edges)
    assert len({r["evidence"]["frame_owner"] for r in edges}) == 1
    assert edges[1]["evidence"]["frame_offset"] == edges[0]["evidence"]["frame_offset"] + 4


def test_parameter_spill_survives_only_as_candidate(firmware):
    graph = analyze_workload(firmware, {}, "FreeRTOS")["object_graph"]
    obj, = [o for o in graph["objects"] if o["caller"] == "spill_parent"]
    edge, = [r for r in graph["relationships"] if r["task_name"] == "spill_child"]
    assert (edge["operation"], edge["object_site"]) == ("receive", obj["site"])
    assert edge["object_resolution"] == "mutable_parameter_spill_candidate"
    assert edge["evidence"]["parameter_spills"][0]["argument"] == 0
    # A conflicting byte write to the second spill removes its candidate.
    unknown, = [r for r in graph["unresolved"] if r["task_name"] == "spill_child"]
    assert unknown["operation"] == "send" and unknown["object_site"] is None


def test_parameter_heap_field_with_competing_writers_and_bounds(firmware):
    graph = analyze_workload(firmware, {}, "FreeRTOS")["object_graph"]
    made = sorted(o["site"] for o in graph["objects"] if o["caller"] == "heap_parent")
    edge, = [r for r in graph["relationships"] if r["task_name"] == "heap_child"]
    assert (edge["object_resolution"], edge["object_site"]) == ("mutable_heap_field_candidate", made[0])
    field, = edge["evidence"]["parameter_fields"]
    assert (field["offset"], field["requested_bytes"]) == (0, 8)
    unknown = [r for r in graph["unresolved"] if r["task_name"] == "heap_child"]
    assert {r["object_resolution"] for r in unknown} == {"ambiguous_or_unknown_heap_field", "unknown_handle"}
    ambiguous, = [r for r in unknown if r["operation"] == "send"]
    assert len(ambiguous["evidence"]["parameter_fields"][0]["store_sites"]) == 2


def test_reaching_frame_store_for_each_helper_call(firmware):
    graph = analyze_workload(firmware, {}, "FreeRTOS")["object_graph"]
    made = sorted(o["site"] for o in graph["objects"] if o["caller"] == "reach_task")
    edges = [r for r in graph["relationships"] if r["task_name"] == "reach_task"]
    assert sorted(r["object_site"] for r in edges) == made
    assert {r["object_resolution"] for r in edges} == {"reaching_frame_store_candidate"}
    assert len({r["operation_site"] for r in edges}) == 1
    assert len({r["evidence"]["reaching_store"]["store_site"] for r in edges}) == 2
