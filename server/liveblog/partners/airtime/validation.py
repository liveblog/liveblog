from email_validator import EmailNotValidError, validate_email

from .errors import INVALID_REQUEST, PartnerApiError

REQUEST_FIELDS = ("account_id", "account_name", "station_name", "user")
USER_FIELDS = ("email", "first_name", "last_name")


def _invalid(message):
    return PartnerApiError(400, INVALID_REQUEST, message)


def _check_object(value, fields, name):
    if not isinstance(value, dict):
        raise _invalid(f"{name} must be a JSON object")

    unknown = sorted(set(value) - set(fields))
    if unknown:
        raise _invalid(f"{name} has unknown fields: {', '.join(unknown)}")

    missing = [field for field in fields if field not in value]
    if missing:
        raise _invalid(f"{name} is missing required fields: {', '.join(missing)}")


def _check_string(value, label):
    if not isinstance(value, str) or not value:
        raise _invalid(f"{label} must be a non-empty string")


def validate_provision_request(body):
    """Validate a `ProvisionRequest` body as the OpenAPI contract defines it."""
    _check_object(body, REQUEST_FIELDS, "Request body")
    for field in ("account_id", "account_name", "station_name"):
        _check_string(body[field], field)

    user = body["user"]
    _check_object(user, USER_FIELDS, "user")
    for field in USER_FIELDS:
        _check_string(user[field], f"user.{field}")

    try:
        validate_email(user["email"], check_deliverability=False)
    except EmailNotValidError:
        raise _invalid("user.email is not a valid email address")

    return body
