"""OData v4 query subset (P105-S34, ADR 0287 Decision 5).

`query` parses `$filter` and `$orderby` into a JSON-serialisable tree and
checks its types against a property resolver. `sql` compiles a resolved tree
into SQLAlchemy for the services that own the rows, so integration-service
sends a tree, never SQL, and each owner only accepts its own fields."""

from dms_odata.query import (
    FilterError,
    parse_filter,
    parse_orderby,
    resolve,
)

__all__ = ["FilterError", "parse_filter", "parse_orderby", "resolve"]
