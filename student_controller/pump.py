"""Pump control for the GHU-2 greenhouse (percent speed, 0 to 100).

Owner: <Ryan Weber>
"""

import math

START = 0.30
STOP = 0.40
LOW = 0.20
LIMIT = 60.0


def control_pump(readings, setpoints, dt, state) -> float:
    soil = readings.soil_vwc
    if not math.isfinite(soil) or not 0.0 <= soil <= 1.0:
        state["pump_on"] = False
        return 0.0

    on = bool(state.get("pump_on", False))
    if soil <= START:
        on = True
    elif soil >= STOP:
        on = False
    state["pump_on"] = on

    if soil < LOW:
        return 100.0

    rh = readings.rh_pct
    if not math.isfinite(rh) or not 0.0 <= rh <= 100.0 or rh >= LIMIT:
        return 0.0

    return 100.0 if on else 0.0
