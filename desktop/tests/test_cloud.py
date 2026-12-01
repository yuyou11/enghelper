"""The cloud endpoint is fixed and shipped with a pinned CA."""

from __future__ import annotations

import ssl
import unittest

from enghelper.cloud import CLOUD_CA_PATH, CLOUD_SERVER, cloud_client


class CloudEndpointTests(unittest.TestCase):
    def test_address_is_hard_coded(self):
        self.assertEqual(CLOUD_SERVER, "https://api.stushark.cn")

    def test_bundled_ca_is_a_certificate(self):
        self.assertTrue(CLOUD_CA_PATH.exists())
        pem = CLOUD_CA_PATH.read_text(encoding="ascii")
        self.assertIn("BEGIN CERTIFICATE", pem)
        der = ssl.PEM_cert_to_DER_cert(pem)
        self.assertGreater(len(der), 100)

    def test_client_uses_pinned_ca(self):
        client = cloud_client("token")
        self.assertEqual(client.base_url, CLOUD_SERVER)
        self.assertEqual(client.verify, str(CLOUD_CA_PATH))


if __name__ == "__main__":
    unittest.main()
