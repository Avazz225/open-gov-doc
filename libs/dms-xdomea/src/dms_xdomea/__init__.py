"""xdomea for OG Doc (P105-S4, ADR 0283): the vendored schemas of 3.0.0,
3.1.0 and 4.0.0, validation, a reader for the whole record tree, and package
helpers - shared by archival-service and import-service. Since P105-S13
(ADR 0285) also the builders of the Abgabe (0401-0403) and the Aussonderung
(0501-0507) in 3.1.0 and 4.0.0, and a reader for the answers."""

from dms_xdomea import conformity, messages
from dms_xdomea.package import find_message, message_candidates, resolve_file
from dms_xdomea.reader import (
    ANSWER_CODES,
    FileRef,
    Header,
    ItemOutcome,
    Message,
    Record,
    Reply,
    Version,
    read_header,
    read_message,
    read_reply,
)
from dms_xdomea.schema import (
    LATEST,
    NAMESPACE_PREFIX,
    SCHEMA_ROOT,
    UNTRUSTED_PARSER,
    VERSIONS,
    UnsupportedMessageError,
    ValidationError,
    compiled_schema,
    is_message,
    namespace,
    parse_untrusted,
    validate,
    version_of,
)

__all__ = [
    "ANSWER_CODES",
    "Header",
    "ItemOutcome",
    "Reply",
    "conformity",
    "messages",
    "read_header",
    "read_reply",
    "LATEST",
    "NAMESPACE_PREFIX",
    "SCHEMA_ROOT",
    "UNTRUSTED_PARSER",
    "VERSIONS",
    "FileRef",
    "Message",
    "Record",
    "UnsupportedMessageError",
    "ValidationError",
    "Version",
    "find_message",
    "is_message",
    "message_candidates",
    "namespace",
    "parse_untrusted",
    "read_message",
    "resolve_file",
    "compiled_schema",
    "validate",
    "version_of",
]
