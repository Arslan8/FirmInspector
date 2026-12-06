"""Cache a linked image's FreeRTOS task, boundary and loop evidence."""
from functools import cached_property


class TaskDiscovery:
    def __init__(self, guest):
        self.guest = guest

    @classmethod
    def for_binary(cls, image):
        # All binary passes analyze original code using the same validated symbol companion.
        if not hasattr(image, "freertos_discovery"):
            from .image import load_guest_image
            image.freertos_discovery = cls(load_guest_image(image.symbol_path))
        return image.freertos_discovery

    @cached_property
    def program(self):
        from .instances import Program
        return Program(self.guest)

    @cached_property
    def instances(self):
        from .instances import discover_instances
        return discover_instances(self.program)

    @cached_property
    def boundaries(self):
        from .boundaries import TaskBoundaries
        return TaskBoundaries(self.guest)

    def loops(self, entries=(), *, include_terminal=True):
        from .loops import analyze_task_loops
        return analyze_task_loops(self.program, self.instances, entries, include_terminal=include_terminal)
