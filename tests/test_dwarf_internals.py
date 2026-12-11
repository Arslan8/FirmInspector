"""DWARF reading stays bounded and conservative on malformed or narrow input."""
from types import SimpleNamespace

from firminspector.linked.common import dwarf as dwarf_module


# Following DW_AT_abstract_origin for a name is bounded and cycle-safe.
def test_origin_chain_is_bounded():
    die = SimpleNamespace(offset=1, attributes={"DW_AT_abstract_origin": SimpleNamespace(name="DW_AT_abstract_origin")})
    die.get_DIE_from_attribute = lambda name: die
    assert dwarf_module._name(die) is None
    chain = [SimpleNamespace(offset=i, attributes={"DW_AT_abstract_origin": SimpleNamespace(name="x")})
             for i in range(20)]
    for i, link in enumerate(chain):
        link.get_DIE_from_attribute = lambda name, i=i: chain[i + 1]
    assert dwarf_module._name(chain[0]) is None


# Call sites of a collected function (zeroed addresses) describe no code.
def test_call_site_outside_its_function_is_ignored():
    class Attribute(SimpleNamespace):
        pass
    die = SimpleNamespace(attributes={"DW_AT_call_return_pc": Attribute(value=0)}, iter_children=lambda: iter(()))
    assert dwarf_module._call_site(None, die, ((0x100, 0x200),)) is None
    die.attributes["DW_AT_call_return_pc"] = Attribute(value=0x180)
    assert dwarf_module._call_site(None, die, ((0x100, 0x200),)).return_pc == 0x180


# GCC claims a narrow argument's value in the DWARF stack's generic type:
# fw_crc16_update(0xffff, ...) has call value -1 while the caller passes the
# zero-extended halfword. That is agreement, not a contradiction.
def test_narrow_call_value_agrees_with_its_extended_word():
    assert dwarf_module._agrees(0xffff, (0xffffffff, False)) and dwarf_module._agrees(0xffffffff, (0xffff, False))
    assert dwarf_module._agrees(0xff, (-1, False)) and dwarf_module._agrees(0x7f, (0x7f, False))
    assert not dwarf_module._agrees(0x5, (0x6, False)) and not dwarf_module._agrees(0x1ffff, (0xffffffff, False))
    assert dwarf_module._agrees(0x8001, (0x8000, True)) and not dwarf_module._agrees(0x8001, (0x8000, False))
