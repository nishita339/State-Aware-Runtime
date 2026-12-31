"""Your first VeriSense AI feature. Edit here, then run 'python my_first_check.py'.

Temperature is in degrees Celsius, humidity in percent.
The checks receive the source input and a candidate output, not any fault label.
"""


def sensor_ok(temperature: int, humidity: int, reported: int) -> bool:
    """Example: temperature 27 and humidity 94 require alert code 2."""
    if type(reported) is not int or reported not in (0, 1, 2, 3):
        return False

    # Test the meaning of each flag independently.
    heat_flag = reported in (1, 3)
    humid_flag = reported in (2, 3)
    return (heat_flag == (temperature > 35)
            and humid_flag == (humidity >= 80))


if __name__ == "__main__":
    examples = [
        (27, 94, 3, False), (27, 94, 2, True),
        (35, 79, 0, True), (35, 80, 2, True),
        (36, 79, 1, True), (36, 80, 3, True),
        (36, 80, 2, False), (36, 80, 4, False),
    ]
    failed = 0
    for t, h, code, wanted in examples:
        result = sensor_ok(t, h, code)
        passed = result is wanted
        print("PASS" if passed else "FAIL", f"{t} C, {h}% humidity, code {code}",
              f"-> allow={result}, expected={wanted}")
        failed += int(not passed)
    print(f"{len(examples)-failed}/{len(examples)} examples passed")
    raise SystemExit(1 if failed else 0)
