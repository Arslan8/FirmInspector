"""ThreadX Cortex-M object APIs. The caller supplies storage for each control block."""
from .workload_apis import Creator, Operation


def _aliases(rows):
    # The error-checking entry adds its control-block-size argument after
    # the public creation arguments. Only their common prefix is decoded.
    return {prefix + name: spec for name, spec in rows.items()
            for prefix in ("tx_", "_tx_", "_txe_", "_txr_")}


_CREATION_FIELDS = {
    "queue": {"message_words": 2, "storage_bytes": 4},
    "semaphore": {"initial_count": 2},
    "mutex": {"priority_inheritance": 2},
    "event_flags": {},
    "byte_pool": {"pool_bytes": 3},
    "block_pool": {"block_bytes": 2, "pool_bytes": 4},
    "timer": {"callback": 2, "callback_input": 3, "initial_ticks": 4, "reschedule_ticks": 5, "auto_activate": 6},
}
CREATORS = _aliases({family + "_create": Creator(family, family, storage_arg=0,
                                                  parameter_args={"name_address": 1, **fields})
                     for family, fields in _CREATION_FIELDS.items()})


def _op(family, action, **fields):
    return Operation(family, action, parameter_args=fields, from_isr=None)


_OPS = {
    "queue_send": _op("queue", "send", wait_ticks=2),
    "queue_front_send": _op("queue", "send_front", wait_ticks=2),
    "queue_receive": _op("queue", "receive", wait_ticks=2),
    "queue_flush": _op("queue", "flush"),
    "semaphore_get": _op("semaphore", "take", wait_ticks=1),
    "semaphore_put": _op("semaphore", "give"),
    "semaphore_ceiling_put": _op("semaphore", "give_with_ceiling", ceiling=1),
    "mutex_get": _op("mutex", "acquire", wait_ticks=1),
    "mutex_put": _op("mutex", "release"),
    "event_flags_set": _op("event_flags", "set_flags", mask=1, option=2),
    "event_flags_get": _op("event_flags", "get_flags", mask=1, option=2, wait_ticks=4),
    "timer_activate": _op("timer", "activate"),
    "timer_deactivate": _op("timer", "deactivate"),
    "timer_change": _op("timer", "change", initial_ticks=1, reschedule_ticks=2),
    "byte_allocate": _op("byte_pool", "allocate", size_bytes=2, wait_ticks=3),
    "block_allocate": _op("block_pool", "allocate", wait_ticks=2),
}
for family in _CREATION_FIELDS:
    _OPS[family + "_delete"] = _op(family, "delete")
    _OPS[family + "_info_get"] = _op(family, "info_get")
for family in ("queue", "semaphore", "mutex", "byte_pool", "block_pool"):
    _OPS[family + "_prioritize"] = _op(family, "prioritize")
# Release receives a payload address. Its owning pool cannot be inferred from
# the value of the first argument alone.
for prefix in ("byte", "block"):
    _OPS[prefix + "_release"] = Operation(prefix + "_pool", "release_allocation",
                                          handle_args=(), roles=(), from_isr=None)
OPERATIONS = _aliases(_OPS)


def _attributes(spec, words):
    return {key: words[i] for key, i in spec.parameter_args.items() if i < len(words) and words[i] is not None}


def describe_creation(api, words):
    spec = CREATORS[api]
    return spec.kind, _attributes(spec, words)


def describe_operation(api, words):
    spec = OPERATIONS[api]
    return spec.operation, _attributes(spec, words)
