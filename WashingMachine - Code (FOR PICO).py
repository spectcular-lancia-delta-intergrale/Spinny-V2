"""
===============================================================================
SPINNY-TURBOWASH-V2-CODE
===============================================================================
Microcontroller: Raspberry Pi Pico (RP2040, 3.3V GPIO / 3.3V max ADC)

IMPORTANT SAFETY NOTE:
- Keep all Raspberry Pi Pico GPIO pins, buttons, the rotary dial, and the I2C
  LCD on low-voltage DC logic (3.3V / 5V as noted below).
- Never connect AC mains or high-current motor power directly to Pico pins.
  Always drive motors through a suitable motor driver, MOSFET stage, or
  isolated relay module with a shared ground (GND) reference where required.

1. I2C 16x2 LCD SCREEN (I2C0)
   - SDA  --> GP0 (Physical Pin 1)
   - SCL  --> GP1 (Physical Pin 2)
   - VCC  --> 3V3 (Pin 36) or VBUS (Pin 40, 5V) — check backpack specs;
              ensure I2C pull-ups do not pull GP0/GP1 above 3.3V.
   - GND  --> Any GND pin (e.g., Pin 3, 8, 13, 18, 23, 28, 33, 38)

2. MAIN DRIVE MOTOR CONTROL (Independent PWM + Optional Enable)
   - Speed PWM Signal --> GP6 (Physical Pin 9, PWM 3A) --> Motor Driver PWM/IN1
   - Optional Enable    --> GP4 (Physical Pin 6)          --> Motor Driver ENA/EN
   - Note: If using a simple ON/OFF relay/MOSFET module instead of PWM speed
     control, wire GP4 (or GP6) to the driver input; set duty to 0% or 100%
     as needed for your hardware.

3. WATER PUMP MOTOR CONTROL (Independent PWM + Optional Enable)
   - Speed PWM Signal --> GP7 (Physical Pin 10, PWM 3B) --> Pump Driver PWM/IN1
   - Optional Enable    --> GP5 (Physical Pin 7)           --> Pump Driver ENB/EN
   - Note: Because GP6 and GP7 share PWM slice 3 on RP2040, both run at
     1000 Hz while maintaining independent duty cycles (0%–100%).

4. ROTARY DIAL (Potentiometer on ADC0)
   - Left / CCW lug   --> GND (e.g., Pin 38)
   - Wiper (middle)   --> GP26 / ADC0 (Physical Pin 31)
   - Right / CW lug   --> 3V3(OUT) (Physical Pin 36) — DO NOT connect to 5V/VSYS
                        because the Pico ADC input maximum is 3.3V.

5. START BUTTON (Active-High with Internal Pull-Down)
   - One side         --> GP2 (Physical Pin 4)
   - Other side       --> 3V3(OUT) (Physical Pin 36)
   - Internal resistor is set to Pin.PULL_DOWN, so unpressed reads 0 and
     pressed pulls GP2 HIGH (1).

6. STOP BUTTON (Active-High with Internal Pull-Down)
   - One side         --> GP3 (Physical Pin 5)
   - Other side       --> 3V3(OUT) (Physical Pin 36)
   - Internal resistor is set to Pin.PULL_DOWN, so unpressed reads 0 and
     pressed pulls GP3 HIGH (1).
===============================================================================
"""

from machine import ADC, I2C, Pin, PWM
import time
from I2C_LCD import I2CLcd

# --- I2C & LCD Setup (GP0 = SDA, GP1 = SCL) ---
i2c = I2C(0, sda=Pin(0), scl=Pin(1), freq=400000)
devices = i2c.scan()
if not devices:
    raise RuntimeError("No I2C LCD found")

rows, cols = 2, 16
lcd = I2CLcd(i2c, devices[0], rows, cols)

# --- Pins & Peripherals ---
# GP6 (PWM 3A) = Main drive motor speed
# GP7 (PWM 3B) = Water pump motor speed
drive_pwm = PWM(Pin(6))
drive_pwm.freq(1000)
drive_pwm.duty_u16(0)

pump_pwm = PWM(Pin(7))
pump_pwm.freq(1000)
pump_pwm.duty_u16(0)

# Optional enable/relay pins
drive_en = Pin(4, Pin.OUT)
pump_en = Pin(5, Pin.OUT)
drive_en.off()
pump_en.off()

# GP26 (ADC0) = Rotary dial (0-3.3V)
# GP2 = Start button (active high with internal PULL_DOWN)
# GP3 = Stop button (active high with internal PULL_DOWN)
dial = ADC(Pin(26))
start_btn = Pin(2, Pin.IN, Pin.PULL_DOWN)
stop_btn = Pin(3, Pin.IN, Pin.PULL_DOWN)

MAX_CYCLE_SECONDS = 900  # 15 minutes hard cap for all cycles


def set_drive(pct):
    pct = max(0.0, min(100.0, pct))
    drive_pwm.duty_u16(int((pct / 100.0) * 65535))
    drive_en.value(1 if pct > 0.0 else 0)


def set_pump(pct):
    pct = max(0.0, min(100.0, pct))
    pump_pwm.duty_u16(int((pct / 100.0) * 65535))
    pump_en.value(1 if pct > 0.0 else 0)


def stop_all_motors():
    set_drive(0.0)
    set_pump(0.0)


def show_status(line1, line2=""):
    t1 = "{:<16}".format(line1[:16])
    t2 = "{:<16}".format(line2[:16])
    lcd.move_to(0, 0)
    lcd.putstr(t1)
    lcd.move_to(0, 1)
    lcd.putstr(t2)


def format_mm_ss(total_seconds):
    total_seconds = max(0, int(total_seconds))
    mins = total_seconds // 60
    secs = total_seconds % 60
    return "{:02d}:{:02d}".format(mins, secs)


def is_stop_pressed():
    if stop_btn.value() == 1:
        time.sleep_ms(25)
        return stop_btn.value() == 1
    return False


def wait_or_stop_with_ui(seconds, deadline_ms, cycle_name, phase_label):
    if seconds <= 0:
        return is_stop_pressed()

    target_ms = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
    if deadline_ms is not None and time.ticks_diff(deadline_ms, target_ms) < 0:
        target_ms = deadline_ms

    last_rem_str = None
    while time.ticks_diff(target_ms, time.ticks_ms()) > 0:
        if is_stop_pressed():
            return True

        rem_s = (time.ticks_diff(target_ms, time.ticks_ms()) + 999) // 1000
        rem_str = "{} {}".format(phase_label, format_mm_ss(rem_s))
        if rem_str != last_rem_str:
            last_rem_str = rem_str
            show_status(cycle_name, rem_str)

        time.sleep_ms(50)
    return False


def ramp_drive(start_pct, end_pct, duration_s, deadline_ms, cycle_name, steps=32):
    if steps <= 0 or duration_s <= 0:
        if time.ticks_diff(deadline_ms, time.ticks_ms()) > 0:
            set_drive(end_pct)
        return is_stop_pressed()

    show_status(cycle_name, "Ramp {:.0f}->{:.0f}%".format(start_pct, end_pct))
    step_delay_ms = max(10, int((duration_s * 1000) / steps))
    for i in range(steps + 1):
        if is_stop_pressed():
            return True
        if time.ticks_diff(deadline_ms, time.ticks_ms()) <= 0:
            break
        frac = i / steps
        set_drive(start_pct + (end_pct - start_pct) * frac)
        time.sleep_ms(step_delay_ms)
    return False


CYCLES = {
    1: {
        "name": "VarioWash",
        "est_label": "Est: 15 Min",
        "max_s": 900,
        "wash_s": 120,
        "wash_drive_pct": 50.0,
        "wash_pump_pct": 0.0,
        "pump_s": 15,
        "rinse_pump_pct": 75.0,
        "spin_s": 30,
        "spin_drive_pct": 80.0,
        "spin_pump_pct": 50.0,
    },
    2: {
        "name": "TurboWash",
        "est_label": "Est: 15 Min",
        "max_s": 900,
        "wash_s": 300,
        "wash_drive_pct": 65.0,
        "wash_pump_pct": 40.0,
        "pump_s": 20,
        "rinse_pump_pct": 100.0,
        "spin_s": 45,
        "spin_drive_pct": 90.0,
        "spin_pump_pct": 65.0,
    },
    3: {
        "name": "DrumClean",
        "est_label": "Est: 5 Min",
        "max_s": 300,
        "wash_s": 90,
        "wash_drive_pct": 45.0,
        "wash_pump_pct": 60.0,
        "pump_s": 15,
        "rinse_pump_pct": 85.0,
        "spin_s": 15,
        "spin_drive_pct": 60.0,
        "spin_pump_pct": 50.0,
    },
}


def start_wash(chosen_cycle):
    cfg = CYCLES.get(chosen_cycle)
    if not cfg:
        return

    capped_s = min(cfg["max_s"], MAX_CYCLE_SECONDS)
    now_ms = time.ticks_ms()
    deadline_ms = time.ticks_add(now_ms, capped_s * 1000)
    stopped = False

    try:
        while time.ticks_diff(deadline_ms, time.ticks_ms()) > 0:
            # 1. Wash phase
            set_drive(cfg["wash_drive_pct"])
            set_pump(cfg["wash_pump_pct"])
            if wait_or_stop_with_ui(cfg["wash_s"], deadline_ms, cfg["name"], "Wash"):
                stopped = True
                break

            # 2. Ramp down drive motor
            set_pump(0.0)
            if ramp_drive(cfg["wash_drive_pct"], 0.0, 6.4, deadline_ms, cfg["name"], steps=32):
                stopped = True
                break
            set_drive(0.0)

            if time.ticks_diff(deadline_ms, time.ticks_ms()) <= 0:
                break

            # 3. Water pump / spray phase
            if wait_or_stop_with_ui(cfg["pump_s"], deadline_ms, cfg["name"], "Spray"):
                stopped = True
                break
            set_pump(cfg["rinse_pump_pct"])
            if wait_or_stop_with_ui(cfg["pump_s"], deadline_ms, cfg["name"], "Pump"):
                stopped = True
                break
            set_pump(0.0)

            if time.ticks_diff(deadline_ms, time.ticks_ms()) <= 0:
                break

            # 4. Spin & drain pump phase
            set_drive(cfg["spin_drive_pct"])
            set_pump(cfg["spin_pump_pct"])
            if wait_or_stop_with_ui(cfg["spin_s"], deadline_ms, cfg["name"], "Spin"):
                stopped = True
                break

            # 5. Ramp down after spin
            set_pump(0.0)
            if ramp_drive(cfg["spin_drive_pct"], 0.0, 4.0, deadline_ms, cfg["name"], steps=20):
                stopped = True
                break
            stop_all_motors()

    finally:
        stop_all_motors()

    show_status("Cycle Stopped" if stopped else "Cycle Complete", cfg["name"])
    time.sleep_ms(1200)


def read_averaged_adc(samples=8):
    total = 0
    for _ in range(samples):
        total += dial.read_u16()
        time.sleep_ms(2)
    return total // samples


def read_cycle_with_hysteresis(current_cycle):
    val = read_averaged_adc(8)
    low_th = 21845
    high_th = 43690
    band = 1500

    if current_cycle == 1:
        if val > high_th + band:
            return 3
        if val > low_th + band:
            return 2
        return 1
    elif current_cycle == 2:
        if val < low_th - band:
            return 1
        if val > high_th + band:
            return 3
        return 2
    elif current_cycle == 3:
        if val < low_th - band:
            return 1
        if val < high_th - band:
            return 2
        return 3
    else:
        if val < low_th:
            return 1
        elif val < high_th:
            return 2
        return 3


stop_all_motors()
current_cycle = None
last_shown = None

while True:
    current_cycle = read_cycle_with_hysteresis(current_cycle)

    if current_cycle != last_shown:
        last_shown = current_cycle
        cfg = CYCLES[current_cycle]
        show_status(cfg["name"], cfg["est_label"])

    if start_btn.value() == 1:
        time.sleep_ms(50)
        if start_btn.value() == 1:
            start_wash(current_cycle)
            last_shown = None

    time.sleep_ms(80)
