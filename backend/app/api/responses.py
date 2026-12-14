"""Error responses listed in the OpenAPI documentation (``responses=`` of each route)."""

from app.schemas.schemas import ProblemDetails

_DESCRIPTIONS = {
    400: "Validation error or business rule violated (e.g. not enough stock).",
    401: "Missing, invalid or expired token.",
    403: "The signed-in user is not allowed to do this.",
    404: "The requested resource does not exist.",
    409: "Conflict with existing data (e.g. duplicate e-mail, cart already paid).",
    502: "Stripe rejected the request or could not be reached.",
    503: "Stripe is not configured on this server.",
}


def errors(*status_codes: int) -> dict:
    """Build the ``responses`` mapping for the given error status codes."""
    return {
        code: {"model": ProblemDetails, "description": _DESCRIPTIONS[code]} for code in status_codes
    }
