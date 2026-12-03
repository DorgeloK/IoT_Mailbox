#!/usr/bin/env python3
"""Mail detector (standalone): prints "MAIL DETECTED" when mail arrives in the mailbox.

Mail arrives when BOTH things happen, in this order:
  1. the PIR sees motion for at least MOTION_CONFIRM_S seconds (a hand pushing the mail in)
  2. after the motion stops, the sunlight sensor reading has DROPPED, because the paper now covers it

Once mail is detected it stays "present" (no repeated messages) until the button is pressed.

Wiring (GrovePi):  PIR on D7 | button on D2 | Si1145 sunlight sensor on an I2C port (address 0x60)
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
LIGHT_ADDR = 0x60 # I2C address of the sunlight sensor

SIMULATE = os.environ.get("MAILBOX_SIMULATE", "") == "1"

WARMUP_S = 3 if SIMULATE else 60 # the PIR needs about 60 s after power-on to settle
MOTION_CONFIRM_S = 1.0 # motion must last this long to count (1 s, as you suggested)
SETTLE_S = 3.0 # after the motion stops, wait this long so your hand is gone before measuring the light
MAIL_DROP = 10 # mail = infrared reading at least this far BELOW the empty-box baseline
SAMPLES = 10 # readings averaged per check (one reading is too noisy)
BASELINE_OVERRIDE = None # set a number (like 280) to skip measuring the empty box at start-up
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
        import grovepi # imported here so a laptop can still run the simulation
        import smbus
        self.grovepi = grovepi
        self.bus = smbus.SMBus(1) # I2C bus 1
        grovepi.pinMode(PIR_PORT, "INPUT")
        grovepi.pinMode(BUTTON_PORT, "INPUT")
        self.light_ready = False # the sensor is set up on first use (and again after an error)

    def _setup_light(self):
        b = self.bus
        part = b.read_byte_data(LIGHT_ADDR, 0x00) # chip ID, should be 0x45
        if part not in (0x45, 0x46, 0x47):
            raise IOError("unexpected light sensor ID %s" % hex(part))
        b.write_byte_data(LIGHT_ADDR, 0x18, 0x01) # reset the chip
        time.sleep(0.02)
        b.write_byte_data(LIGHT_ADDR, 0x07, 0x17) # unlock key from the datasheet
        time.sleep(0.02)
        b.write_byte_data(LIGHT_ADDR, 0x17, 0x30) # measure visible + infrared
        b.write_byte_data(LIGHT_ADDR, 0x18, 0xA1) # store that choice in the chip
        time.sleep(0.02)
        self.light_ready = True

    def pir(self):
        return self.grovepi.digitalRead(PIR_PORT) # 1 = motion

    def button(self):
        return self.grovepi.digitalRead(BUTTON_PORT) # 1 = pressed

    def ir(self):
        try:
            if not self.light_ready:
                self._setup_light()
            self.bus.write_byte_data(LIGHT_ADDR, 0x18, 0x06) # take one measurement
            time.sleep(0.1) # wait for it
            return self.bus.read_word_data(LIGHT_ADDR, 0x24) # infrared result
        except OSError:
            self.light_ready = False # set the chip up again next time
            raise


class SimHardware(object):
    """Fake sensors that follow a script, to test the logic without a Pi."""

    def __init__(self):
        self.t0 = time.time()
        log("[sim] twitch 4s | hand + mail 6-9s | paper out 20s | motion with mail waiting 15-17s | button 22s | second mail 28-30s")

    def _t(self):
        return time.time() - self.t0

    def pir(self):
        t = self._t()
        return 1 if (4.0 <= t < 4.4) or (6 <= t < 9) or (15 <= t < 17) or (28 <= t < 30) else 0

    def button(self):
        return 1 if 22 <= self._t() < 22.4 else 0

    def ir(self):
        t = self._t()
        if 6 <= t < 9 or 28 <= t < 30:
            base = 300 # a hand near the sensor reflects extra infrared
        elif 9 <= t < 20 or 30 <= t:
            base = 260 # paper covers the sensor
        else:
            base = 280 # empty box
        return base + random.randint(-2, 2)


def try_call(fn, *args):
    """Call a hardware function, retrying 3 times on I2C trouble. Returns (ok, value)."""
    for _ in range(3):
        try:
            return True, fn(*args)
        except OSError:
            time.sleep(0.05)
    return False, None


def average_ir(hw, n):
    """Average n infrared readings. Returns None if too many of them failed."""
    values = []
    for _ in range(n):
        ok, v = try_call(hw.ir)
        if ok:
            values.append(v)
    if len(values) < max(1, n // 2):
        return None
    return sum(values) / float(len(values))


# ------------------------------------------------------------ main program
def main():
    signal.signal(signal.SIGINT, stop) # use our own Ctrl+C handler
    hw = SimHardware() if SIMULATE else RealHardware()
    log("started" + (" (simulation)" if SIMULATE else ""))
    log("PIR warming up for %d s. Keep the box EMPTY." % WARMUP_S)

    while running and time.time() - START < WARMUP_S: # wait, but stay ready for Ctrl+C
        time.sleep(0.1)

    # the empty-box light level that every later reading is compared with
    baseline = BASELINE_OVERRIDE if BASELINE_OVERRIDE is not None else average_ir(hw, 20)
    if baseline is None:
        log("cannot read the sunlight sensor. Check the cable, then run again.")
        return
    log("baseline (empty box) IR = %.1f" % baseline)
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

        # ---- step 1: motion must last at least MOTION_CONFIRM_S
        if ok_pir:
            if pir == 1:
                if pir_since is None:
                    pir_since = now # motion just started
                if not motion_confirmed and now - pir_since >= MOTION_CONFIRM_S:
                    motion_confirmed = True
                    log("motion confirmed (lasted %.1f s)" % MOTION_CONFIRM_S)
                if motion_confirmed:
                    last_motion = now # keep updating while the motion goes on
            else:
                pir_since = None # a short twitch ends here and never counts

            # ---- step 2: motion has stopped and the hand is gone, so look at the light
            if motion_confirmed and pir == 0 and now - last_motion >= SETTLE_S:
                motion_confirmed = False
                if mail:
                    log("motion, but mail is already waiting (press the button to reset)")
                else:
                    avg = average_ir(hw, SAMPLES)
                    if avg is None:
                        log("could not read the sunlight sensor, check skipped")
                    else:
                        drop = baseline - avg
                        log("light check: IR %.1f, baseline %.1f, drop %.1f" % (avg, baseline, drop))
                        if drop >= MAIL_DROP:
                            mail = True
                            log("*** MAIL DETECTED ***")
                        else:
                            log("no mail (the light did not drop enough)")

        # ---- button: mail collected -> clear the state and re-measure the empty box
        if ok_btn:
            if btn == 1 and button_prev == 0: # a NEW press, not a held button
                mail = False
                log("BUTTON: mail state cleared")
                if BASELINE_OVERRIDE is None:
                    time.sleep(1.0) # time to take your hand away
                    new_base = average_ir(hw, 20)
                    if new_base is None:
                        log("could not re-measure the empty box, keeping the old baseline")
                    else:
                        baseline = new_base
                        log("new baseline IR = %.1f" % baseline)
            button_prev = btn

        time.sleep(LOOP_S)

    log("stopped")


if __name__ == "__main__":
    main()
