"""Validate an existing external grant. No signing, transport, logging of data, or tool decisions."""

from organization.store import Denied, digest, now


class Refused(Denied):
    """Only static codes cross the audit boundary. Never include a matched value or JSON key."""

    def __init__(self, rule, location):
        super().__init__("egress_denied")
        self.reason = {"stage": "before_dispatch", "rule": rule, "location": location}


def require_grant(tx, member, cfg, raw, purpose, resource=None):
    # The caller's header cannot create an authorization. The service looks up the exact bytes.
    rule = tx.get("clearance", digest(raw))
    if not rule or rule.get("expires", 0) <= now():
        raise Refused("no_current_grant", "authorization")
    if any(k not in rule or rule[k] != member[k] for k in ("epoch", "subject", "workspace", "scope", "domain", "model")):
        raise Refused("grant_scope", "authorization")
    if rule.get("target") != cfg["origin"]:
        raise Refused("grant_destination", "authorization")
    if rule.get("purpose") != purpose or rule.get("resource") != resource:
        raise Refused("grant_purpose", "authorization")


def prevent_credential_echo(body, protected):
    """Exact managed credentials only. No keyword, path, tool, attachment or personal-data classifier."""
    import json
    text = json.dumps(body, ensure_ascii=False)
    if any(secret and json.dumps(secret, ensure_ascii=False)[1:-1] in text for secret in protected):
        raise Refused("credential", "request")
