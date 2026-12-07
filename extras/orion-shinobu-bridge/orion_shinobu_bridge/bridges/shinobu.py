"""Shinobu's optional Orion plugin. No L0 or conversation mutation.

Heartbeat returns an in-memory snapshot in constant time, refreshed at sensor
registration and by explicit tool calls. captured_at exposes snapshot freshness.
Only register_tools imports the host's ToolSpec because its registry checks type.
"""
import json

from acerola_orion.protocol import collect_eoq_status, collect_pulse


class OrionPlugin:
    name = "orion"

    def __init__(self, home=None):
        self.home = home
        self._pulse = None

    def register_sensors(self, kernel):
        self._pulse = collect_pulse(self.home).to_dict()
        kernel.register_sensor("orion_pulse", self.sensor)

    def sensor(self):
        # No filesystem, process enumeration, networking, or L0 work in heartbeat.
        return [{"kind": "orion_pulse", "payload": dict(self._pulse)}] if self._pulse is not None else []

    def pulse_status(self):
        self._pulse = collect_pulse(self.home).to_dict()
        return json.dumps(self._pulse, ensure_ascii=False, allow_nan=False)

    def eoq_status(self):
        return json.dumps(collect_eoq_status(self.home), ensure_ascii=False, allow_nan=False)

    def register_tools(self, kernel):
        from shinobu_core.protocol.engine import ToolSpec

        for name, description, handler in (
            ("orion_pulse_status", "Read sanitized Orion statistics.", self.pulse_status),
            ("orion_eoq_status", "Read EOQ and unattended mode statistics.", self.eoq_status),
        ):
            kernel.register_tool(ToolSpec(name=name, description=description,
                                         parameters={"type": "object", "properties": {}, "additionalProperties": False},
                                         handler=handler))
