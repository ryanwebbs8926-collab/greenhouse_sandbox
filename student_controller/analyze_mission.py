"""Analyze three 30-sol GHU-2 missions with the Milestone 4 sensor faults."""

from argparse import ArgumentParser
import math
from pathlib import Path
import sys

import matplotlib.pyplot as plt
import pandas as pd

from martian_greenhouse_sim.constants import (
    LETTUCE_CO2_HIGH_PPM,
    LETTUCE_CO2_LOW_PPM,
    LETTUCE_RH_HIGH_PCT,
    LETTUCE_RH_LOW_PCT,
    M4_SENSOR_FAULTS,
    SOL_SECONDS,
)
from martian_greenhouse_sim.hardware import Hardware
from martian_greenhouse_sim.simulation import (
    load_student_controller,
    load_student_hardware,
    run_simulation,
)


SEEDS = (42, 7, 1234)
METRIC_COLUMNS = (
    "seed",
    "sol",
    "mean_temp_error_c",
    "pct_temp_in_band",
    "pct_co2_in_band",
    "energy_kwh",
    "storm",
    "k30_frozen_min",
    "scd41_drift_min",
)


def setpoint_c(time_s):
    """Return the 23 °C daytime or 18 °C nighttime target for a mission time."""
    sun_phase = 2 * math.pi * time_s / SOL_SECONDS - math.pi / 2
    return 23.0 if math.sin(sun_phase) > 0 else 18.0


def find_windows(flags, times):
    """Return active windows from tick starts and the final tick end.

    Each flag covers the interval between consecutive entries in times.
    A window ends at the first inactive tick start or the end of the log.
    """
    windows = []
    window_start = None
    for active, time_s in zip(flags, times):
        if active and window_start is None:
            window_start = time_s
        elif not active and window_start is not None:
            windows.append((window_start, time_s))
            window_start = None

    if window_start is not None:
        windows.append((window_start, times[-1]))
    return windows


def summarize_sol(rows):
    """Calculate one complete sol's metrics from its start-of-tick log rows."""
    target_c = rows["time_s"].map(setpoint_c)
    temp_error = (rows["t_in_c"] - target_c).abs()
    interval_s = rows["interval_end_s"] - rows["interval_start_s"]
    co2_in_band = rows["co2_ppm"].between(LETTUCE_CO2_LOW_PPM, LETTUCE_CO2_HIGH_PPM)

    return {
        "mean_temp_error_c": temp_error.mean(),
        "pct_temp_in_band": 100 * (temp_error <= 2).mean(),
        "pct_co2_in_band": 100 * co2_in_band.mean(),
        "energy_kwh": (rows["electrical_w"] * interval_s).sum() / 3_600_000,
        "storm": bool(rows["dust_storm_active"].any()),
        "k30_frozen_min": interval_s[rows["co2_freeze_active"]].sum() / 60,
        "scd41_drift_min": interval_s[rows["scd41_drift_active"]].sum() / 60,
    }


def shade_windows(ax, flags, times, label, color):
    """Shade each event window on an axis whose horizontal unit is sols."""
    for index, (start_s, end_s) in enumerate(find_windows(flags, times)):
        ax.axvspan(
            start_s / SOL_SECONDS,
            end_s / SOL_SECONDS,
            color=color,
            alpha=0.24,
            label=label if index == 0 else None,
        )


def save_figure(fig, path):
    """Add readable grids and legends, then save and close a figure."""
    for ax in fig.axes:
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=0.24)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=9)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def plot_temperature(log, times, label, path):
    """Plot measured and target temperatures with the band and dust storm."""
    sol_edges = [time_s / SOL_SECONDS for time_s in times]
    targets = log["time_s"].map(setpoint_c).tolist()
    edge_targets = [*targets, targets[-1]]

    fig, ax = plt.subplots(figsize=(11, 4.4), constrained_layout=True)
    ax.fill_between(
        sol_edges,
        [target - 2 for target in edge_targets],
        [target + 2 for target in edge_targets],
        step="post",
        color="#D7E8F4",
        label="Target ±2 °C",
    )
    shade_windows(ax, log["dust_storm_active"], times, "Dust storm", "#C88438")
    ax.stairs(
        targets, sol_edges, baseline=None, color="#335675", linestyle="--",
        label="Target (23 °C day / 18 °C night)",
    )
    ax.plot(log["sol"], log["t_in_c"], color="#152C47", label="Inside temperature")
    ax.set(
        title=f"Temperature Tracking | {label}",
        xlabel="Mission time (sol)",
        ylabel="Temperature (°C)",
        xlim=(sol_edges[0], sol_edges[-1]),
    )
    save_figure(fig, path)


def plot_co2(log, times, label, path):
    """Plot actual CO₂ and both sensor readings across the fault windows."""
    fig, ax = plt.subplots(figsize=(11, 4.4), constrained_layout=True)
    ax.axhspan(
        LETTUCE_CO2_LOW_PPM,
        LETTUCE_CO2_HIGH_PPM,
        color="#DFEFE4",
        label=f"Target range ({LETTUCE_CO2_LOW_PPM:g}–{LETTUCE_CO2_HIGH_PPM:g} ppm)",
    )
    shade_windows(ax, log["co2_freeze_active"], times, "K30 freeze", "#E2A547")
    shade_windows(ax, log["scd41_drift_active"], times, "SCD41 drift", "#AD86C6")
    ax.plot(
        log["sol"], log["co2_k30_reading"], color="#9F4B09", alpha=0.85,
        label="K30 reading",
    )
    ax.plot(
        log["sol"], log["co2_scd41_reading"], color="#694182", alpha=0.85,
        label="SCD41 reading",
    )
    ax.plot(log["sol"], log["co2_ppm"], color="#153353", label="Actual CO₂")
    ax.set(
        title=f"CO₂ Concentration and Sensor Faults | {label}",
        xlabel="Mission time (sol)",
        ylabel="CO₂ concentration (ppm)",
        xlim=(times[0] / SOL_SECONDS, times[-1] / SOL_SECONDS),
    )
    save_figure(fig, path)


def plot_pump_effort(log, times, label, path, pump_module):
    """Plot the pump commands alongside soil water content and humidity."""
    sol_edges = [time_s / SOL_SECONDS for time_s in times]
    fig, (pump_ax, soil_ax, rh_ax) = plt.subplots(
        3, 1, sharex=True, figsize=(11, 7), constrained_layout=True
    )
    fig.suptitle(f"Irrigation Pump Effort | {label}")

    pump_ax.stairs(
        log["pump_pct"], sol_edges, baseline=None, color="#17588C",
        label="Pump command",
    )
    pump_ax.set(ylabel="Pump command (%)", ylim=(-5, 105), yticks=range(0, 101, 25))

    soil_ax.plot(log["sol"], log["soil_vwc"], color="#296342", label="Soil moisture")
    for setting, name, color, style in (
        ("START", "Start threshold", "#A04C12", "--"),
        ("STOP", "Stop threshold", "#635088", ":"),
        ("LOW", "Emergency threshold", "#56616B", "-."),
    ):
        value = getattr(pump_module, setting, None)
        if isinstance(value, (int, float)) and 0 <= value <= 1:
            soil_ax.axhline(value, color=color, linestyle=style, label=f"{name} ({value:.2f})")
    soil_ax.set_ylabel("Soil VWC (m³/m³)")

    rh_ax.axhspan(
        LETTUCE_RH_LOW_PCT,
        LETTUCE_RH_HIGH_PCT,
        color="#D8E9F4",
        label=f"Target range ({LETTUCE_RH_LOW_PCT:g}–{LETTUCE_RH_HIGH_PCT:g}% RH)",
    )
    rh_ax.plot(log["sol"], log["rh_pct"], color="#954715", label="Relative humidity")
    rh_ax.set(
        ylabel="Relative humidity (%)",
        xlabel="Mission time (sol)",
        xlim=(sol_edges[0], sol_edges[-1]),
    )
    save_figure(fig, path)


def plot_per_sol_comparison(metrics, run_label, path):
    """Compare heater and LED energy per sol across the missions."""
    fig, ax = plt.subplots(figsize=(11, 4.4), constrained_layout=True)
    for seed, rows in metrics.groupby("seed", sort=False):
        ax.plot(rows["sol"], rows["energy_kwh"], marker=".", label=f"Seed {seed}")

    ax.set(
        title=f"Heater and LED Energy by Sol | {run_label}",
        xlabel="Mission sol (zero-based)",
        ylabel="Electrical energy (kWh/sol)",
    )
    if metrics.empty:
        ax.text(
            0.5, 0.5, "No complete sols recorded",
            ha="center", va="center", transform=ax.transAxes,
        )
        ax.set_xticks([])
        ax.set_yticks([])
    save_figure(fig, path)


def print_scoreboard(scores, path):
    """Print and save end-of-tick scores and the worst value for each metric."""
    worst = {
        "seed": "Worst",
        "temp": max(score["temp"] for score in scores),
        "co2": min(score["co2"] for score in scores),
        "rh": min(score["rh"] for score in scores),
        "survival": min(score["survival"] for score in scores),
        "mass": max(score["mass"] for score in scores),
    }
    lines = [
        "Scoreboard from simulation results (end-of-tick)",
        f"{'Seed':>8} {'Temp MAE (C)':>15} {'CO2 in band':>15} "
        f"{'RH in band':>13} {'Sols survived':>15} {'Launch mass (kg)':>18}",
    ]
    for score in [*scores, worst]:
        lines.append(
            f"{score['seed']:>8} {score['temp']:>15.2f} {score['co2']:>15.1%} "
            f"{score['rh']:>13.1%} {score['survival']:>15.2f} {score['mass']:>18.2f}"
        )
    scoreboard = "\n".join(lines)
    print(f"\n{scoreboard}")
    path.write_text(scoreboard + "\n", encoding="utf-8")


def main():
    """Run the missions and regenerate the logs, plots, table, and scoreboard."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--template", action="store_true",
        help="Try the script with the official starter template and the M3 hardware.",
    )
    args = parser.parse_args()
    sandbox = Path(__file__).resolve().parent
    pump_module = None

    if args.template:
        from student_controller_template import GreenhouseController

        controller = GreenhouseController
        hardware = Hardware(glazing="twin_wall", heater_w=3000)
        output_dir = sandbox / "template_analysis"
        run_label = "Starter template"
    else:
        try:
            controller = load_student_controller(search_dirs=[str(sandbox)])
        except FileNotFoundError as error:
            parser.error(f"{error} Use --template to try the script before integration.")
        hardware = load_student_hardware(search_dirs=[str(sandbox)])
        pump_module = sys.modules.get("student_controller.pump")
        output_dir = sandbox / "mission_analysis"
        run_label = "Team controller"

    output_dir.mkdir(exist_ok=True)
    daily_metrics = []
    pump_metrics = []
    scores = []
    print(f"{run_label} | M4 faults enabled")

    for seed in SEEDS:
        result = run_simulation(
            days=30,
            seed=seed,
            controller_cls=controller,
            hardware=hardware,
            log_records=True,
            sensor_overrides=M4_SENSOR_FAULTS,
        )
        log_path = output_dir / f"mission_log_{seed}.csv"
        with log_path.open("w", encoding="utf-8", newline="") as log_file:
            log_file.write(result.to_csv())
        log = pd.read_csv(log_path)
        times = [*log["interval_start_s"], log["interval_end_s"].iloc[-1]]
        pump_metrics.append({
            "seed": seed,
            "min_soil_vwc": log["soil_vwc"].min(),
            "pct_pump_on_log_ticks": 100 * (log["pump_pct"] > 0).mean(),
            "pct_rh_in_band_log_ticks": 100 * log["rh_pct"].between(
                LETTUCE_RH_LOW_PCT, LETTUCE_RH_HIGH_PCT
            ).mean(),
        })

        # Match the simulator's grouping by tick start and omit a partial final sol.
        complete_sols = int(times[-1] // SOL_SECONDS)
        sol_numbers = (log["time_s"] // SOL_SECONDS).astype(int)
        for sol, rows in log.groupby(sol_numbers):
            if sol < complete_sols:
                daily_metrics.append({"seed": seed, "sol": int(sol), **summarize_sol(rows)})

        label = f"Seed {seed} | {run_label}"
        plot_temperature(log, times, label, output_dir / f"temperature_{seed}.png")
        plot_co2(log, times, label, output_dir / f"co2_{seed}.png")
        plot_pump_effort(log, times, label, output_dir / f"pump_effort_{seed}.png", pump_module)
        scores.append({
            "seed": seed,
            "temp": result.mean_temp_error_c,
            "co2": result.co2_in_range_fraction,
            "rh": result.rh_in_range_fraction,
            "survival": result.sols_survived,
            "mass": result.launch_mass_kg,
        })
        print(f"Seed {seed} logged {complete_sols} complete sols using {result.glazing}, {result.heater_w} W")

    metrics = pd.DataFrame(daily_metrics, columns=METRIC_COLUMNS)
    metrics.to_csv(output_dir / "per_sol_metrics.csv", index=False)
    pd.DataFrame(pump_metrics).to_csv(output_dir / "pump_metrics.csv", index=False)
    plot_per_sol_comparison(metrics, run_label, output_dir / "per_sol_comparison.png")
    print(f"\nCSV metrics and figures from start-of-tick logs saved in {output_dir}")
    print_scoreboard(scores, output_dir / "scoreboard.txt")


if __name__ == "__main__":
    main()
