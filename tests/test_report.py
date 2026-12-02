import unittest
import xml.etree.ElementTree as ET

from labforge.model import parse_lab
from labforge.report import junit, markdown
from labforge.runner import Result

from .helpers import demo_data

RESULTS = [
    Result("Convergence", "converge", True, 12.0, "8.8.8.8 joignable après 11.5s", "PCB> ping 8.8.8.8 -c 1",
           metric=11.5),
    Result("ACL", "ping", False, 3.0, "1/5 réponses | attendu : échec", "PCA> ping ..."),
    Result("Coupure", "cut_link", True, 0.1, "lien coupé"),
]


class TestReport(unittest.TestCase):
    def setUp(self):
        self.lab = parse_lab(demo_data())

    def test_markdown(self):
        md = markdown(self.lab, RESULTS, "2.2.61")
        self.assertIn("# Rapport de tests — LabForge_Entreprise", md)
        self.assertIn("**1/2 vérifications réussies**", md)   # cut_link n'est pas une vérification
        self.assertIn("```mermaid", md)
        self.assertIn("\\|", md)                               # pipe échappé dans le tableau
        self.assertIn("**Convergence** : 11.5 s", md)
        self.assertIn("PCB> ping 8.8.8.8 -c 1", md)

    def test_junit_is_valid_xml(self):
        root = ET.fromstring(junit(self.lab, RESULTS))
        self.assertEqual(root.get("tests"), "2")
        self.assertEqual(root.get("failures"), "1")
        self.assertEqual(len(root.findall(".//failure")), 1)


if __name__ == "__main__":
    unittest.main()
