"""Tests for Alliance Shop template discovery and lookup."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from wosutil.app.alliance_shop import (
    alliance_shop_template_path,
    ensure_alliance_shop_templates,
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
        """Unknown PNG files come after known ones with four choices and the all default."""
        self.assertEqual(
            list_alliance_shop_templates(self.temp_dir),
            [
                {"name": "alpha.png", "label": "alpha", "options": ["all", "gt40", "gt70", "none"], "default": "all"},
                {"name": "zeta.png", "label": "zeta", "options": ["all", "gt40", "gt70", "none"], "default": "all"},
            ],
        )
        self.assertEqual(list_alliance_shop_templates(os.path.join(self.temp_dir, "missing")), [])

    def test_orders_templates_and_exposes_their_options_and_defaults(self):
        """Known templates follow the UI order with their simple options and defaults."""
        names = [
            "shield_2h.png",
            "chief_rename_card.png",
            "speedup_training_1h.png",
            "recall_march.png",
            "tp_random.png",
            "vip_10.png",
            "pet_food.png",
            "pet_chest.png",
            "mythic_shard.png",
            "fragment_pack.png",
            "transfer_pass.png",
            "speedup_research_5m.png",
        ]
        folder = os.path.join(self.temp_dir, "ordered")
        os.makedirs(folder)
        for name in names:
            with open(os.path.join(folder, name), "wb") as file:
                file.write(b"png")

        templates = list_alliance_shop_templates(folder)

        self.assertEqual(
            [template["name"] for template in templates],
            [
                "transfer_pass.png",
                "fragment_pack.png",
                "mythic_shard.png",
                "pet_chest.png",
                "pet_food.png",
                "vip_10.png",
                "tp_random.png",
                "speedup_research_5m.png",
                "speedup_training_1h.png",
                "recall_march.png",
                "chief_rename_card.png",
                "shield_2h.png",
            ],
        )
        by_name = {template["name"]: template for template in templates}
        self.assertEqual(by_name["pet_food.png"]["options"], ["all", "none"])
        self.assertEqual(by_name["pet_food.png"]["default"], "none")
        self.assertEqual(by_name["pet_chest.png"]["default"], "all")
        self.assertEqual(by_name["speedup_training_1h.png"]["options"], ["all", "gt40", "gt70", "none"])
        self.assertEqual(by_name["speedup_training_1h.png"]["default"], "gt70")
        self.assertEqual(by_name["speedup_research_5m.png"]["default"], "gt70")
        self.assertEqual(by_name["recall_march.png"]["options"], ["all", "gt40", "gt70", "none"])
        self.assertEqual(by_name["recall_march.png"]["default"], "gt70")
        self.assertEqual(by_name["shield_2h.png"]["default"], "none")

    def test_seeds_bundled_templates_into_writable_folder_without_overwriting(self):
        """Packaged defaults are copied only when missing; existing user files win."""
        bundled = os.path.join(self.temp_dir, "bundled")
        target = os.path.join(self.temp_dir, "writable")
        os.makedirs(bundled)
        os.makedirs(target)
        for name, data in [("new.png", b"bundled-new"), ("custom.png", b"bundled-default")]:
            with open(os.path.join(bundled, name), "wb") as file:
                file.write(data)
        with open(os.path.join(bundled, "ignore.txt"), "wb") as file:
            file.write(b"text")
        with open(os.path.join(target, "custom.png"), "wb") as file:
            file.write(b"user-renamed-content")

        with (
            patch("wosutil.app.alliance_shop.ALLIANCE_SHOP_BUNDLED_TEMPLATES_DIR", bundled),
            patch("wosutil.app.alliance_shop.ALLIANCE_SHOP_TEMPLATES_DIR", target),
        ):
            self.assertEqual(ensure_alliance_shop_templates(), 1)
            self.assertEqual(ensure_alliance_shop_templates(), 0)

        self.assertEqual(sorted(os.listdir(target)), ["custom.png", "new.png"])
        with open(os.path.join(target, "custom.png"), "rb") as file:
            self.assertEqual(file.read(), b"user-renamed-content")
        with open(os.path.join(target, "new.png"), "rb") as file:
            self.assertEqual(file.read(), b"bundled-new")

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
