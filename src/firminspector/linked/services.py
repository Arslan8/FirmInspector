"""Conservative service and calling-context analysis used by software consumers."""
from .catalog import PROFILES
from .common.target import thumb2_m_profile
from .image import LinkedImage
from .providers import verified_matches
from .workload.inference import infer


def inspect_services(path, *, use_dwarf=True, immutable_literals=False,
                     aapcs_calls=False, aapcs_stack_arguments=False):
    """Report kernel services, caller contexts and arguments from the linked program."""
    image = LinkedImage(path, use_dwarf=use_dwarf)
    if not thumb2_m_profile(image):
        return {"status": "unsupported", "reason": "unsupported Thumb ABI"}
    matches = verified_matches(image)
    if len(matches) != 1:
        return {"status": "unknown", "reason": "no unique linked kernel ABI",
                "matches": sorted(matches)}
    kernel, proof = next(iter(matches.items()))
    profile = next(p for p in PROFILES if p.name == kernel)
    options = dict(immutable_literals=immutable_literals, aapcs_calls=aapcs_calls,
                   aapcs_stack_arguments=aapcs_stack_arguments)
    facts = infer(image, profile, options)
    return {"status": "matched", "abi_mode": proof.mode, "anchors": list(proof.anchors),
            "workload": facts.report()}
