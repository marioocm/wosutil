"""Tests for Alliance Shop template discovery and lookup."""

import os
import shutil
import tempfile
import unittest

from wosutil.app.alliance_shop import (
    alliance_shop_template_path,
    list_alliance_shop_templates,
    read_alliance_shop_template,
)


class AllianceShopTemplateFilesTests(unittest.TestCase):
    """Listing, reading and validating Alliance Shop template filenames."""

    def setUp(self):
        """Create a temporary templates folder with PNG and non-PNG files."""
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, True)
        for name, data in [
            ("zeta.png", b"zeta"),
            ("alpha.png", b"alpha"),
            ("ignored.txt", b"text"),
        ]:
            with open(os.path.join(self.temp_dir, name), "wb") as file:
                file.write(data)
        os.makedirs(os.path.join(self.temp_dir, "folder.png"))

    def test_lists_png_templates_sorted_without_directories(self):
        """Only PNG files are listed, sorted case-insensitively, with stem labels."""
        self.assertEqual(
            list_alliance_shop_templates(self.temp_dir),
            [{"name": "alpha.png", "label": "alpha"}, {"name": "zeta.png", "label": "zeta"}],
        )
        self.assertEqual(list_alliance_shop_templates(os.path.join(self.temp_dir, "missing")), [])

    def test_reads_only_plain_png_filenames_inside_the_folder(self):
        """Valid filenames resolve, while missing files and path traversal are rejected."""
        self.assertEqual(read_alliance_shop_template("alpha.png", self.temp_dir), b"alpha")
        self.assertIsNone(read_alliance_shop_template("missing.png", self.temp_dir))
        self.assertIsNone(read_alliance_shop_template("../alpha.png", self.temp_dir))
        self.assertIsNone(read_alliance_shop_template("..\\alpha.png", self.temp_dir))
        self.assertIsNone(read_alliance_shop_template("folder.png", self.temp_dir))
        self.assertIsNone(read_alliance_shop_template("ignored.txt", self.temp_dir))
        self.assertIsNone(read_alliance_shop_template("alpha.png", os.path.join(self.temp_dir, "missing")))
        self.assertIsNone(alliance_shop_template_path("/alpha.png", self.temp_dir))


if __name__ == "__main__":
    unittest.main()
