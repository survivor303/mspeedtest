import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import mspeedtest


class ServerTests(unittest.TestCase):
    def test_base_url_strips_upload_endpoint(self):
        server = mspeedtest.Server(
            id="1",
            name="Helsinki",
            country="Finland",
            sponsor="Example",
            host="example.test:8080",
            url="http://example.test:8080/speedtest/upload.php",
            distance_km=12.5,
        )
        self.assertEqual(server.base_url, "http://example.test:8080/speedtest")
        self.assertEqual(server.label, "Example (Helsinki, Finland)")

    def test_parser_defaults(self):
        args = mspeedtest.build_parser().parse_args([])
        self.assertEqual(args.threads, 4)
        self.assertEqual(args.duration, 10.0)
        self.assertFalse(args.json)


if __name__ == "__main__":
    unittest.main()
