"""
BLACKSITE: ECHO — Audio Manager
Positional audio, sound generation, music playback.
"""

import logging
import math
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

import config

if TYPE_CHECKING:
    import pygame

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_SAMPLE_RATE = 44100
_BIT_DEPTH = 16
_STEREO = 2
_MAX_16BIT = 2 ** (_BIT_DEPTH - 1) - 1

# Bump when the synthesis code changes so stale on-disk caches are ignored.
_SOUND_CACHE_VERSION = 1


def _normalise(arr: np.ndarray) -> np.ndarray:
    """Normalise float array to [-1, 1]."""
    mx = np.max(np.abs(arr))
    if mx > 0:
        arr = arr / mx
    return np.clip(arr, -1.0, 1.0)


def _to_pygame_buffer(arr: np.ndarray) -> bytes:
    """Convert float64 array [-1,1] to 16-bit PCM bytes."""
    arr = np.clip(arr, -1.0, 1.0)
    return (arr * _MAX_16BIT).astype(np.int16).tobytes()


# ---------------------------------------------------------------------------
# Sound generators
# ---------------------------------------------------------------------------


def _gen_sine(freq: float, duration: float, volume: float = 1.0) -> np.ndarray:
    n = int(_SAMPLE_RATE * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    return np.sin(2 * np.pi * freq * t) * volume


def _gen_square(freq: float, duration: float, volume: float = 1.0) -> np.ndarray:
    n = int(_SAMPLE_RATE * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    return np.sign(np.sin(2 * np.pi * freq * t)) * volume


def _gen_triangle(freq: float, duration: float, volume: float = 1.0) -> np.ndarray:
    n = int(_SAMPLE_RATE * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    return (2 * np.abs(2 * (freq * t - np.floor(freq * t + 0.5))) - 1) * volume


def _gen_noise(duration: float, volume: float = 1.0) -> np.ndarray:
    n = int(_SAMPLE_RATE * duration)
    return np.random.uniform(-1, 1, n) * volume


def _gen_pulse(freq: float, duration: float, volume: float = 1.0) -> np.ndarray:
    """Short percussive pulse: a sine wave with exponential decay."""
    n = int(_SAMPLE_RATE * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    envelope = np.exp(-t * 15)
    return np.sin(2 * np.pi * freq * t) * envelope * volume


def _gen_enveloped(freq: float, duration: float,
                   attack: float = 0.01, decay: float = 0.1,
                   wave_type: str = "sine", volume: float = 1.0) -> np.ndarray:
    """Sine/triangle/square with ADSR-style envelope."""
    n = int(_SAMPLE_RATE * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    if wave_type == "square":
        sig = np.sign(np.sin(2 * np.pi * freq * t))
    elif wave_type == "triangle":
        sig = 2 * np.abs(2 * (freq * t - np.floor(freq * t + 0.5))) - 1
    else:
        sig = np.sin(2 * np.pi * freq * t)

    env = np.ones(n)
    at = int(_SAMPLE_RATE * attack)
    dt = int(_SAMPLE_RATE * decay)
    env[:at] = np.linspace(0, 1, at)
    env[at:at + dt] = np.linspace(1, 0.6, min(dt, n - at))
    env[min(at + dt, n):] = np.exp(-t[min(at + dt, n):] * 3)
    return sig * env * volume


def _mono_to_stereo(mono: np.ndarray) -> np.ndarray:
    """Convert mono (N,) to stereo (N, 2) interleaved."""
    return np.column_stack([mono, mono])


def _make_sound(wave_generator) -> "pygame.mixer.Sound | None":
    """Wrap a wave generator into a pygame Sound."""
    import pygame
    try:
        mono = wave_generator()
        mono = _normalise(mono)
        stereo = _mono_to_stereo(mono)
        buf = _to_pygame_buffer(stereo)
        return pygame.mixer.Sound(buffer=buf)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Internal mixing helpers (used only for building richer placeholder sounds)
# ---------------------------------------------------------------------------


def _pad_to(arr: np.ndarray, n: int) -> np.ndarray:
    """Pad or trim mono array to length n."""
    if arr.shape[0] == n:
        return arr
    if arr.shape[0] > n:
        return arr[:n]
    out = np.zeros(n, dtype=arr.dtype if arr.dtype.kind == "f" else np.float64)
    out[: arr.shape[0]] = arr
    return out


def _mix(*layers: np.ndarray) -> np.ndarray:
    """Sum multiple mono arrays of possibly different lengths."""
    if not layers:
        return np.zeros(1, dtype=np.float64)
    n = max(a.shape[0] for a in layers)
    out = np.zeros(n, dtype=np.float64)
    for a in layers:
        out += _pad_to(a.astype(np.float64), n)
    return out


def _concat(*chunks: np.ndarray) -> np.ndarray:
    """Concatenate chunks in time."""
    return np.concatenate([c.astype(np.float64) for c in chunks])


def _silence(duration: float) -> np.ndarray:
    return np.zeros(int(_SAMPLE_RATE * duration), dtype=np.float64)


def _apply_env(arr: np.ndarray, attack: float, release: float,
               sustain_level: float = 1.0, decay_rate: float | None = None) -> np.ndarray:
    """Attack/decay/release envelope shaping."""
    n = arr.shape[0]
    if n == 0:
        return arr
    env = np.ones(n, dtype=np.float64) * sustain_level
    at = min(int(_SAMPLE_RATE * attack), n)
    rl = min(int(_SAMPLE_RATE * release), n - at)
    if at > 0:
        env[:at] = np.linspace(0.0, 1.0, at)
    if rl > 0:
        env[n - rl:] = np.linspace(sustain_level, 0.0, rl)
    if decay_rate is not None:
        t = np.linspace(0, n / _SAMPLE_RATE, n, endpoint=False)
        env = env * np.exp(-t * decay_rate)
    return arr * env


def _sweep(f_start: float, f_end: float, duration: float,
           wave: str = "sine", volume: float = 1.0) -> np.ndarray:
    """Frequency sweep (linear) from f_start to f_end."""
    n = int(_SAMPLE_RATE * duration)
    if n <= 0:
        return np.zeros(0, dtype=np.float64)
    # Instantaneous frequency ramps linearly; phase = 2π ∫f dt
    freqs = np.linspace(f_start, f_end, n)
    phase = 2 * np.pi * np.cumsum(freqs) / _SAMPLE_RATE
    if wave == "square":
        sig = np.sign(np.sin(phase))
    elif wave == "triangle":
        sig = 2 * np.abs((phase / (2 * np.pi)) - np.floor((phase / (2 * np.pi)) + 0.5)) - 1
        sig = 2 * sig - 0.0  # already in [-1,1]-ish
    else:
        sig = np.sin(phase)
    return sig * volume


def _lowpass(arr: np.ndarray, cutoff_hz: float) -> np.ndarray:
    """Simple 1-pole IIR lowpass filter (for taming noise into rumble)."""
    if arr.size == 0:
        return arr
    dt = 1.0 / _SAMPLE_RATE
    rc = 1.0 / (2 * math.pi * max(cutoff_hz, 1.0))
    alpha = dt / (rc + dt)
    out = np.empty_like(arr, dtype=np.float64)
    prev = 0.0
    for i in range(arr.shape[0]):
        prev = prev + alpha * (arr[i] - prev)
        out[i] = prev
    return out


def _highpass(arr: np.ndarray, cutoff_hz: float) -> np.ndarray:
    """Simple 1-pole IIR highpass filter (for crackly noise textures)."""
    if arr.size == 0:
        return arr
    dt = 1.0 / _SAMPLE_RATE
    rc = 1.0 / (2 * math.pi * max(cutoff_hz, 1.0))
    alpha = rc / (rc + dt)
    out = np.empty_like(arr, dtype=np.float64)
    prev_in = 0.0
    prev_out = 0.0
    for i in range(arr.shape[0]):
        cur = arr[i]
        prev_out = alpha * (prev_out + cur - prev_in)
        prev_in = cur
        out[i] = prev_out
    return out


def _tremolo(arr: np.ndarray, rate_hz: float, depth: float = 0.5) -> np.ndarray:
    """Amplitude modulation for pulsing effects (alarms, klaxons, hums)."""
    n = arr.shape[0]
    if n == 0:
        return arr
    t = np.linspace(0, n / _SAMPLE_RATE, n, endpoint=False)
    mod = 1.0 - depth + depth * (0.5 + 0.5 * np.sin(2 * np.pi * rate_hz * t))
    return arr * mod


def _vibrato_sine(freq: float, duration: float,
                  vibrato_hz: float = 5.0, vibrato_depth: float = 3.0,
                  volume: float = 1.0) -> np.ndarray:
    """Sine wave whose frequency is modulated by a slow sinusoid."""
    n = int(_SAMPLE_RATE * duration)
    if n <= 0:
        return np.zeros(0, dtype=np.float64)
    t = np.linspace(0, duration, n, endpoint=False)
    inst = freq + vibrato_depth * np.sin(2 * np.pi * vibrato_hz * t)
    phase = 2 * np.pi * np.cumsum(inst) / _SAMPLE_RATE
    return np.sin(phase) * volume


# ---------------------------------------------------------------------------
# Sound definitions — each entry is a factory that returns a mono ndarray
# ---------------------------------------------------------------------------

def _sound_from_buffer(buf: np.ndarray) -> "pygame.mixer.Sound | None":
    import pygame
    try:
        return pygame.mixer.Sound(buffer=buf.tobytes())
    except Exception:
        return None


def _build_placeholder_sounds(cache_path: "Path | None" = None) -> dict:
    """Generate all placeholder sounds as pygame.mixer.Sound objects.

    Rich, layered synthesis suited to a 2001-era retro tactical FPS aesthetic.
    All layers use only numpy + the module-level generator helpers — no external
    audio libraries.

    The synthesized 16-bit stereo buffers are cached to *cache_path* (an ``.npz``)
    so subsequent launches skip the ~200 ms of DSP. The cache is keyed by
    ``_SOUND_CACHE_VERSION``; bump that constant to invalidate it.
    """
    # Fast path: rebuild Sounds straight from a cached buffer set.
    if cache_path is not None and Path(cache_path).is_file():
        try:
            data = np.load(str(cache_path))
            if int(data.get("__version__", -1)) == _SOUND_CACHE_VERSION:
                cached = {
                    name: _sound_from_buffer(data[name])
                    for name in data.files if name != "__version__"
                }
                cached = {k: v for k, v in cached.items() if v is not None}
                if cached:
                    return cached
        except Exception:
            pass

    S = {}          # name -> pygame Sound (stereo)
    raw: dict[str, np.ndarray] = {}   # name -> int16 (N, 2) buffer for caching

    def add(name: str, wave_gen):
        try:
            mono = _normalise(wave_gen())
            stereo = _mono_to_stereo(mono)
            buf = (np.clip(stereo, -1.0, 1.0) * _MAX_16BIT).astype(np.int16)
        except Exception:
            return
        raw[name] = buf
        s = _sound_from_buffer(buf)
        if s is not None:
            S[name] = s

    # ------------------------------------------------------------------
    # -- Weapons --
    # ------------------------------------------------------------------

    def pistol_shot():
        # Sharp crack: high-pass noise burst + short bright pulse + low thump
        crack = _highpass(_gen_noise(0.10, 1.0), 1800)
        crack = _apply_env(crack, 0.001, 0.06, decay_rate=35)
        body = _gen_pulse(720, 0.10, 0.9)
        thump = _gen_pulse(90, 0.12, 0.7)
        tail = _apply_env(_lowpass(_gen_noise(0.08, 0.4), 900), 0.001, 0.07,
                          decay_rate=25)
        return _mix(crack * 0.9, body, thump * 0.6, tail)
    add("pistol_shot", pistol_shot)

    def shotgun_shot():
        # Deep boom: heavy low thump, wide-band noise blast, slow rumble tail
        boom = _gen_pulse(70, 0.35, 1.0)
        sub = _gen_pulse(45, 0.40, 0.9)
        blast = _gen_noise(0.28, 1.0)
        blast = _apply_env(blast, 0.002, 0.20, decay_rate=8)
        rumble = _apply_env(_lowpass(_gen_noise(0.45, 0.9), 260),
                            0.005, 0.30, decay_rate=4)
        crack = _apply_env(_highpass(_gen_noise(0.06, 0.9), 2500),
                           0.0005, 0.05, decay_rate=45)
        return _mix(boom, sub * 0.8, blast * 0.7, rumble, crack * 0.5)
    add("shotgun_shot", shotgun_shot)

    def smg_shot():
        # Fast snap: very short, tight bright noise + high pulse
        snap = _highpass(_gen_noise(0.05, 1.0), 2200)
        snap = _apply_env(snap, 0.0005, 0.03, decay_rate=60)
        body = _gen_pulse(850, 0.06, 0.7)
        click = _gen_pulse(1500, 0.02, 0.4)
        return _mix(snap, body, click)
    add("smg_shot", smg_shot)

    # ------------------------------------------------------------------
    # -- SFX --
    # ------------------------------------------------------------------

    def reload():
        # Mechanical click + slide + seat: three little events in sequence
        click1 = _apply_env(_highpass(_gen_noise(0.04, 1.0), 1500),
                            0.0005, 0.035, decay_rate=50)
        click1 = _mix(click1, _gen_pulse(1200, 0.03, 0.4))
        gap1 = _silence(0.10)
        slide = _apply_env(_lowpass(_gen_noise(0.18, 0.8), 1200),
                           0.02, 0.15, decay_rate=6)
        slide = _mix(slide, _gen_enveloped(320, 0.18, 0.02, 0.10, "triangle", 0.35))
        gap2 = _silence(0.08)
        seat = _apply_env(_highpass(_gen_noise(0.05, 1.0), 1200),
                          0.0005, 0.045, decay_rate=45)
        seat = _mix(seat, _gen_pulse(500, 0.05, 0.6))
        return _concat(click1, gap1, slide, gap2, seat)
    add("reload", reload)

    def footstep():
        # Generic footstep: soft thump + brief scuff of noise
        thump = _gen_pulse(120, 0.08, 0.6)
        scuff = _apply_env(_lowpass(_gen_noise(0.09, 0.7), 1800),
                           0.001, 0.07, decay_rate=25)
        return _mix(thump, scuff * 0.6)
    add("footstep", footstep)

    def footstep_concrete():
        # Harder, drier: sharp mid thump + gritty highpassed dust
        thump = _gen_pulse(180, 0.07, 0.7)
        grit = _apply_env(_highpass(_gen_noise(0.08, 0.6), 2000),
                          0.0008, 0.06, decay_rate=30)
        low = _gen_pulse(80, 0.05, 0.4)
        return _mix(thump, grit * 0.5, low)
    add("footstep_concrete", footstep_concrete)

    def footstep_metal():
        # Metallic grate: high ringy click + brief ping + noise scrape
        ping = _apply_env(_gen_sine(2600, 0.10, 0.5), 0.001, 0.09, decay_rate=25)
        ping2 = _apply_env(_gen_sine(3400, 0.08, 0.35), 0.001, 0.07, decay_rate=30)
        thump = _gen_pulse(220, 0.05, 0.55)
        scrape = _apply_env(_highpass(_gen_noise(0.08, 0.6), 2500),
                            0.001, 0.06, decay_rate=25)
        return _mix(ping, ping2, thump, scrape * 0.5)
    add("footstep_metal", footstep_metal)

    def hurt():
        # Player pain grunt: pitched-down growl + noise breath
        base = _vibrato_sine(220, 0.28, vibrato_hz=18, vibrato_depth=25, volume=0.9)
        base = _apply_env(base, 0.005, 0.22)
        grit = _apply_env(_lowpass(_gen_noise(0.28, 0.6), 1200),
                          0.005, 0.22, decay_rate=6)
        low = _apply_env(_gen_triangle(150, 0.30, 0.5), 0.01, 0.20, decay_rate=5)
        return _mix(base, grit * 0.5, low)
    add("hurt", hurt)

    def pickup():
        # Rising chime: two-note ascending pure tones with a shimmering tail
        a = _apply_env(_gen_sine(880, 0.12, 0.7), 0.005, 0.10, decay_rate=6)
        b_delayed = _concat(_silence(0.08),
                            _apply_env(_gen_sine(1320, 0.14, 0.7),
                                       0.005, 0.12, decay_rate=6))
        shimmer = _apply_env(_gen_sine(2640, 0.20, 0.25), 0.02, 0.18, decay_rate=8)
        return _mix(a, b_delayed, shimmer)
    add("pickup", pickup)

    def pickup_ammo():
        # Ammo click-clatter + short low chime
        click = _apply_env(_highpass(_gen_noise(0.06, 0.9), 2200),
                           0.0005, 0.05, decay_rate=45)
        click = _mix(click, _gen_pulse(1400, 0.04, 0.35))
        tone_delayed = _concat(_silence(0.06),
                               _apply_env(_gen_sine(660, 0.14, 0.5),
                                          0.003, 0.12, decay_rate=8))
        return _mix(click, tone_delayed)
    add("pickup_ammo", pickup_ammo)

    def pickup_keycard():
        # Digital shimmer: quick chirp sweep + confirming double-beep
        sweep = _apply_env(_sweep(700, 1600, 0.12, "sine", 0.6),
                           0.003, 0.10, decay_rate=6)
        beep1 = _apply_env(_gen_sine(1200, 0.06, 0.5), 0.001, 0.05, decay_rate=15)
        gap = _silence(0.04)
        beep2 = _apply_env(_gen_sine(1600, 0.08, 0.55), 0.001, 0.07, decay_rate=12)
        seq = _concat(_silence(0.14), beep1, gap, beep2)
        return _mix(sweep, seq)
    add("pickup_keycard", pickup_keycard)

    # ------------------------------------------------------------------
    # -- Enemy --
    # ------------------------------------------------------------------

    def drone_hum():
        # Menacing hover hum: low fundamental + harmonics + subtle tremolo
        dur = 1.6
        f1 = _gen_sine(90, dur, 0.55)
        f2 = _gen_sine(180, dur, 0.30)
        f3 = _gen_sine(270, dur, 0.18)
        wobble = _vibrato_sine(360, dur, vibrato_hz=3.5, vibrato_depth=6, volume=0.12)
        air = _lowpass(_gen_noise(dur, 0.4), 800) * 0.35
        mix = _mix(f1, f2, f3, wobble, air)
        mix = _tremolo(mix, rate_hz=6.0, depth=0.25)
        return _apply_env(mix, 0.15, 0.20)
    add("drone_hum", drone_hum)

    def guard_alert():
        # Sharp radio crackle + rising alert tone
        crackle = _highpass(_gen_noise(0.15, 1.0), 3000)
        crackle = _apply_env(crackle, 0.001, 0.14, decay_rate=15)
        squelch = _apply_env(_gen_sine(2200, 0.05, 0.45), 0.001, 0.045, decay_rate=25)
        gap = _silence(0.05)
        alert1 = _apply_env(_gen_square(700, 0.10, 0.6), 0.002, 0.09, decay_rate=6)
        alert2 = _apply_env(_gen_square(950, 0.14, 0.6), 0.002, 0.12, decay_rate=5)
        tail_click = _apply_env(_highpass(_gen_noise(0.05, 0.7), 2500),
                                0.001, 0.04, decay_rate=30)
        return _concat(_mix(crackle, squelch), gap, alert1, alert2, tail_click)
    add("guard_alert", guard_alert)

    def guard_pain():
        # Short pained grunt: pitched low tone + noise texture, fast decay
        tone = _vibrato_sine(260, 0.32, vibrato_hz=12, vibrato_depth=18, volume=0.85)
        tone = _apply_env(tone, 0.004, 0.25, decay_rate=5)
        rasp = _apply_env(_lowpass(_gen_noise(0.30, 0.6), 1400),
                          0.003, 0.22, decay_rate=6)
        sub = _apply_env(_gen_triangle(160, 0.30, 0.4), 0.005, 0.24, decay_rate=5)
        return _mix(tone, rasp * 0.55, sub)
    add("guard_pain", guard_pain)

    def heavy_roar():
        # Deep, long, terrifying roar: sub rumble + growl + throat noise
        dur = 1.4
        sub = _gen_sine(55, dur, 0.7)
        growl = _vibrato_sine(110, dur, vibrato_hz=7.5, vibrato_depth=14, volume=0.6)
        harm = _vibrato_sine(220, dur, vibrato_hz=5.5, vibrato_depth=10, volume=0.3)
        throat = _apply_env(_lowpass(_gen_noise(dur, 0.85), 700), 0.05, 0.30, decay_rate=1.2)
        bark = _apply_env(_gen_square(90, 0.35, 0.5), 0.005, 0.30, decay_rate=3)
        mix = _mix(sub, growl, harm, throat * 0.7, bark)
        mix = _tremolo(mix, rate_hz=4.5, depth=0.30)
        return _apply_env(mix, 0.03, 0.35)
    add("heavy_roar", heavy_roar)

    def heavy_charge():
        # Charging attack: rising growl sweep + accelerating pulsed noise
        dur = 1.0
        sweep_low = _sweep(70, 160, dur, "sine", 0.6)
        sweep_growl = _sweep(140, 320, dur, "triangle", 0.35)
        noise = _lowpass(_gen_noise(dur, 0.7), 900)
        noise = _tremolo(noise, rate_hz=9.0, depth=0.6)
        thud = _gen_pulse(60, 0.25, 0.9)
        mix = _mix(sweep_low, sweep_growl, noise * 0.6, thud)
        return _apply_env(mix, 0.05, 0.20)
    add("heavy_charge", heavy_charge)

    def enemy_death():
        # Collapsing/deflating: descending pitch sweep + tapering rasp
        dur = 0.9
        collapse = _sweep(280, 60, dur, "square", 0.55)
        air = _apply_env(_lowpass(_gen_noise(dur, 0.7), 1500),
                         0.005, 0.60, decay_rate=2.2)
        thud_delayed = _concat(_silence(0.65), _gen_pulse(80, 0.25, 0.7))
        return _mix(collapse, air * 0.6, thud_delayed)
    add("enemy_death", enemy_death)

    # ------------------------------------------------------------------
    # -- Environment --
    # ------------------------------------------------------------------

    def door():
        # Heavy mechanical door: initial clunk, sustained grinding slide, thud
        clunk = _apply_env(_gen_pulse(90, 0.10, 0.9), 0.001, 0.09, decay_rate=15)
        clunk = _mix(clunk, _apply_env(_highpass(_gen_noise(0.08, 0.7), 2000),
                                       0.001, 0.07, decay_rate=25))
        grind_dur = 0.75
        grind_body = _lowpass(_gen_noise(grind_dur, 0.7), 900)
        grind_body = _tremolo(grind_body, rate_hz=22, depth=0.35)
        grind_tone = _gen_triangle(140, grind_dur, 0.35)
        grind = _mix(grind_body, grind_tone)
        grind = _apply_env(grind, 0.05, 0.15)
        thud = _gen_pulse(60, 0.30, 0.9)
        return _concat(clunk, _silence(0.05), grind, _silence(0.02), thud)
    add("door", door)

    def terminal_beep():
        # Classic CRT keypress: bright square blip + tiny click
        blip = _apply_env(_gen_square(1400, 0.06, 0.5), 0.001, 0.05, decay_rate=20)
        harm = _apply_env(_gen_sine(2800, 0.05, 0.2), 0.001, 0.04, decay_rate=25)
        click = _apply_env(_highpass(_gen_noise(0.015, 0.5), 3000),
                           0.0002, 0.013, decay_rate=80)
        return _mix(blip, harm, click)
    add("terminal_beep", terminal_beep)

    def alarm():
        # Pulsing klaxon: two-tone dissonant square that oscillates
        dur = 1.2
        base = _gen_square(660, dur, 0.55)
        harm = _gen_square(880, dur, 0.35)
        mix = _mix(base, harm)
        mix = _tremolo(mix, rate_hz=4.0, depth=0.9)
        mix = _apply_env(mix, 0.02, 0.05)
        return mix
    add("alarm", alarm)

    def menu_click():
        # Light UI click: short high blip
        blip = _apply_env(_gen_sine(1100, 0.035, 0.5), 0.0005, 0.032, decay_rate=35)
        tick = _apply_env(_highpass(_gen_noise(0.012, 0.4), 3500),
                          0.0002, 0.011, decay_rate=90)
        return _mix(blip, tick)
    add("menu_click", menu_click)

    def health_station():
        # Healing charge-up sweep: rising pure tone + shimmer harmonics
        dur = 0.65
        main = _sweep(400, 1000, dur, "sine", 0.6)
        harm = _sweep(800, 2000, dur, "sine", 0.25)
        shimmer = _sweep(1600, 3200, dur, "sine", 0.12)
        chime = _concat(_silence(dur - 0.05),
                        _apply_env(_gen_sine(1500, 0.20, 0.5),
                                   0.002, 0.18, decay_rate=6))
        mix = _mix(main, harm, shimmer, chime)
        return _apply_env(mix, 0.02, 0.10)
    add("health_station", health_station)

    def ambient_hum():
        # Deep facility drone: multi-layer low tones + air noise + slow tremolo
        dur = 4.0
        f_sub = _gen_sine(45, dur, 0.55)
        f_low = _gen_sine(90, dur, 0.35)
        f_mid = _gen_sine(135, dur, 0.18)  # slight harmonic
        detune = _gen_sine(46.5, dur, 0.35)  # beat with fundamental for movement
        air = _lowpass(_gen_noise(dur, 0.5), 500) * 0.35
        hiss = _highpass(_gen_noise(dur, 0.15), 4000) * 0.06
        wobble = _vibrato_sine(180, dur, vibrato_hz=0.4, vibrato_depth=1.5, volume=0.12)
        mix = _mix(f_sub, f_low, f_mid, detune, air, hiss, wobble)
        mix = _tremolo(mix, rate_hz=0.25, depth=0.15)
        # Long, smooth fade in/out so it loops cleanly-ish
        return _apply_env(mix, 0.30, 0.30)
    add("ambient_hum", ambient_hum)

    # ------------------------------------------------------------------
    # -- New sounds --
    # ------------------------------------------------------------------

    def camera_alert():
        # Camera detection: two ascending sharp digital beeps + faint whir
        beep1 = _apply_env(_gen_square(1200, 0.08, 0.55), 0.001, 0.07, decay_rate=15)
        beep2 = _apply_env(_gen_square(1800, 0.10, 0.55), 0.001, 0.08, decay_rate=12)
        whir_dur = 0.25
        whir = _apply_env(_gen_sine(240, whir_dur, 0.25), 0.02, 0.20, decay_rate=6)
        whir = _mix(whir, _lowpass(_gen_noise(whir_dur, 0.2), 1200) * 0.4)
        return _concat(beep1, _silence(0.05), beep2, _silence(0.03), whir)
    add("camera_alert", camera_alert)

    def vent_crawl():
        # Metal vent scrape: dry noise with tremolo + low body rumble
        dur = 0.55
        scrape = _highpass(_gen_noise(dur, 0.7), 1500)
        scrape = _tremolo(scrape, rate_hz=28, depth=0.6)
        scrape = _apply_env(scrape, 0.03, 0.15)
        body = _apply_env(_lowpass(_gen_noise(dur, 0.35), 350), 0.02, 0.20)
        clank = _apply_env(_gen_sine(2400, 0.05, 0.3), 0.001, 0.045, decay_rate=30)
        return _mix(scrape, body, _concat(_silence(0.30), clank))
    add("vent_crawl", vent_crawl)

    def explosion():
        # Self-destruct blast: initial crack, huge low boom, extended debris tail
        crack = _apply_env(_highpass(_gen_noise(0.15, 1.0), 2500),
                           0.001, 0.13, decay_rate=15)
        boom = _gen_pulse(40, 0.9, 1.0)
        sub = _gen_pulse(28, 1.1, 0.9)
        blast = _apply_env(_gen_noise(1.2, 1.0), 0.002, 1.10, decay_rate=2.5)
        rumble = _apply_env(_lowpass(_gen_noise(1.8, 0.9), 200),
                            0.02, 1.4, decay_rate=1.3)
        debris = _apply_env(_highpass(_gen_noise(1.4, 0.5), 1800),
                            0.10, 1.20, decay_rate=1.8)
        return _mix(crack, boom, sub, blast * 0.7, rumble, debris * 0.5)
    add("explosion", explosion)

    def player_death():
        # Player death: heartbeat-like thud pair + descending pitched groan + fade
        thud1 = _gen_pulse(60, 0.20, 0.9)
        thud2 = _concat(_silence(0.28), _gen_pulse(50, 0.22, 0.8))
        groan = _apply_env(_sweep(200, 60, 1.1, "triangle", 0.6),
                           0.02, 0.9, decay_rate=1.8)
        breath = _apply_env(_lowpass(_gen_noise(1.1, 0.5), 900),
                            0.05, 0.9, decay_rate=1.5)
        flatline = _concat(_silence(1.0),
                           _apply_env(_gen_sine(1000, 0.5, 0.35),
                                      0.005, 0.45, decay_rate=1.0))
        return _mix(thud1, thud2, groan, breath * 0.5, flatline)
    add("player_death", player_death)

    def countdown_beep():
        # Countdown tick: single sharp beep with slight radio grit
        beep = _apply_env(_gen_square(950, 0.14, 0.6), 0.001, 0.12, decay_rate=10)
        harm = _apply_env(_gen_sine(1900, 0.10, 0.25), 0.001, 0.09, decay_rate=15)
        click = _apply_env(_highpass(_gen_noise(0.02, 0.5), 3000),
                           0.0002, 0.018, decay_rate=80)
        return _mix(beep, harm, click)
    add("countdown_beep", countdown_beep)

    if cache_path is not None and raw:
        try:
            Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(
                str(cache_path),
                __version__=np.array(_SOUND_CACHE_VERSION),
                **raw,
            )
        except Exception:
            pass

    return S


# ---------------------------------------------------------------------------
# AudioManager
# ---------------------------------------------------------------------------


class AudioManager:
    """Central audio controller for the game.

    Handles sound effects, ambient loops, music, positional audio, and volume
    respecting the global config values.
    """

    def __init__(self, use_placeholder: bool = True, cache_dir: "Path | str | None" = None):
        import pygame

        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._available = True
        self._warned_missing: set[str] = set()
        try:
            pygame.mixer.init(frequency=_SAMPLE_RATE,
                              size=-_BIT_DEPTH,
                              channels=_STEREO,
                              buffer=1024)
        except pygame.error:
            self._available = pygame.mixer.get_init() is not None

        self.use_placeholder = use_placeholder
        self.sounds: dict[str, "pygame.mixer.Sound"] = {}
        self.current_music: str | None = None
        self.music_channel: "pygame.mixer.Channel" | None = None
        self.ambient_channel: "pygame.mixer.Channel" | None = None
        self.ambient_name: str | None = None

        self._master_vol = config.MASTER_VOLUME
        self._sfx_vol = config.SFX_VOLUME
        self._music_vol = config.MUSIC_VOLUME
        self._max_dist = config.MAX_SOUND_DISTANCE
        self._muted = False
        if not self._available:
            self._channel_pool = []
            self._channel_priorities = {}
            return

        # Channel allocation (pygame has limited channels; we reserve a pool)
        pygame.mixer.set_num_channels(32)
        self._channels = {name: None for name in [
            "music", "ambient", "weapon", "player", "enemy", "ui"
        ]}
        # Channel 1 is reserved for ambient and must not be stolen by SFX.
        self._channel_pool = [pygame.mixer.Channel(i) for i in range(24) if i != 1]
        self._channel_priorities: dict[int, int] = {}

        # Priority ordering for sound types
        self._priority_map = {
            "pistol_shot": 100, "shotgun_shot": 100, "smg_shot": 100,
            "reload": 90, "hurt": 80, "pickup": 60,
            "footstep": 50, "door": 40,
            "guard_alert": 85, "guard_pain": 80, "heavy_roar": 85,
            "enemy_death": 80, "drone_hum": 30,
            "terminal_beep": 40, "alarm": 70, "menu_click": 50,
            "health_station": 40, "ambient_hum": 30,
        }

        if use_placeholder:
            cache_path = (self._cache_dir / f"sound_cache_v{_SOUND_CACHE_VERSION}.npz"
                          if self._cache_dir is not None else None)
            self.sounds = _build_placeholder_sounds(cache_path)
        else:
            self._load_real_sounds()

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def _load_real_sounds(self) -> None:
        """Load from game/assets/audio/ when real files exist."""
        import pygame
        audio_dir = Path(__file__).resolve().parent.parent / "assets" / "audio"
        if not audio_dir.is_dir():
            return  # no real audio; user should switch to placeholder
        for fpath in audio_dir.iterdir():
            if fpath.suffix.lower() in (".wav", ".ogg", ".mp3"):
                name = fpath.stem
                try:
                    self.sounds[name] = pygame.mixer.Sound(str(fpath))
                except pygame.error:
                    pass

    # ------------------------------------------------------------------
    # Volume helpers
    # ------------------------------------------------------------------

    @property
    def master_volume(self) -> float:
        return self._master_vol if not self._muted else 0.0

    @master_volume.setter
    def master_volume(self, value: float) -> None:
        self._master_vol = max(0.0, min(1.0, value))

    @property
    def sfx_volume(self) -> float:
        return self._sfx_vol if not self._muted else 0.0

    @sfx_volume.setter
    def sfx_volume(self, value: float) -> None:
        self._sfx_vol = max(0.0, min(1.0, value))

    @property
    def music_volume(self) -> float:
        return self._music_vol if not self._muted else 0.0

    @music_volume.setter
    def music_volume(self, value: float) -> None:
        self._music_vol = max(0.0, min(1.0, value))

    # ------------------------------------------------------------------
    # Sound playback
    # ------------------------------------------------------------------

    def play_sound(self, name: str, position: tuple[float, float] | None = None,
                   listener_pos: tuple[float, float] = (0, 0),
                   listener_angle: float = 0,
                   volume: float = 1.0) -> None:
        """Play a named sound effect with optional positional audio.

        Parameters
        ----------
        name : str
            Key into self.sounds.
        position : (float, float) or None
            World position of the sound source. None = non-positional (full vol).
        listener_pos : (float, float)
            Current listener position.
        listener_angle : float
            Listener facing direction in degrees (0 = +x axis, CCW).
        volume : float
            Per-call gain multiplier (0..1) applied on top of the SFX volume.
        """
        if not self._available:
            return
        sound = self.sounds.get(name)
        if sound is None:
            if name not in self._warned_missing:
                self._warned_missing.add(name)
                logger.warning("Sound '%s' not found, skipping (further misses silenced).", name)
            return

        # Do the distance check before channel allocation so inaudible sounds
        # cannot steal an active channel.
        vol = self.master_volume * self.sfx_volume * max(0.0, min(1.0, volume))
        if position is not None:
            dx = position[0] - listener_pos[0]
            dy = position[1] - listener_pos[1]
            dist = math.sqrt(dx * dx + dy * dy)
            if dist >= self._max_dist:
                return

        channel = self._pick_channel(name)
        if channel is None:
            return  # all channels busy with higher priority sounds

        if position is not None:
            dist_atten = max(0.0, 1.0 - dist / self._max_dist)

            # Angle (listener-relative)
            angle_to_src = math.atan2(dy, dx)
            angle_diff = angle_to_src - math.radians(listener_angle)

            # Pan
            left = max(0.0, (1.0 - math.sin(angle_diff)) * 0.5 * dist_atten)
            right = max(0.0, (1.0 + math.sin(angle_diff)) * 0.5 * dist_atten)

            channel.set_volume(left * vol, right * vol)
        else:
            channel.set_volume(vol, vol)

        channel.play(sound)
        self._channel_priorities[id(channel)] = self._priority_map.get(name, 50)

    def _pick_channel(self, name: str) -> "pygame.mixer.Channel | None":
        """Pick an available channel or steal from a lower-priority sound."""
        incoming_prio = self._priority_map.get(name, 50)
        # First: find any quiet channel
        for ch in self._channel_pool:
            if not ch.get_busy():
                return ch

        # Steal from lowest-priority busy channel
        worst_prio = float("inf")
        worst_ch = None
        for ch in self._channel_pool:
            if not ch.get_busy():
                continue
            current_prio = self._channel_priorities.get(id(ch), 0)
            if current_prio < worst_prio:
                worst_prio = current_prio
                worst_ch = ch

        return worst_ch if worst_ch is not None and incoming_prio > worst_prio else None

    # ------------------------------------------------------------------
    # Ambient
    # ------------------------------------------------------------------

    def play_ambient(self, name: str) -> None:
        """Loop a background ambient sound."""
        import pygame
        if not self._available:
            return
        sound = self.sounds.get(name)
        if sound is None:
            return

        if self.ambient_channel is not None:
            self.ambient_channel.stop()

        ch_idx = 1  # reserve channel 1 for ambient
        self.ambient_channel = pygame.mixer.Channel(ch_idx)
        # Ambient beds follow the music slider, not SFX.
        vol = self.master_volume * self.music_volume
        self.ambient_channel.set_volume(vol, vol)
        self.ambient_channel.play(sound, loops=-1)
        self.ambient_name = name

    def pause(self) -> None:
        """Pause all playing sound effects, the ambient bed and music."""
        if not self._available:
            return
        import pygame
        pygame.mixer.pause()
        pygame.mixer.music.pause()

    def resume(self) -> None:
        """Resume everything paused by :meth:`pause`."""
        if not self._available:
            return
        import pygame
        pygame.mixer.unpause()
        pygame.mixer.music.unpause()

    def stop_ambient(self) -> None:
        if not self._available:
            self.ambient_name = None
            return
        if self.ambient_channel is not None:
            self.ambient_channel.stop()
        self.ambient_name = None

    # ------------------------------------------------------------------
    # Music
    # ------------------------------------------------------------------

    def play_music(self, name: str, loop: bool = True) -> None:
        """Play a music track from assets/music/."""
        import pygame

        if not self._available:
            return
        music_dir = Path(__file__).resolve().parent.parent / "assets" / "music"
        candidates = [
            music_dir / f"{name}.ogg",
            music_dir / f"{name}.wav",
            music_dir / f"{name}.mp3",
        ]
        path = None
        for p in candidates:
            if p.is_file():
                path = str(p)
                break

        if path is None:
            logger.warning("Music '%s' not found in %s", name, music_dir)
            return

        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.set_volume(self.master_volume * self.music_volume)
            pygame.mixer.music.play(loops=-1 if loop else 0)
            self.current_music = name
        except pygame.error as e:
            logger.error("Music error: %s", e)

    def stop_music(self) -> None:
        if not self._available:
            self.current_music = None
            return
        import pygame
        pygame.mixer.music.stop()
        self.current_music = None

    def set_music_volume(self, vol: float) -> None:
        self.music_volume = vol
        if not self._available:
            return
        import pygame
        pygame.mixer.music.set_volume(self.master_volume * self.music_volume)
        # Ambient bed follows the music slider too.
        if self.ambient_channel is not None:
            avol = self.master_volume * self.music_volume
            self.ambient_channel.set_volume(avol, avol)

    # ------------------------------------------------------------------
    # Misc
    # ------------------------------------------------------------------

    def mute(self) -> None:
        self._muted = True
        self._apply_mute()

    def unmute(self) -> None:
        self._muted = False
        self._apply_mute()

    def toggle_mute(self) -> bool:
        if self._muted:
            self.unmute()
        else:
            self.mute()
        return self._muted

    def _apply_mute(self) -> None:
        if not self._available:
            return
        import pygame
        vol = self.master_volume * self.sfx_volume
        for ch in self._channel_pool:
            ch.set_volume(vol, vol)
        pygame.mixer.music.set_volume(self.master_volume * self.music_volume)

    def cleanup(self) -> None:
        """Stop all sounds and release mixer resources."""
        if not self._available:
            return
        import pygame
        self.stop_ambient()
        self.stop_music()
        for ch in self._channel_pool:
            ch.stop()
        try:
            pygame.mixer.quit()
        except pygame.error:
            pass

    def get_sound_names(self) -> list[str]:
        """Return list of loaded sound identifiers."""
        return list(self.sounds.keys())

    def __del__(self):
        try:
            self.cleanup()
        except Exception:
            pass
