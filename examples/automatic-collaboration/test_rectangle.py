import unittest

from rectangle import rectangle_area


class RectangleTests(unittest.TestCase):
    def test_nonzero_sides(self):
        self.assertEqual(rectangle_area(3, 4), 12)

    def test_zero_width(self):
        self.assertEqual(rectangle_area(0, 4), 0)


if __name__ == "__main__":
    unittest.main()
