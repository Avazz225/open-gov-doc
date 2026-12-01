"""Where a CMIS connection may point (P105-S6, ADR 0283): the shared guard
of `dms_common.outbound` (moved there in P105-S8 for auth-service's LDAP
directory too)."""

from dms_common.outbound import OutboundRefused, check

__all__ = ["OutboundRefused", "check"]
