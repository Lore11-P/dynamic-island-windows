from __future__ import annotations


class Spring:
    """Damped harmonic oscillator used for every liquid morph on the island."""

    __slots__ = ("value", "velocity", "target", "stiffness", "damping", "mass")

    def __init__(self, value: float = 0.0, stiffness: float = 240.0,
                 damping: float = 24.0, mass: float = 1.0):
        self.value = float(value)
        self.velocity = 0.0
        self.target = float(value)
        self.stiffness = float(stiffness)
        self.damping = float(damping)
        self.mass = float(mass)

    def snap(self, value: float) -> None:
        self.value = float(value)
        self.target = float(value)
        self.velocity = 0.0

    def step(self, target: float, dt: float) -> bool:
        """Advance towards target. Returns True while still moving."""
        self.target = float(target)
        dt = min(max(dt, 0.0), 0.05)
        if dt <= 0.0:
            return abs(self.value - self.target) > 0.001 or abs(self.velocity) > 0.001

        steps = max(1, int(dt / (1.0 / 240.0)) + 1)
        h = dt / steps
        k = self.stiffness
        c = self.damping
        m = self.mass
        for _ in range(steps):
            force = -k * (self.value - self.target) - c * self.velocity
            self.velocity += (force / m) * h
            self.value += self.velocity * h

        if abs(self.value - self.target) < 0.05 and abs(self.velocity) < 0.5:
            self.value = self.target
            self.velocity = 0.0
            return False
        return True

    @property
    def settled(self) -> bool:
        return abs(self.value - self.target) < 0.01 and abs(self.velocity) < 0.01


class Ease:
    """Simple exponential approach for fades and colours."""

    __slots__ = ("value", "target", "speed")

    def __init__(self, value: float = 0.0, speed: float = 14.0):
        self.value = float(value)
        self.target = float(value)
        self.speed = float(speed)

    def snap(self, value: float) -> None:
        self.value = float(value)
        self.target = float(value)

    def step(self, target: float, dt: float) -> bool:
        self.target = float(target)
        dt = min(max(dt, 0.0), 0.1)
        self.value += (self.target - self.value) * (1.0 - pow(2.718281828, -self.speed * dt))
        if abs(self.target - self.value) < 0.002:
            self.value = self.target
            return False
        return True
