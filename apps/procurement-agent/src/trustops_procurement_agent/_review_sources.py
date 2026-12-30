"""Exact, packaged input for the disabled OD-03 review candidate."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
from io import BytesIO
from zipfile import ZIP_STORED, BadZipFile, ZipFile

_CORPUS = "docs/architecture/reference-applications/corpus-review"
_MANIFEST = f"{_CORPUS}/proposed-policy-kb-v0.1.json"
_CONFIG = "docs/architecture/governance/policy-configuration/procurement-policy-set-v0.1.yaml"
_DOCUMENT_PATHS = (
    f"{_CORPUS}/documents/doc-001-v2.txt",
    f"{_CORPUS}/documents/doc-002.txt",
)
_MANIFEST_SHA256 = "5053a5593d963120b42e39c630a68e71f75f1b20ed5fc30449621b2717f74468"
_CONFIG_SHA256 = "0a585b08464e65ccb803e76238c0222a8a36d69df62c6ab75b3455f63a0f3678"
_KB_VERSION = "synthetic-procurement-policy-kb-v0.1"
_BUNDLE_VERSION = "synthetic-procurement-policy-set-v0.1"
_ZIP_LOCAL_HEADER_SIZE = 30

APPROVAL_POLICY = "PROC-APPROVAL-01"
SUPPLIER_POLICY = "PROC-SUPPLIER-01"


class ReviewSourceError(ValueError):
    """A designated asset could not be read or verified."""

    def __init__(self, reason: str, path: str):
        super().__init__(f"{reason}: {path}")
        self.reason = reason
        self.path = path


@dataclass(frozen=True)
class PolicyDocument:
    policy_id: str
    document_id: str
    source_id: str
    source_version: str
    path: str
    content_sha256: str
    text: str

    @property
    def evidence_ref(self) -> str:
        return f"{self.document_id}@{self.source_version}:sha256:{self.content_sha256}"


@dataclass(frozen=True)
class ReviewSources:
    manifest_sha256: str
    kb_version: str
    bundle_version: str
    configuration_sha256: str
    runtime_enabled: bool
    rule_version: str
    currency: str
    threshold: str
    approval_level: str
    amount_pattern: str
    eligible_status: str
    documents: tuple[PolicyDocument, ...]


def read_packaged_asset(path: str) -> bytes:
    resource = files(__package__).joinpath("review-policy.zip")
    # Complete resource I/O before parsing the archive so access errors
    # can propagate separately from invalid ZIP metadata.
    data = resource.read_bytes()
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = [entry for entry in archive.infolist() if not entry.is_dir()]
            names = {entry.filename for entry in entries}
            if len(entries) != len(names) or names.difference(
                (_MANIFEST, _CONFIG, *_DOCUMENT_PATHS)
            ):
                raise ReviewSourceError("ASSET_INVALID", "review-policy.zip")
            # The shipped archive has only uncompressed, unflagged files.
            if any(
                entry.compress_type != ZIP_STORED
                or entry.flag_bits != 0
                or entry.file_size != entry.compress_size
                or entry.header_offset < 0
                or entry.header_offset + _ZIP_LOCAL_HEADER_SIZE + entry.compress_size > len(data)
                or not data.startswith(b"PK\x03\x04", entry.header_offset)
                for entry in entries
            ):
                raise ReviewSourceError("ASSET_INVALID", "review-policy.zip")
            if path not in names:
                raise FileNotFoundError(path)
            return archive.read(path)
    except (BadZipFile, EOFError, NotImplementedError, UnicodeDecodeError) as exc:
        raise ReviewSourceError("ASSET_INVALID", "review-policy.zip") from exc


def _verified_text(read_asset: Callable[[str], bytes], path: str, digest: str) -> str:
    try:
        data = read_asset(path)
    except OSError as exc:
        raise ReviewSourceError("ASSET_UNAVAILABLE", path) from exc
    if not isinstance(data, bytes) or sha256(data).hexdigest() != digest:
        raise ReviewSourceError("ASSET_INVALID", path)
    return data.decode("utf-8")


def _field(section: str, pattern: str) -> str:
    # These selectors read only the pinned v0.1 YAML layout after byte verification.
    # A different bundle requires review and its own parser or selectors.
    matches = list(re.finditer(pattern, section, flags=re.MULTILINE))
    if len(matches) != 1:
        raise ReviewSourceError("ASSET_INVALID", _CONFIG)
    return matches[0].group(1)


def load_review_sources(
    read_asset: Callable[[str], bytes] = read_packaged_asset,
) -> ReviewSources:
    """Verify the exact nominated pair and read the limited review rule."""

    manifest = json.loads(_verified_text(read_asset, _MANIFEST, _MANIFEST_SHA256))
    configured = manifest["governance_configuration"]
    members = manifest["source_membership"]
    if (
        manifest["status"] != "PROPOSED_NOT_INGESTED_NOT_ACCEPTED_AS_RELEASE"
        or manifest["policy_kb_version"] != _KB_VERSION
        or manifest["policy_bundle_version"] != _BUNDLE_VERSION
        or configured["path"] != _CONFIG
        or configured["exact_file_sha256"] != _CONFIG_SHA256
        or configured["runtime_enabled_in_reviewed_file"] is not False
        or tuple(member["canonical_text_path"] for member in members) != _DOCUMENT_PATHS
    ):
        raise ReviewSourceError("PAIRING_MISMATCH", _MANIFEST)

    config = _verified_text(read_asset, _CONFIG, configured["exact_file_sha256"])
    header, _, rules = config.partition("\npolicies:\n")
    approval, _, other_rules = rules.partition("\n  PROC-TOOL-STAGE-01:\n")
    _, _, supplier = other_rules.partition("\n  PROC-SUPPLIER-01:\n")
    bundle_version = "-".join(
        (_field(header, r"^  id: (\S+)$"), _field(header, r"^  version: (\S+)$"))
    )
    runtime = _field(header, r"^  runtime_enabled: (\S+)$")
    rule_version = _field(approval, r"^    version: (\S+)$")
    currency = _field(approval, r"^      - currency: (\S+)$")
    threshold = _field(approval, r'^        threshold: "([0-9]+\.[0-9]{2})"$')
    level = _field(approval, r"^        approval_level: (\S+)$")
    amount_pattern = _field(approval, r"^      pattern: '([^']+)'$")
    eligible_status = _field(supplier, r"^    eligible_status: (\S+) +#")
    if (
        bundle_version != manifest["policy_bundle_version"]
        or runtime != "false"
        or rule_version != manifest["approval_rule_version_in_bundle"]
        or _field(approval, r"^    comparator: (\S+) +#") != "GT"
        or _field(approval, r"^      representation: (\S+) +#") != "DECIMAL_STRING"
        or _field(approval, r"^      fx_conversion: (\S+)$") != "DISABLED"
        or _field(approval, r"^      positive_only: (\S+)$") != "true"
    ):
        raise ReviewSourceError("PAIRING_MISMATCH", _CONFIG)

    documents = []
    for member in members:
        path = member["canonical_text_path"]
        digest = member["content_sha256"]
        text = _verified_text(read_asset, path, digest)
        if (
            len(text) != member["text_codepoints"]
            or member["protected_unit_start"] != 0
            or member["protected_unit_end"] != len(text)
        ):
            raise ReviewSourceError("PAIRING_MISMATCH", path)
        documents.append(
            PolicyDocument(
                member["policy_id"],
                member["document_id"],
                member["source_id"],
                member["source_version"],
                path,
                digest,
                text,
            )
        )

    approval_doc, supplier_doc = documents
    if (
        approval_doc.policy_id != APPROVAL_POLICY
        or supplier_doc.policy_id != SUPPLIER_POLICY
        or f"total exceeding {currency} {threshold} requires {level} approval"
        not in approval_doc.text
        or f"an {eligible_status} status" not in supplier_doc.text
    ):
        raise ReviewSourceError("PAIRING_MISMATCH", _MANIFEST)

    return ReviewSources(
        _MANIFEST_SHA256,
        manifest["policy_kb_version"],
        bundle_version,
        configured["exact_file_sha256"],
        False,
        rule_version,
        currency,
        threshold,
        level,
        amount_pattern,
        eligible_status,
        tuple(documents),
    )
