import unittest

from ui import format_description


class DescriptionFormattingTests(unittest.TestCase):
    def test_description_line_breaks_are_preserved_for_markdown(self):
        self.assertEqual(
            format_description("Primeira linha\r\nSegunda linha\nTerceira"),
            "Primeira linha  \nSegunda linha  \nTerceira",
        )


if __name__ == "__main__":
    unittest.main()
