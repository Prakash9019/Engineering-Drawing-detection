"""Local API-key policy. Production identity must be supplied by an OIDC BFF adapter."""
from __future__ import annotations
import hmac, os
from fastapi import Header, HTTPException

def require_api_key(x_api_key:str|None=Header(default=None))->str:
    mode=os.getenv("CDCI_AUTH_MODE","local").lower()
    env=os.getenv("CDCI_ENV","development").lower()
    if mode=="oidc":
        # OIDC verification/user mapping belongs to a trusted BFF middleware integration.
        raise HTTPException(503,"OIDC adapter is not configured; refusing unverified identity.")
    if env not in {"development","test","local"}:
        raise HTTPException(503,"Shared API-key demo auth is forbidden outside local environments.")
    expected=os.getenv("CDCI_API_KEY","").strip()
    required=os.getenv("CDCI_AUTH_REQUIRED","false").lower() in {"1","true","yes"}
    if required and not expected:raise HTTPException(503,"CDCI_API_KEY is required but not configured.")
    if expected and (not x_api_key or not hmac.compare_digest(x_api_key,expected)):
        raise HTTPException(401,"Invalid or missing X-API-Key")
    return "local-demo"
