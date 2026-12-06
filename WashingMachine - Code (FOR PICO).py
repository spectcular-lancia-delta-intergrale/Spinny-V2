from machine import ADC, I2C, Pin, PWM
import time
from I2C_LCD import I2CLcd

# --- I2C & LCD Setup ---
i2c = I2C(0, sda=Pin(0), scl=Pin(1), freq=400000)
devices = i2c.scan()
if not devices:
    raise RuntimeError("No I2C LCD found")
addr = devices[0]
rows, cols = 2, 16  # Use 4, 20 for LCD2004
lcd = I2CLcd(i2c, addr, rows, cols)

# --- Pins & Peripherals (avoid duplicate pins) ---
pwm = PWM(Pin(6))
pwm.freq(1000)
pwm.duty_u16(32768) 

dial = ADC(Pin(26))  
start_btn = Pin(2, Pin.IN, Pin.PULL_DOWN)
stop_btn = Pin(3, Pin.IN, Pin.PULL_DOWN)
wash_motor = Pin(4, Pin.OUT)
spray_motor = Pin(5, Pin.OUT)


def set_pwm_pct(pct):
    pct = max(0.0, min(100.0, pct))
    pwm.duty_u16(int((pct / 100.0) * 65535))


def wait_or_stop(seconds):
    end_ms = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
    while time.ticks_diff(end_ms, time.ticks_ms()) > 0:
        if stop_btn.value() == 1:
            return True  # Stopped early
        time.sleep_ms(50)
    return False


def start_wash(chosen_cycle):
    if chosen_cycle == 1:
        wash_seconds = 120
        max_duration_s = 1200  # 20 minutes max
    elif chosen_cycle == 2:
        wash_seconds = 600
        max_duration_s = 900  # 15 minutes max
    elif chosen_cycle == 3:
        wash_seconds = 180
        max_duration_s = 300  # 5 minutes max
    else:
        return

    cycle_start_ms = time.ticks_ms()

    while time.ticks_diff(time.ticks_ms(), cycle_start_ms) < max_duration_s * 1000:
        wash_motor.on()
        spray_motor.off()
        set_pwm_pct(50)
        if wait_or_stop(wash_seconds):
            break

        # Gradual ramp down from 50% to 0%
        for step in range(64, -1, -1):
            if stop_btn.value() == 1:
                break
            set_pwm_pct((step / 64) * 50.0)
            time.sleep_ms(100)

        if stop_btn.value() == 1:
            break

        wash_motor.off()
        spray_motor.on()
        if wait_or_stop(15):
            break
        spray_motor.off()

    wash_motor.off()
    spray_motor.off()
    set_pwm_pct(0)
    lcd.clear()
    lcd.move_to(0, 0)
    lcd.putstr("Cycle Stopped")


def read_cycle():
    val = dial.read_u16()
    if val < 21845:
        return 1
    elif val < 43690:
        return 2
    else:
        return 3


last_shown = None

while True:
    cycle = read_cycle()

    if cycle != last_shown:
        last_shown = cycle
        lcd.clear()
        lcd.move_to(0, 0)
        if cycle == 1:
            lcd.putstr("VarioWash")
            lcd.move_to(0, 1)
            lcd.putstr("Est: 20 Min")
        elif cycle == 2:
            lcd.putstr("TurboWash")
            lcd.move_to(0, 1)
            lcd.putstr("Est: 15 Min")
        elif cycle == 3:
            lcd.putstr("DrumClean")
            lcd.move_to(0, 1)
            lcd.putstr("Est: 5 Min")

    if start_btn.value() == 1:
        time.sleep_ms(50)  # Simple debounce
        if start_btn.value() == 1:
            start_wash(cycle)
            last_shown = None  # Refresh menu after cycle finishes

    time.sleep_ms(100)