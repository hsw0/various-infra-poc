"""Check the portal examples against the catalog without starting Backstage."""
from pathlib import Path
import unittest

import yaml

from bootstrap import permissions


ROOT = Path(__file__).resolve().parents[1]


class PortalOpenAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = yaml.safe_load((ROOT / "backstage/image/src/examples/api/grouper.yaml").read_bytes())
        cls.schemas = spec["components"]["schemas"]
        cls.paths = spec["paths"]
        response = cls.paths["/api/groups"]["get"]["responses"]["200"]
        cls.portal = response["content"]["application/json"]["example"]

    def body(self, path):
        return self.paths["/api/groups/" + path]["post"]["requestBody"]["content"]["application/json"]

    def test_catalog_and_example_seat_requests(self):
        catalog = permissions.load(ROOT / "portal/config/permissions.yaml")
        products = {p["group"]: p for p in catalog["products"] if "seats" in p}
        for item in self.portal["products"]:
            if "seats" not in item:
                self.assertNotIn("fulfillment", item)
                continue
            self.assertEqual(item["group"], f"app:{item['id']}:users")
            if item["group"] in products:
                published = products[item["group"]]
                self.assertEqual(item["fulfillment"], published["fulfillment"])
                self.assertEqual(item["seats"].keys(), published["seats"].keys())
            else:
                # The example adds a fictional budget service with a separate export permission.
                self.assertEqual(item["fulfillment"], "groupBudget")
                self.assertIn(item["id"], {p["service"] for p in self.portal["permissions"]})
                products[item["group"]] = item

        code = self.schemas["SeatCode"]
        for reserved in ("Return", "REVIEW", "rEtUrN", "review"):
            self.assertRegex(reserved, code["not"]["pattern"])
        for example in self.body("request")["examples"].values():
            request = example["value"]
            if "seat" not in request:
                continue
            group = request["group"]
            self.assertRegex(group, self.schemas["SeatGroup"]["pattern"])
            product = products[group]
            if request["seat"] == "Return" or (product["fulfillment"] == "manual" and request["seat"] == "View"):
                self.assertEqual(request["cents"], 0)
            for seat in (request["seat"], request["expectedSeat"]):
                if seat is not None and seat != "Return":
                    self.assertIn(seat, product["seats"])
                    self.assertRegex(seat, code["pattern"])
                    self.assertNotRegex(seat, code["not"]["pattern"])

    def test_scim_and_manual_groups_are_distinct(self):
        portal = self.portal
        groups = {p["group"] for p in portal["products"] if p.get("fulfillment") == "groupBudget"}
        self.assertTrue(groups.intersection(portal["provisioned"]))
        self.assertLessEqual(set(portal["provisioned"]), set(portal["retainedGroups"]))
        self.assertNotIn("app:figma:users", portal["retainedGroups"])
        for path in ("preview", "apply"):
            group = self.body(path)["schema"]["properties"]["group"]
            self.assertEqual(group["$ref"], "#/components/schemas/FigmaGroup")
        self.assertEqual(self.schemas["FigmaGroup"]["enum"], ["app:figma:users"])
