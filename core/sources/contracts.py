from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Mapping, Protocol
from uuid import UUID


@dataclass(frozen=True)
class ApprovedConnection:
    connection_id: UUID
    engine: str
    endpoint_ref: str
    secret_ref: str
    scope_mode: str
    dedicated_tenant_id: UUID | None


@dataclass(frozen=True)
class ApprovedDataset:
    dataset_id: UUID
    connection_id: UUID
    relation: str
    columns: tuple[str, ...]
    primary_key: str


class SourceReader(Protocol):
    def inspect_approved_schema(self, connection: ApprovedConnection) -> Mapping[str, tuple[str, ...]]: ...
    def read_snapshot(self, dataset: ApprovedDataset, batch_size: int,
                      snapshot_bound: str) -> Iterable[Mapping[str, object]]: ...
    def read_changed(self, dataset: ApprovedDataset, from_ts: datetime, from_pk: str,
                     upper_ts: datetime, upper_pk: str, organization_scope: tuple[str, ...],
                     limit: int) -> Iterable[Mapping[str, object]]: ...
    def read_reconciliation(self, dataset: ApprovedDataset, business_date_range: tuple[str, str],
                            organization_scope: tuple[str, ...]) -> Iterable[Mapping[str, object]]: ...
