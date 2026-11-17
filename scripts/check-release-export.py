"""Validate downloaded synthetic export bytes; no network or filesystem writes."""
import sys
from release_evidence import validate_export_payload

validate_export_payload(sys.argv[1], sys.stdin.buffer.read(1000000), sys.argv[2])
print('PASS: exact synthetic export values and row scope')
