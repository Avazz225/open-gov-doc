"""xdomea for OG Doc (P105-S4, ADR 0283): the vendored schemas of 3.0.0,
3.1.0 and 4.0.0, validation, a reader for the whole record tree, and package
helpers - shared by archival-service and import-service."""

from dms_xdomea.package import find_message, message_candidates, resolve_file
from dms_xdomea.reader import FileRef, Message, Record, Version, read_message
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
