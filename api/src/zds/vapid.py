"""Generate a VAPID key pair for Web Push.

The keys identify this server to the browser's push service. Generate one pair
per deployment, put the public key where the browser can read it and the
private key in the server's environment, and never rotate them casually: every
existing subscription is bound to the public key that created it.

    uv run python -m zds.vapid
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _b64(raw: bytes) -> str:
    """base64url, unpadded — the encoding the Web Push spec uses."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def generate() -> tuple[str, str]:
    """Return ``(public_key, private_key)``, both base64url-encoded."""
    private = ec.generate_private_key(ec.SECP256R1())
    public_raw = private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    private_raw = private.private_numbers().private_value.to_bytes(32, "big")
    return _b64(public_raw), _b64(private_raw)


def main() -> None:
    public, private = generate()
    print(f"VAPID_PUBLIC_KEY={public}")
    print(f"VAPID_PRIVATE_KEY={private}")


if __name__ == "__main__":
    main()
