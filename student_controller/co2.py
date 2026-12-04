"""Select a CO2 sensor reading and command the GHU-2 valve.

Owner: <Sevin Kwon>
"""
import math

FREEZE_REPEATS = 2
BACKUP_OFFSET_GAIN = 0.15

def control_co2(readings, setpoints, dt, state) -> float:
    """Return the valve opening percentage for the current tick."""
    k30 = readings.co2_ppm_primary
    scd41 = readings.co2_ppm_backup
    k30_valid = math.isfinite(k30) and k30 >= 0
    scd41_valid = math.isfinite(scd41) and scd41 >= 0
    previous_k30 = state.get("co2_previous_k30")

    # Two repeats after the first sample make three identical readings.
    repeats = 0
    if k30_valid and k30 == previous_k30:
        repeats = state.get("co2_k30_repeats", 0) + 1
    state["co2_previous_k30"] = k30 if k30_valid else None
    state["co2_k30_repeats"] = repeats

    backup_offset = state.get("co2_backup_offset", 0.0)
    # using_scd41 = False. This was a tuning variable that we decided not to continue with.
    if k30_valid and repeats < FREEZE_REPEATS:
        estimate = k30
        if scd41_valid and repeats == 0:
            # Learn the backup's offset only while K30 is responding.
            backup_offset += BACKUP_OFFSET_GAIN * (scd41 - k30 - backup_offset)
            state["co2_backup_offset"] = backup_offset
    elif scd41_valid:
        estimate = scd41 - backup_offset
        # using_scd41 = True
    else:
        return 0.0

    low = 830
    middle = 850
    high = 870
    
    """if using_scd41:
        low = 880
        middle = 900
        high = 920"""

    if estimate < low:
        return 10.0
    if estimate < middle:
        return 5.0
    if estimate < high:
        return 2.0
    return 0.0
