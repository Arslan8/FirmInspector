"""Identify the named kernel ABIs that FirmBOLT can verify on linked Thumb images."""
from .catalog import PROFILES
from .common.registry import KernelMatch
from .freertos.detection import detect as freertos_match
from .workload.inference import function_symbol


def service_match(image, anchors):
    if anchors and all(function_symbol(image, name) for name in anchors):
        return KernelMatch("direct-services", anchors)
    return None


def verified_matches(image):
    """Return every linked ABI match. A consumer must handle ambiguity explicitly."""
    result = {}
    match = freertos_match(image)
    if match is not None:
        result["freertos"] = match
    for profile in PROFILES:
        match = service_match(image, profile.anchors)
        if match is not None:
            result[profile.name] = match
    return result
