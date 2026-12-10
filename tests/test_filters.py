import unittest

from jobbot.matching.job_filters import (COMPATIBLE, EXPERIENCE_UNKNOWN, INCOMPATIBLE, STRETCH, experience_check,
                          location_allowed, parse_experience, role_allowed)
from jobbot.matching.location_utils import (FOREIGN, PREFERRED_CITY, INDIA, INDIA_CITY, REMOTE_INDIA, UNKNOWN,
                            classify_location, extract_cities, location_score)
from tests.testing_support import make_config

CONFIG = make_config()


class RoleTests(unittest.TestCase):
    def test_target_roles_allowed(self):
        for title in ("DevOps Engineer", "Senior DevOps Engineer", "Site Reliability Engineer",
                      "SRE II", "Platform Engineer", "Cloud Engineer - AWS", "AWS DevOps Engineer",
                      "Infrastructure Engineer", "Kubernetes Engineer"):
            self.assertTrue(role_allowed({"title": title}, CONFIG), title)

    def test_excluded_titles(self):
        for title in ("Java Developer", "Full Stack Developer (DevOps exposure)", "Data Engineer",
                      "Sales Engineer - Cloud", "DevOps Intern", "Engineering Manager, SRE",
                      "Principal Platform Engineer", "Cloud Architect"):
            self.assertFalse(role_allowed({"title": title}, CONFIG), title)

    def test_unrelated_and_empty_titles(self):
        self.assertFalse(role_allowed({"title": "Accounting Analyst"}, CONFIG))
        self.assertFalse(role_allowed({"title": ""}, CONFIG))
        self.assertFalse(role_allowed({}, CONFIG))


class LocationTests(unittest.TestCase):
    def test_hyderabad_variants(self):
        for text in ("Hyderabad", "Secunderabad, Telangana", "HITEC City", "Gachibowli, Hyderabad",
                     "Hyderabad, Telangana, India"):
            self.assertEqual(classify_location(text)["status"], PREFERRED_CITY, text)

    def test_other_indian_cities_normalised(self):
        self.assertEqual(extract_cities("Bangalore / Gurgaon / Noida"), ["Bengaluru", "Gurugram", "Noida"])
        self.assertEqual(classify_location("Pune, Maharashtra")["status"], INDIA_CITY)
        self.assertEqual(classify_location("Delhi NCR")["cities"], ["Delhi NCR"])
        self.assertEqual(classify_location("Mumbai")["status"], INDIA_CITY)
        self.assertEqual(classify_location("Chennai, IND")["status"], INDIA_CITY)

    def test_multi_city_with_hyderabad_is_hyderabad(self):
        info = classify_location("Bengaluru, Hyderabad, Pune")
        self.assertEqual(info["status"], PREFERRED_CITY)

    def test_remote_india(self):
        self.assertEqual(classify_location("Remote - India")["status"], REMOTE_INDIA)
        self.assertEqual(classify_location("Remote", india_source=True)["status"], REMOTE_INDIA)

    def test_remote_without_country_is_unknown(self):
        self.assertEqual(classify_location("Remote")["status"], UNKNOWN)

    def test_country_only(self):
        self.assertEqual(classify_location("India")["status"], INDIA)

    def test_foreign_and_unknown_are_distinct(self):
        self.assertEqual(classify_location("London, United Kingdom")["status"], FOREIGN)
        self.assertEqual(classify_location("Remote - US")["status"], FOREIGN)
        self.assertEqual(classify_location("Bangkok, Thailand")["status"], FOREIGN)
        self.assertEqual(classify_location("")["status"], UNKNOWN)
        self.assertEqual(classify_location("Head Office")["status"], UNKNOWN)

    def test_hyderabad_pakistan_is_foreign(self):
        self.assertEqual(classify_location("Hyderabad, Sindh, Pakistan")["status"], FOREIGN)

    def test_india_plus_foreign_multi_location_is_eligible(self):
        self.assertEqual(classify_location("London, UK; Bengaluru, India")["status"], INDIA_CITY)

    def test_location_allowed_tristate(self):
        self.assertTrue(location_allowed({"location": "Hyderabad"}, CONFIG))
        self.assertFalse(location_allowed({"location": "Berlin, Germany"}, CONFIG))
        self.assertIsNone(location_allowed({"location": ""}, CONFIG))

    def test_hyderabad_has_highest_preference(self):
        self.assertGreater(location_score(PREFERRED_CITY), location_score(REMOTE_INDIA))
        self.assertGreater(location_score(REMOTE_INDIA), location_score(INDIA_CITY))
        self.assertGreater(location_score(INDIA_CITY), location_score(UNKNOWN))
        self.assertEqual(location_score(FOREIGN), 0)


class ExperienceTests(unittest.TestCase):
    def test_parse_forms(self):
        self.assertEqual(parse_experience("4-6 years of experience"), (4, 6))
        self.assertEqual(parse_experience("4 to 7 yrs"), (4, 7))
        self.assertEqual(parse_experience("Exp: 3 – 5 Years"), (3, 5))
        self.assertEqual(parse_experience("5+ years in DevOps"), (5, None))
        self.assertEqual(parse_experience("minimum 6 years experience"), (6, None))
        self.assertEqual(parse_experience("job-listings-devops-hyderabad-4-to-6-years-123"), (4, 6))
        self.assertIsNone(parse_experience("Great team, great culture"))

    def test_company_boilerplate_ignored(self):
        self.assertIsNone(parse_experience("We have 25 years of experience serving banks"))

    def test_compatibility(self):
        def check(text):
            return experience_check({"description": text}, CONFIG)["status"]
        self.assertEqual(check("3-5 years"), COMPATIBLE)
        self.assertEqual(check("5+ years"), COMPATIBLE)
        self.assertEqual(check("6-9 years"), STRETCH)
        self.assertEqual(check("8+ years"), INCOMPATIBLE)
        self.assertEqual(check("10-15 years"), INCOMPATIBLE)
        self.assertEqual(check("0-2 years"), INCOMPATIBLE)
        self.assertEqual(check("no requirement mentioned"), EXPERIENCE_UNKNOWN)

    def test_unknown_experience_stays_eligible(self):
        self.assertEqual(experience_check({"description": "Kubernetes and AWS"}, CONFIG)["status"], EXPERIENCE_UNKNOWN)
        self.assertNotEqual(experience_check({"description": "4-6 years"}, CONFIG)["status"], INCOMPATIBLE)
        self.assertEqual(experience_check({"description": "12+ years"}, CONFIG)["status"], INCOMPATIBLE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
