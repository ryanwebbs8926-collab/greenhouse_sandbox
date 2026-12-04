"""Pump control for the GHU-2 greenhouse (percent speed, 0 to 100).

Owner: <Ryan Weber>
"""

import math

START = 0.30
STOP = 0.40
LOW = 0.20
LIMIT = 60.0


def control_pump(readings, setpoints, dt, state) -> float:
    """Return the pump speed for this tick, a number in [0, 100].

    Parameters
    ----------
    readings : SensorReadings
        temperature_c, rh_pct, co2_ppm_primary (K30), co2_ppm_backup (SCD41),
        soil_vwc, par_umol_m2_s.
    setpoints : Setpoints
        temperature_c (day and night aware), co2_ppm, rh_pct, soil_vwc,
        is_daytime.
    dt : float
        The length of this tick in seconds (60 by default).
    state : dict
        A plain dictionary you may use to remember values between ticks.
        All four actuator files share this one dictionary, so start every
        key you use with this file's name (for example, state["pump_total"]).
        Two files that both write state["total"] overwrite each other.

    Returns
    -------
    float
        Pump speed percent, from 0 to 100.
    """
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

    # Original template instructions for the pump stub.
    # TODO: Replace this stub with your Milestone 3 pump design.
    # Your M3 flowchart is the specification. Keep each command in range
    # before you return it:
    #   1. At the top of this file, add "from .helpers import _clamp".
    #   2. Return "_clamp(u, 0.0, 100.0)", where u is your command.
