"""Per-browser identity: a random UUIDv4 the client sends with every request."""
import hashlib
import re
from typing import Annotated, Optional

from fastapi import Depends, Header, HTTPException

CLIENT_ID_HEADER = "X-Client-Id"

_UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def owner_from_client_id(client_id: str) -> Optional[str]:
    """Owner key for a valid ID, else None. The ID acts as a password, so only
    its hash is stored."""
    if not _UUID4.fullmatch(client_id):
        return None
    return hashlib.sha256(client_id.encode()).hexdigest()


def require_owner(x_client_id: Annotated[Optional[str], Header()] = None) -> str:
    if not x_client_id:
        raise HTTPException(status_code=401, detail=f"Missing {CLIENT_ID_HEADER} header")
    owner = owner_from_client_id(x_client_id)
    if owner is None:
        raise HTTPException(status_code=400, detail=f"Malformed {CLIENT_ID_HEADER} header")
    return owner


Owner = Annotated[str, Depends(require_owner)]
