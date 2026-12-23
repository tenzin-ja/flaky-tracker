import hashlib
import hmac


def verify_signature(body: bytes, signature_header: str | None, secret: str) -> bool:
    """Return True only if GitHub signed exactly these bytes with our secret.

    `signature_header` is the `X-Hub-Signature-256` header, or None if it's missing.
    """

    if not secret or signature_header is None:
        return False
    # create hash with hmac, use that to determine if given sig header matches our expected

    hash_object = hmac.new(secret.encode("utf-8"), msg=body, digestmod=hashlib.sha256)

    # github uses sha at the beginning, convert to hex since github sig header is in that form
    expected_signature = "sha256=" + hash_object.hexdigest()

    return hmac.compare_digest(expected_signature.encode(), signature_header.encode())
