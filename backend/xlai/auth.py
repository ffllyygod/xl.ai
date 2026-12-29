"""Who is asking. Verifies Clerk session tokens with Clerk's public keys, so no secret is needed here."""
import base64
import binascii
from dataclasses import dataclass
from urllib.parse import urlsplit

import jwt


class NotSignedIn(Exception):
    """The token is missing, invalid, expired or meant for another site."""


class LoginUnavailable(Exception):
    """Clerk's public keys could not be loaded."""


@dataclass(frozen=True)
class Member:
    user: str
    workspace: str
    admin: bool


class Login:
    def __init__(self, publishable_key, sites):
        """`sites` lists the hosts this app runs on. Tokens issued for any other site are refused."""
        # The publishable key is "pk_test_" or "pk_live_" plus the Base64 address of the Clerk instance.
        encoded = publishable_key.strip().split("_", 2)[-1]
        try:
            host = base64.b64decode(encoded + "=" * (-len(encoded) % 4)).decode("ascii").rstrip("$")
        except (binascii.Error, UnicodeDecodeError):
            host = ""
        if not host or urlsplit(f"https://{host}").netloc != host:
            raise ValueError("The Clerk publishable key is not valid.")
        self.issuer = f"https://{host}"
        self.sites = frozenset(filter(None, sites))
        self.keys = jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json", lifespan=3600, timeout=5,
                                    headers={"User-Agent": "jwks-client"})

    def member(self, token):
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer, leeway=5,
                                options={"require": ["exp", "nbf", "iss", "sub"], "verify_aud": False})
        except jwt.PyJWKClientConnectionError:
            raise LoginUnavailable from None
        except jwt.PyJWTError as error:
            raise NotSignedIn(type(error).__name__) from None
        # Clerk leaves "azp" out when the browser sent no origin.
        if claims.get("azp") and urlsplit(claims["azp"]).netloc not in self.sites:
            raise NotSignedIn("OtherSite")
        # "pending" means that sign-up is not finished, for example no organization has been chosen yet.
        if claims.get("sts") == "pending":
            raise NotSignedIn("Pending")
        user, organization = claims["sub"], claims.get("o")
        if not organization:
            return Member(user, user, True)
        if not organization.get("id"):
            raise NotSignedIn("BadOrganization")
        return Member(user, organization["id"], organization.get("rol") == "admin")
