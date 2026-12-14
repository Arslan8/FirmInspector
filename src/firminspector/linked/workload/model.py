"""The service operations and task-to-service membership inferred from one linked image."""
from dataclasses import dataclass


@dataclass
class ServiceCall:
    pc: int
    caller: str
    subsystem: str
    service: str
    word_constants: dict[int, int]
    constants: dict[int, int]
    wait: str | None
    refusal: str | None
    service_site: int | None = None  # Tail of a forwarding helper, when this observation is at its caller.
    hooks: tuple = ()  # Registered application hooks the call may run (workload.hooks): its effect is incomplete.

    def report(self):
        row = dict(site=hex(self.pc), caller=self.caller, subsystem=self.subsystem, service=self.service,
                   constants={str(index): value for index, value in sorted(self.constants.items())},
                   word_constants={str(index): value for index, value in sorted(self.word_constants.items())})
        if self.service_site is not None:
            row["service_site"] = hex(self.service_site)
        if self.wait is not None:
            row["wait"] = self.wait
        if self.hooks:
            row["effect"] = "incomplete"
            row["hooks"] = list(self.hooks)
        return row


@dataclass
class Workload:
    kernel: str
    calls: dict[int, ServiceCall]
    tasks: list[dict]
    unresolved_registrations: list[str]
    # The lowering checks its target and caller against decoded functions at the time it emits.
    callers: dict
    targets: dict

    def report(self):
        return dict(kernel=self.kernel, services=[call.report() for call in self.calls.values()],
                    tasks=self.tasks, unresolved_task_entries=len(self.unresolved_registrations),
                    unresolved_registrations=self.unresolved_registrations,
                    coverage="mapped direct Thumb calls and tail transfers")


def retry_functions(workload):
    """A native relocation retry can target the registered tasks and their identified callers."""
    names = set()
    for task in workload.get("tasks", ()):
        names.add(task["entry"])
        names.update(workload["services"][index]["caller"] for index in task["services"])
    return names
