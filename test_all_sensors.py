import time
import grovepi
import seeed_si114x

# Hardware pins
MOTION_PIN = 7
BUTTON_PIN = 2

# Configure GrovePi inputs
grovepi.pinMode(MOTION_PIN, "INPUT")
time.sleep(0.1)

grovepi.pinMode(BUTTON_PIN, "INPUT")
time.sleep(0.1)

# Initialize sunlight sensor
sunlight = seeed_si114x.grove_si114x()
time.sleep(1)

print("Combined Mailbox Sensor Test")
print("Press Ctrl+C to stop")

try:
    while True:
        try:
            # Read motion
            motion = grovepi.digitalRead(MOTION_PIN)
            time.sleep(0.2)

            # Read button
            button = grovepi.digitalRead(BUTTON_PIN)
            time.sleep(0.2)

            # Read sunlight
            light = sunlight.ReadVisible
            time.sleep(0.2)

            # Validate digital readings
            if motion not in (0, 1) or button not in (0, 1):
                raise ValueError("Invalid digital reading")

            print(
                f"Motion: {motion} | "
                f"Button: {button} | "
                f"Light: {light}",
                flush=True
            )

            time.sleep(0.2)

        except (OSError, ValueError) as error:
            print(f"Sensor error: {error}")
            time.sleep(2)

except KeyboardInterrupt:
    print("\nProgram stopped.")
