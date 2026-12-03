import time
import SI1145
import grovepi

def check_light():
    sensor = SI1145.SI1145()
    vis = sensor.readVisible()
    IR = sensor.readIR()
    UV = sensor.readUV()
    uvIndex = UV / 100.0
    print('Vis:            ' + str(vis))
    print('IR:             ' + str(IR))
    print('UV:             ' + str(UV))

def main():
    while True:
        print("\nTEST 1: Sunlight before GrovePi")
        check_light()
        
        print("\nTEST 2: Import GrovePi")
        import grovepi
        time.sleep(1)
        check_light()
        
        print("\nTEST 3: Configure motion sensor")
        grovepi.pinMode(7, "INPUT")
        time.sleep(1)
        check_light()
        
        print("\nTEST 4: Configure button")
        grovepi.pinMode(2, "INPUT")
        time.sleep(1)
        check_light()
        
        print("\nTEST 5: Read motion")
        print(grovepi.digitalRead(7))
        time.sleep(1)
        check_light()
        
        print("\nTEST 6: Read button")
        print(grovepi.digitalRead(2))
        time.sleep(1)
        check_light()
        
        print("\nALL TESTS PASSED")

main()
