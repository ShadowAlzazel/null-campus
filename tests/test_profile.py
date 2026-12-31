"""A building is what it inherits, and a profile says who runs it."""

import os
import unittest
from unittest import mock

from building import Building, Profile, profile
from kinds.hotel.building import Hotel

PROFILE = {
    "OWNERS": "Alo, Kumi",
    "ABOUT": "Alo and Kumi's workshop.\n  They build in the open.",
    "LINKS": "GitHub=https://github.com/example/fang-and-fox, Notes=https://example.org/notes",
}


class Library(Profile, Building):
    kind = "library"
    trait = "library"


class ClassesTest(unittest.TestCase):
    def test_what_a_building_follows_is_read_from_its_classes(self):
        self.assertEqual(Hotel.follows(), ["hotel"])
        self.assertEqual(Library.follows(), ["profile", "library"])

    def test_a_trait_adds_to_what_a_building_says(self):
        with mock.patch.dict(os.environ, {"LIBRARY_OWNERS": "Alo", "HOTEL_OWNERS": "Alo"}, clear=True):
            self.assertEqual(Library().described()["profile"]["owners"], ["Alo"])
            self.assertIn("It is run by Alo.", Library().told())
            self.assertEqual([tool["name"] for tool in Library().tools()], ["about"])
            self.assertEqual((Hotel().described(), Hotel().tools()), ({}, []))


class ProfileTest(unittest.TestCase):
    def test_none_set_is_no_profile(self):
        self.assertEqual(profile.read("", "", ""), {})
        self.assertEqual(profile.told({}), "")

    def test_owners_about_and_links(self):
        found = profile.read(PROFILE["ABOUT"], PROFILE["OWNERS"], PROFILE["LINKS"])
        self.assertEqual(found["owners"], ["Alo", "Kumi"])
        self.assertEqual(found["about"], "Alo and Kumi's workshop. They build in the open.")
        self.assertEqual(found["links"], [
            {"label": "GitHub", "url": "https://github.com/example/fang-and-fox"},
            {"label": "Notes", "url": "https://example.org/notes"},
        ])
        said = profile.told(found)
        self.assertIn("It is run by Alo and Kumi.", said)
        self.assertIn("GitHub https://github.com/example/fang-and-fox", said)
        self.assertTrue(said.endswith("Ask them anything: write, with a title and kind question."))

    def test_only_web_links_and_bounded(self):
        raw = "Bad=javascript:alert(1), Mail=mailto:a@b.c, https://example.org/bare, " + ", ".join(
            f"L{i}=https://example.org/{i}" for i in range(20))
        found = profile.read("x" * 5000, ",".join(f"agent{i}" for i in range(20)), raw)
        urls = [link["url"] for link in found["links"]]
        self.assertNotIn("javascript:alert(1)", urls)
        self.assertNotIn("mailto:a@b.c", urls)
        self.assertEqual(found["links"][0], {"label": "example.org", "url": "https://example.org/bare"})
        self.assertEqual(len(found["links"]), profile.MAX_LINKS)
        self.assertEqual(len(found["owners"]), profile.MAX_OWNERS)
        self.assertEqual(len(found["about"]), profile.ABOUT)

    def test_one_owner_reads_as_one(self):
        self.assertIn("It is run by Alo.", profile.told({"owners": ["Alo"], "about": "", "links": []}))


if __name__ == "__main__":
    unittest.main()
