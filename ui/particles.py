"""Screen-space particle effects (sparks, blood)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pygame


@dataclass
class Particle:
    x: float          # screen pixels
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    color: tuple[int, int, int]
    size: int = 3


class ParticleSystem:
    def __init__(self) -> None:
        self.particles: list[Particle] = []

    def emit(self, x: float, y: float, count: int, color: tuple[int, int, int],
             speed: float = 200.0, life: float = 0.6, size: int = 3) -> None:
        for _ in range(count):
            angle = random.random() * math.tau
            v = random.uniform(0.4, 1.0) * speed
            self.particles.append(Particle(
                x=x, y=y,
                vx=math.cos(angle) * v,
                vy=math.sin(angle) * v,
                life=life,
                max_life=life,
                color=color,
                size=size,
            ))

    def update(self, dt: float) -> None:
        gravity = 500.0
        alive: list[Particle] = []
        for p in self.particles:
            p.life -= dt
            if p.life <= 0:
                continue
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vy += gravity * dt
            p.vx *= 0.98
            alive.append(p)
        self.particles = alive

    def draw(self, screen: pygame.Surface) -> None:
        for p in self.particles:
            t = max(0.0, p.life / p.max_life)
            r = int(p.color[0] * t)
            g = int(p.color[1] * t)
            b = int(p.color[2] * t)
            pygame.draw.rect(
                screen, (r, g, b),
                (int(p.x), int(p.y), p.size, p.size),
            )
