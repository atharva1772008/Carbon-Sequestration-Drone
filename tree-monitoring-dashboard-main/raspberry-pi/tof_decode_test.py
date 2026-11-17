
import serial

PORT = "/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0"
BAUD = 921600

ser = serial.Serial(PORT, BAUD, timeout=2)

print("Reading decoded SEN0648 frames...\n")

try:
    count = 0

    while count < 10:
        first = ser.read(1)

        if first != b"\x57":
            continue

        second = ser.read(1)

        if second != b"\x00":
            continue

        remaining = ser.read(14)

        if len(remaining) != 14:
            continue

        frame = b"\x57\x00" + remaining

        checksum = sum(frame[:15]) & 0xFF

        if checksum != frame[15]:
            print("Invalid checksum")
            continue

        raw_distance = int.from_bytes(
            frame[8:11], "little"
        )

        distance_m = raw_distance / 1000.0

        status = frame[11]

        signal = int.from_bytes(
            frame[12:14], "little"
        )

        precision = frame[14]

        print(
            f"Distance: {distance_m:.3f} m | "
            f"Status: {status} | "
            f"Signal: {signal} | "
            f"Precision: {precision}"
        )

        count += 1

except KeyboardInterrupt:
    print("\nStopped.")

finally:
    if ser.is_open:
        ser.close()
