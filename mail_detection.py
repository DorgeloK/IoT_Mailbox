#!/usr/bin/env python3
"""Mail detector (standalone): the MOTION sensor decides, the LIGHT sensor is reported alongside.

How it works:
  1. The PIR sees motion for at least MOTION_CONFIRM_S seconds (a hand pushing mail in)
        -> "*** MAIL DETECTED ***" (this is the decision, it does not wait for the light sensor)
  2. After the motion stops and the hand is gone, it measures the sunlight sensor (visible + infrared) and
     REPORTS how much the light changed compared with the empty box, and whether the light "agrees".
Mail stays "present" (no repeated messages) until the button is pressed. The button also re-measures the empty box.

Options (set them in the terminal in front of the command, no file edits needed):
  REQUIRE_LIGHT=1      also require the light to drop before mail is declared (use this once the light works)
  LIGHT_CHANNEL=visible   judge the light on the visible channel instead of infrared ("ir" is the default)
  MAIL_DROP=40         how far the light must drop (default 10; visible values are usually much bigger)
  ILLUMINATION_LED=1   keep the LED on D4 lit while running, to light up the box for the sunlight sensor
Example:  REQUIRE_LIGHT=1 LIGHT_CHANNEL=visible MAIL_DROP=40 python3 mail_detector.py

Wiring (GrovePi):  PIR on D7 | button on D2 | Si1145 sunlight sensor on an I2C port | (optional LED on D4)
The sunlight sensor is read with your SI1145 library, the same way your diagnostic-test.py does it, so
SI1145.py (and the I2C.py it uses, with your changes) must be in the SAME folder as this file.
Run on the Pi:     python3 mail_detector.py        (Ctrl+C once to stop, then wait a second)
Test on a laptop:  MAILBOX_SIMULATE=1 python3 mail_detector.py
Do not run it at the same time as another program that uses the GrovePi (like mqttthing.py).
"""

import os
import time
import random
import signal

# ------------------------------------------------------------ settings
PIR_PORT = 7 # D7
BUTTON_PORT = 2 # D2
LED_PORT = 4 # D4, only used with ILLUMINATION_LED=1

SIMULATE = os.environ.get("MAILBOX_SIMULATE", "") == "1"
REQUIRE_LIGHT = os.environ.get("REQUIRE_LIGHT", "") == "1" # False = motion alone decides
ILLUMINATION_LED = os.environ.get("ILLUMINATION_LED", "") == "1"
LIGHT_CHANNEL = os.environ.get("LIGHT_CHANNEL", "ir") # "ir" or "visible": which channel judges "the light dropped"
MAIL_DROP = float(os.environ.get("MAIL_DROP", "10")) # the light must drop at least this far below the empty-box level

WARMUP_S = 3 if SIMULATE else 60 # the PIR needs about 60 s after power-on to settle
MOTION_CONFIRM_S = 1.0 # motion must last this long to count (1 s, as you suggested)
SETTLE_S = 3.0 # after the motion stops, wait this long so your hand is gone before measuring the light
SAMPLES = 10 # readings averaged per light check (one reading is too noisy)
LOOP_S = 0.1 # the main loop runs 10 times per second

START = time.time()
running = True # becomes False when Ctrl+C is pressed


def log(msg):
    # print a message with the seconds since the program started
    print("[%6.1fs] %s" % (time.time() - START, msg), flush=True)


def stop(signum, frame):
    # Ctrl+C only ASKS the loop to stop. It never cuts an I2C transfer in half
    # (that is what can leave the bus stuck).
    global running
    running = False


# ------------------------------------------------------------ hardware
class RealHardware(object):
    def __init__(self):
        # Same order as your diagnostic-test.py: the SI1145 library first, then GrovePi.
        # Imported here so a laptop can still run the simulation without these libraries.
        import SI1145
        import grovepi
        self.SI1145 = SI1145
        self.grovepi = grovepi
        self.sensor = SI1145.SI1145() # create the sunlight sensor BEFORE the pins are configured, like TEST 1 in your diagnostic
        grovepi.pinMode(PIR_PORT, "INPUT")
        grovepi.pinMode(BUTTON_PORT, "INPUT")
        if ILLUMINATION_LED:
            grovepi.pinMode(LED_PORT, "OUTPUT")
            grovepi.digitalWrite(LED_PORT, 1) # light up the box
            time.sleep(0.5) # let the sensor see the light before the first measurement

    def pir(self):
        return self.grovepi.digitalRead(PIR_PORT) # 1 = motion

    def button(self):
        return self.grovepi.digitalRead(BUTTON_PORT) # 1 = pressed

    def light(self):
        """One reading of (visible, infrared)."""
        try:
            if self.sensor is None:
                self.sensor = self.SI1145.SI1145() # set the sensor up again after an error
            return self.sensor.readVisible(), self.sensor.readIR()
        except OSError:
            self.sensor = None # forces a fresh setup on the next try
            raise

    def close(self):
        if ILLUMINATION_LED:
            self.grovepi.digitalWrite(LED_PORT, 0) # switch the box light off again


class SimHardware(object):
    """Fake sensors that follow a script, to test the logic without a Pi."""

    def __init__(self):
        self.t0 = time.time()
        log("[sim] twitch 4s | mail + paper 6-9s (light drops) | motion with mail waiting 15-17s | button 22s | "
            "second mail 28-30s (light does NOT drop)")

    def _t(self):
        return time.time() - self.t0

    def pir(self):
        t = self._t()
        return 1 if (4.0 <= t < 4.4) or (6 <= t < 9) or (15 <= t < 17) or (28 <= t < 30) else 0

    def button(self):
        return 1 if 22 <= self._t() < 22.4 else 0

    def light(self):
        t = self._t()
        if 6 <= t < 9 or 28 <= t < 30:
            vis, ir = 300, 310 # a hand near the sensor reflects extra light
        elif 9 <= t < 20:
            vis, ir = 255, 260 # paper covers the sensor: darker
        elif 30 <= t:
            vis, ir = 273, 283 # thin paper that does not block the light: slightly BRIGHTER
        else:
            vis, ir = 270, 280 # empty box
        return vis + random.randint(-2, 2), ir + random.randint(-2, 2)

    def close(self):
        pass


def try_call(fn, *args):
    """Call a hardware function, retrying 3 times on I2C trouble. Returns (ok, value)."""
    for _ in range(3):
        try:
            return True, fn(*args)
        except OSError:
            time.sleep(0.05)
    return False, None


def average_light(hw, n):
    """Average n readings. Returns {"visible": .., "ir": ..}, or None if too many reads failed."""
    vis_values = []
    ir_values = []
    for _ in range(n):
        ok, value = try_call(hw.light)
        if ok:
            vis_values.append(value[0])
            ir_values.append(value[1])
    if len(vis_values) < max(1, n // 2):
        return None
    return {"visible": sum(vis_values) / float(len(vis_values)),
            "ir": sum(ir_values) / float(len(ir_values))}


def report_light(light, baseline):
    """Log both channels compared with the empty box. Returns how far the judged channel DROPPED (positive = darker)."""
    vis_change = light["visible"] - baseline["visible"]
    ir_change = light["ir"] - baseline["ir"]
    log("light report: visible %.1f (%+.1f vs empty)  |  IR %.1f (%+.1f vs empty)"
        % (light["visible"], vis_change, light["ir"], ir_change))
    return -(vis_change if LIGHT_CHANNEL == "visible" else ir_change)


# ------------------------------------------------------------ main program
def main():
    signal.signal(signal.SIGINT, stop) # use our own Ctrl+C handler
    hw = SimHardware() if SIMULATE else RealHardware()
    try:
        run(hw)
    finally:
        try_call(hw.close) # always switch the box light off, even after an error


def run(hw):
    log("started" + (" (simulation)" if SIMULATE else ""))
    if REQUIRE_LIGHT:
        log("mode: motion AND a light drop of %.0f (%s channel) are both needed" % (MAIL_DROP, LIGHT_CHANNEL))
    else:
        log("mode: the MOTION sensor decides; the light is only reported (judged on the %s channel)" % LIGHT_CHANNEL)
    log("PIR warming up for %d s. Keep the box EMPTY." % WARMUP_S)

    while running and time.time() - START < WARMUP_S: # wait, but stay ready for Ctrl+C
        time.sleep(0.1)
    if not running:
        return

    # the empty-box light levels that every later reading is compared with
    baseline = average_light(hw, 20)
    if baseline is None:
        log("cannot read the sunlight sensor. Check the cable, then run again.")
        return
    log("baseline (empty box): visible %.1f, IR %.1f" % (baseline["visible"], baseline["ir"]))
    log("ready: waiting for mail")

    pir_since = None # when the PIR last went HIGH
    motion_confirmed = False # True once motion has lasted MOTION_CONFIRM_S
    last_motion = 0.0 # last time the PIR was HIGH during confirmed motion
    mail = False # True from "mail detected" until the button is pressed
    button_prev = 0 # previous button state, to detect a NEW press
    fails = 0 # consecutive loops where the PIR or button could not be read

    while running:
        now = time.time()
        ok_pir, pir = try_call(hw.pir)
        ok_btn, btn = try_call(hw.button)
        fails = 0 if (ok_pir and ok_btn) else fails + 1
        if fails == 5:
            log("WARNING: the PIR or button cannot be read (I2C trouble?)")

        if ok_pir:
            # ---- step 1: motion must last at least MOTION_CONFIRM_S
            if pir == 1:
                if pir_since is None:
                    pir_since = now # motion just started
                if not motion_confirmed and now - pir_since >= MOTION_CONFIRM_S:
                    motion_confirmed = True
                    log("motion confirmed (lasted %.1f s)" % MOTION_CONFIRM_S)
                    if mail:
                        log("mail is already waiting (press the button to reset)")
                    elif not REQUIRE_LIGHT:
                        mail = True
                        log("*** MAIL DETECTED (by motion) ***")
                if motion_confirmed:
                    last_motion = now # keep updating while the motion goes on
            else:
                pir_since = None # a short twitch ends here and never counts

            # ---- step 2: motion has stopped and the hand is gone, so measure and report the light
            if motion_confirmed and pir == 0 and now - last_motion >= SETTLE_S:
                motion_confirmed = False
                light = average_light(hw, SAMPLES)
                if light is None:
                    log("light report skipped: cannot read the sunlight sensor")
                else:
                    drop = report_light(light, baseline)
                    if drop >= MAIL_DROP:
                        if REQUIRE_LIGHT and not mail:
                            mail = True
                            log("*** MAIL DETECTED (motion + light drop of %.1f) ***" % drop)
                        else:
                            log("light AGREES: the %s channel dropped %.1f (needs %.0f)" % (LIGHT_CHANNEL, drop, MAIL_DROP))
                    else:
                        log("light does NOT confirm: the %s channel changed by %+.1f (a drop of %.0f is needed)%s"
                            % (LIGHT_CHANNEL, -drop, MAIL_DROP, "" if mail else " -> no mail"))

        # ---- button: mail collected -> clear the state and re-measure the empty box
        if ok_btn:
            if btn == 1 and button_prev == 0: # a NEW press, not a held button
                mail = False
                log("BUTTON: mail state cleared")
                time.sleep(1.0) # time to take your hand away
                new_base = average_light(hw, 20)
                if new_base is None:
                    log("could not re-measure the empty box, keeping the old baseline")
                else:
                    baseline = new_base
                    log("new baseline: visible %.1f, IR %.1f" % (baseline["visible"], baseline["ir"]))
            button_prev = btn

        time.sleep(LOOP_S)

    log("stopped")


if __name__ == "__main__":
    main()
