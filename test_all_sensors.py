import time
import grovepi
import seeed_si114x

# Hardware configuration
MOTION_PIN = 7
BUTTON_PIN = 2

# Use hardware I2C for GrovePi if supported
if hasattr(grovepi, "set_bus"):
    grovepi.set_bus("RPI_1")

# Configure digital inputs
grovepi.pinMode(MOTION_PIN, "INPUT")
time.sleep(0.1)

grovepi.pinMode(BUTTON_PIN, "INPUT")
time.sleep(0.1)

# Initialize sunlight sensor
sunlight = seeed_si114x.grove_si114x()
time.sleep(1)

print("Smart Mailbox - Combined Sensor Test")
print("Press Ctrl+C to stop")
print("------------------------------------")

try:
    while True:

        # 1. Read motion sensor
        motion = grovepi.digitalRead(MOTION_PIN)
        time.sleep(0.1)

        # 2. Read button
        button = grovepi.digitalRead(BUTTON_PIN)
        time.sleep(0.1)

        # 3. Read visible light
        light = sunlight.ReadVisible

        if motion not in (0, 1):
            raise ValueError("Invalid motion reading")

        if button not in (0, 1):
            raise ValueError("Invalid button reading")

        # Display all sensor values
        print(
            f"Motion: {motion} | "
            f"Button: {button} | "
            f"Light: {light}",
            flush=True
        )

        # Delay before next measurement
        time.sleep(0.3)

except KeyboardInterrupt:
    print("\nSensor test stopped.")

except (OSError, ValueError) as error:
    print(f"\nSensor communication error: {error}")
