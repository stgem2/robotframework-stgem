"""A port fuel injection system of a spark-ignition engine, as a stgem SUT.

A simplified, self-contained closed-loop model in the spirit of the ARCH-COMP
"abstract fuel control" benchmark (no Simulink needed). It has three parts:

``EnginePlant`` - the physical engine, what the controller acts on:
    throttle body, intake manifold, fuel film on the intake port wall,
    combustion (air-fuel ratio), and the sensors the controller can read.

``FuelController`` - the engine control unit's fuel injection software:
    computes the fuel command from the sensor readings, using its own
    (calibrated) models of the air path and the wall film plus PI feedback.

``simulate`` - the closed loop that connects them, one time step at a time::

        pedal --> [ EnginePlant ] --sensors--> [ FuelController ]
                       ^                              |
                       +---------- fuel command ------+

``fuel_injection`` - the SUT for stgem: an annotated function whose
    arguments THROTTLE and ENGINE_SPEED and return value AFR are stgem features.

Planted defect: the controller's wall-film model is calibrated for
``x_hat = 0.28`` of the injected fuel wetting the port wall, but the plant
really wets ``x = 0.30``. With a correct calibration the air-fuel ratio stays
at 14.7. With the defect, each throttle change causes a short lean or rich
excursion. Typical driving stays within tolerance; only some sequences of
large throttle changes push the excursion out of the band.
"""

from collections import deque
from dataclasses import dataclass

import numpy as np

from stgem.features import PiecewiseConstantSignal, Real, Signal

AFR_REF = 14.7           # stoichiometric air-fuel ratio
HORIZON = 50.0           # s
PIECES = 10              # throttle segments of 5 s
DT = 0.01                # simulation step, s
SAMPLE = 0.05            # output and input sampling period, s


def throttle_air_flow(theta):
    """Air mass flow through the throttle (g/s) for a throttle angle in degrees."""
    return 2.821 - 0.05231 * theta + 0.10299 * theta ** 2 - 0.00063 * theta ** 3


def manifold_time_constant(engine_speed):
    """Intake manifold filling time constant (s); slower at low engine speed."""
    return 0.12 * 1000.0 / engine_speed


# ---------------------------------------------------------------------------
# Plant: the physical engine
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PlantParameters:
    wall_wetting: float = 0.30        # x: fraction of injected fuel that wets the port wall
    tau_film: float = 0.45            # s, evaporation time constant of the wall film
    throttle_rate: float = 20.0       # deg/s, slew-rate limit of the throttle motor
    tau_throttle: float = 0.1         # s, throttle plate lag
    sensor_delay: float = 0.10        # s, lambda sensor transport delay
    tau_sensor: float = 0.05          # s, lambda sensor lag


@dataclass(frozen=True)
class SensorReadings:
    """What the engine control unit can measure."""
    throttle_angle: float             # deg, throttle position sensor
    engine_speed: float               # rpm
    afr: float                        # air-fuel ratio from the lambda sensor (delayed, lagged)


class EnginePlant:
    """The physical engine. Starts in steady state at ``initial_pedal``.

    Each time step has two phases, because the controller reads the throttle
    position before it decides how much fuel to inject:

    1. ``move_throttle(pedal)``: the drive-by-wire throttle follows the
       requested angle (slew-rate limited, with a lag).
    2. ``inject(fuel_cmd)``: the air and fuel reach the cylinder; returns the
       air-fuel ratio of the burned mixture and updates the lambda sensor.
    """

    def __init__(self, engine_speed: float, initial_pedal: float,
                 params: PlantParameters = PlantParameters()):
        self.p = params
        self.engine_speed = engine_speed
        self.tau_manifold = manifold_time_constant(engine_speed)

        # Throttle body.
        self.motor_angle = initial_pedal        # slew-rate limited motor position
        self.throttle_angle = initial_pedal     # throttle plate angle
        # Intake manifold: air flow into the cylinders, g/s.
        self.cylinder_air = throttle_air_flow(initial_pedal)
        # Fuel film on the port wall, g (steady state).
        self.wall_film = params.tau_film * params.wall_wetting * self.cylinder_air / AFR_REF
        # Lambda sensor: transport delay line and lagged reading.
        delay_steps = int(round(params.sensor_delay / DT))
        self._sensor_delay_line = deque([AFR_REF] * (delay_steps + 1), maxlen=delay_steps + 1)
        self.sensed_afr = AFR_REF

    def move_throttle(self, pedal: float) -> None:
        p = self.p
        step = float(np.clip(pedal - self.motor_angle, -p.throttle_rate * DT, p.throttle_rate * DT))
        self.motor_angle += step
        self.throttle_angle += (self.motor_angle - self.throttle_angle) * DT / p.tau_throttle

    def sensors(self) -> SensorReadings:
        return SensorReadings(self.throttle_angle, self.engine_speed, self.sensed_afr)

    def inject(self, fuel_cmd: float) -> float:
        p = self.p
        # Intake manifold: cylinder air flow lags the throttle air flow.
        air_in = throttle_air_flow(self.throttle_angle)
        self.cylinder_air += (air_in - self.cylinder_air) * DT / self.tau_manifold
        # Wall wetting (x-tau model): part of the injected fuel goes to the
        # wall film, the film evaporates into the cylinder.
        fuel_in_cylinder = (1 - p.wall_wetting) * fuel_cmd + self.wall_film / p.tau_film
        self.wall_film += (p.wall_wetting * fuel_cmd - self.wall_film / p.tau_film) * DT
        # Combustion.
        afr = self.cylinder_air / max(fuel_in_cylinder, 1e-6)
        # Lambda sensor: transport delay, then a first-order lag.
        self._sensor_delay_line.append(afr)
        delayed = self._sensor_delay_line[0]
        self.sensed_afr += (delayed - self.sensed_afr) * DT / p.tau_sensor
        return afr


# ---------------------------------------------------------------------------
# Controller: the fuel injection software in the engine control unit
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ControllerCalibration:
    wall_wetting: float = 0.28        # x_hat: the planted defect (the plant has 0.30)
    tau_film: float = 0.45            # s, wall-film time constant assumed by the controller
    kp: float = 0.04                  # PI gains on the relative AFR error
    ki: float = 0.14
    integral_limit: float = 0.5       # anti-windup clamp of the PI integrator


class FuelController:
    """Computes the fuel command from sensor readings.

    - Air path model: the same throttle air-flow map and manifold lag as the
      engine, so the controller knows how much air reaches the cylinder.
    - Feedforward: inverts the calibrated wall-wetting model so that
      air / 14.7 grams of fuel should reach the cylinder.
    - Feedback: PI trim on the lambda sensor's air-fuel ratio.
    """

    def __init__(self, initial: SensorReadings, calibration: ControllerCalibration = ControllerCalibration()):
        self.c = calibration
        self.tau_manifold = manifold_time_constant(initial.engine_speed)
        self.estimated_air = throttle_air_flow(initial.throttle_angle)
        self.estimated_film = calibration.tau_film * calibration.wall_wetting * self.estimated_air / AFR_REF
        self.integral = 0.0

    def step(self, sensors: SensorReadings) -> float:
        c = self.c
        # Air path model.
        air_in = throttle_air_flow(sensors.throttle_angle)
        self.estimated_air += (air_in - self.estimated_air) * DT / self.tau_manifold
        # PI trim on the relative air-fuel ratio error.
        error = (sensors.afr - AFR_REF) / AFR_REF
        self.integral = float(np.clip(self.integral + error * DT, -c.integral_limit, c.integral_limit))
        trim = 1.0 + c.kp * error + c.ki * self.integral
        # Feedforward: invert the wall-film model for the fuel that should reach the cylinder.
        fuel_target = self.estimated_air / AFR_REF * trim
        fuel_cmd = max(0.0, (fuel_target - self.estimated_film / c.tau_film) / (1 - c.wall_wetting))
        self.estimated_film += (c.wall_wetting * fuel_cmd - self.estimated_film / c.tau_film) * DT
        return fuel_cmd


# ---------------------------------------------------------------------------
# Closed loop
# ---------------------------------------------------------------------------
def simulate(throttle_t, throttle_v, engine_speed, x_hat=ControllerCalibration.wall_wetting,
             plant_params: PlantParameters = PlantParameters()):
    """Simulate one 50 s scenario. ``throttle_*`` is the requested throttle angle
    (deg) over time, ``engine_speed`` in rpm, ``x_hat`` the controller's
    wall-wetting calibration. Returns (timestamps, air-fuel ratio) sampled
    every SAMPLE seconds."""

    n = int(round(HORIZON / DT)) + 1
    t = np.arange(n) * DT
    pedal = np.interp(t, throttle_t, throttle_v)

    plant = EnginePlant(engine_speed, pedal[0], plant_params)
    controller = FuelController(plant.sensors(), ControllerCalibration(wall_wetting=x_hat))

    afr = np.empty(n)
    for i in range(n):
        plant.move_throttle(pedal[i])
        fuel_cmd = controller.step(plant.sensors())
        afr[i] = plant.inject(fuel_cmd)

    step = int(round(SAMPLE / DT))
    return t[::step], afr[::step]


# ---------------------------------------------------------------------------
# stgem system under test: annotated functions
# ---------------------------------------------------------------------------
# stgem reads the inputs and outputs from the annotations: each argument is an
# input feature, the returned list holds one value per output feature. Signal
# inputs arrive as their control points: here the 10 requested throttle angles.

def fuel_injection_sut(x_hat: float = ControllerCalibration.wall_wetting):
    """Returns the fuel injection model as a stgem SUT, with the controller's
    wall-wetting calibration ``x_hat``."""

    def fuel_injection(
        THROTTLE: PiecewiseConstantSignal([HORIZON / PIECES] * PIECES, sampling_period=SAMPLE,
                                          min_value=8.8, max_value=70.0),
        ENGINE_SPEED: Real(min_value=900, max_value=1100),
    ) -> [Signal("AFR", min_value=10, max_value=20, sampling_period=SAMPLE)]:  # noqa: F821
        t = np.arange(0, HORIZON + 1e-9, SAMPLE)
        pedal = np.asarray(THROTTLE)[np.minimum((t // (HORIZON / PIECES)).astype(int), PIECES - 1)]
        return [simulate(t, pedal, ENGINE_SPEED, x_hat=x_hat)]

    return fuel_injection


fuel_injection = fuel_injection_sut()                         # the controller with the planted defect
fuel_injection_calibrated = fuel_injection_sut(x_hat=0.30)    # reference: correctly calibrated

