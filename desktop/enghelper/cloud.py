"""Hard-wired cloud endpoint and TLS pinning for account + sync.

The deployment has no domain name; clients connect to the Aliyun public IP
with a private CA bundled in the application.  There is deliberately no UI to
change this address.
"""

from __future__ import annotations

from pathlib import Path

from .sync import SyncClient

CLOUD_SERVER = "https://101.201.154.91"
CLOUD_CA_PATH = Path(__file__).with_name("cloud_ca.crt")


def cloud_client(token: str = "") -> SyncClient:
    return SyncClient(CLOUD_SERVER, token, verify=str(CLOUD_CA_PATH))


def client_for(server: str, token: str = "") -> SyncClient:
    """Build a client; local test servers keep normal CA verification."""
    verify = str(CLOUD_CA_PATH) if str(server).startswith("https://") else True
    return SyncClient(server, token, verify=verify)
