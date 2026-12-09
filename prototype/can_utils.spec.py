import can_utils
import numpy as np

### Tests for border_rectangle
def test_border_hyperrectangle():
    # (h1), (h2), expected

    test_cases = [
        (((0, 0), (2, 2)), ((3, 3), (5, 5)), False),
        (((0, 0), (2, 2)), ((2, 3), (4, 5)), False),
        (((0, 3), (2, 5)), ((2, 0), (4, 2)), False),
        (((0, 0), (2, 2)), ((2, 1), (4, 3)), True),
        (((0, 0), (2, 2)), ((2, 0), (4, 2)), True),
        (((0, 1), (2, 3)), ((2, 0), (4, 4)), True),
        (((0, 1), (2, 3)), ((2, 0), (4, 2)), True),
        (((0, 0), (2, 2)), ((2, 2), (4, 4)), True),
        (((0,0,0),(2,2,2)), ((2,2,0), (4,4,2)), True),
        (((0,0,0),(2,2,2)), ((2,1,0), (4,3,2)), True),
        (((0,0,0),(2,2,2)), ((2,2,1), (4,4,3)), True),
        (((0,0,0),(2,2,2)), ((2,3,0), (4,5,2)), False),
    ]

    success = True

    for test_case in test_cases:
        h1_t, h2_t, expected = test_case
        h1 = (np.array(h1_t[0]), np.array(h1_t[1]))
        h2 = (np.array(h2_t[0]), np.array(h2_t[1]))

        if not expected == can_utils.border_hyperrectangle(h1, h2):
            success = False
            print(f"  expected border_hyperrectangle({h1}, {h2}) to be {expected} but got {not expected}")

    return success

print("test_border_hyperrectangle...")
if test_border_hyperrectangle():
    print("  Success!")
else:
    print("  Failed!")