# P6 production readiness record

This document separates reusable production configuration from production acceptance. A Compose file or successful local parse is not evidence that a cloud deployment, security boundary, backup, or recovery procedure works.

## Verified update — 2026-10-23

Latest local evidence: `docs/25-P6-OPERATIONS-MONITORING.md` and
`docs/26-P6-RELEASE-BLOCKERS.md`. The 199-test/10-route figures below are the earlier
cloud-inspection turn, not the latest regression count. Release/rollback procedure is in
`docs/27-P6-RELEASE-ROLLBACK-RUNBOOK.md`; direct rollback to the old v3013 image is blocked.

See `docs/23-P6-VERIFICATION.md` for the current evidence and reproducible commands.
Workbench CLI confirmed the Linux ECS at public `192.0.2.14`, private `192.0.2.15`.
It already hosts the separate `bi-v4-ip-edge` Caddy project under `/opt/bi-v4-ip-edge` on 80/443.
That edge only serves `/health/edge` (200) and a fallback (503), with no configured upstream.
Do not overwrite that project or attach BI automatically. The previously selected Windows-edge topology
remains a deployment plan, not a verified private connection or an applied cloud configuration.
The user confirmed managed PostgreSQL, Redis, production OIDC, object storage and registry are not yet created;
continue isolated validation without purchasing resources or declaring production readiness.
Local full regression passed 199 tests; actual Caddy routing passed 10 cases; logical restore comparison
passed for 34 tables and restored RLS. Managed PITR, production identity, cloud ACLs, monitoring and load gates remain open.

## Current implementation

- `infra/compose/compose.production.yaml` is a Linux ECS profile. It uses digest-pinned image variables, external PostgreSQL and Redis URLs, separate database credentials per process, distinct tenant and platform OIDC clients, separated worker services, and a private persistent export path.
- `infra/caddy/Caddyfile.production` is the private Linux ECS router. Only Caddy publishes a host port, bound to the Linux ECS private IPv4 address on port 18080. It routes only on the `X-BI-Entry` marker inserted by the Windows edge; direct requests without a recognized marker receive 421. Restrict port 18080 at the cloud firewall to the Windows ECS private address.
- `infra/caddy/stable-cloud-bi.fragment` is a reviewed template for the existing Windows ECS Caddyfile. It adds tenant HTTPS on the same public IP at port 18443 and platform HTTPS at 19443, leaving existing Stable Cloud ports 80/443 unchanged. The platform CIDR check runs before proxying; the edge overwrites `X-BI-Entry` and forwards the correct public host and port. Do not put an untrusted proxy before this edge; if one is used, configure and test trusted proxy ranges before relying on client IP restrictions.
- The application containers use read-only root filesystems, drop Linux capabilities, disable privilege escalation, and have bounded worker CPU/memory settings.
- `scripts/check-production-config.py` rejects floating image tags, invalid/non-public IPv4, mismatched HTTPS origin/port pairs, invalid private ECS addresses, and broad or malformed platform allowlists. It never prints configured values.
- Export files still use the existing filesystem storage adapter. The mounted directory must be private and backed up. S3/object-storage support and cloud IAM binding are not implemented in this phase, so this profile does not satisfy the final object-storage gate.

## Existing cloud target evidence

Historical Stable Cloud operations notes record a Windows Server 2022 ECS in Hangzhou, public IP `192.0.2.16`, Caddy on ports 80/443, and the Stable gateway behind it on `127.0.0.1:18880`. The user selected Alibaba Cloud, this existing Windows ECS as the public edge, and a new Linux ECS in the same VPC for BI. The IP is historical and has not been verified against the live account in this phase. A public DNS name is not required by the selected design: tenant and platform origins are separate HTTPS origins on the same IP at ports 18443 and 19443, respectively. The distinct origin ports preserve their separate OIDC callback URLs and session origins. The fragment must be merged and validated against the actual edge Caddy version and certificate store before deployment. These notes do not establish the current ECS private IPs, managed PostgreSQL or Redis service, object storage, OIDC issuer/client registrations, image registry, platform VPN/CIDR, or current access status. No BI production resource was changed.

The selected P6 topology is to reuse the Windows ECS as Stable Cloud public edge and add a Linux ECS in the same VPC for BI services. The current production profile cannot run directly on the Windows host: its images are Linux images, Docker Desktop is not supported on Windows Server 2022, and existing Caddy owns public ports 80/443. BI preserves those listeners and uses separate TLS ports. Docker documents that Docker Desktop is unsupported on Windows Server; Microsoft states that Linux containers cannot run directly on the Windows kernel and require virtualization, while its Windows Server Docker Engine guidance covers Windows containers. [Docker Windows installation](https://docs.docker.com/desktop/setup/install/windows-install/) [Microsoft Linux containers on Windows](https://learn.microsoft.com/en-us/virtualization/windowscontainers/deploy-containers/set-up-linux-containers) [Windows Server Docker Engine](https://learn.microsoft.com/en-us/virtualization/windowscontainers/manage-docker/configure-docker-daemon)

The user approved ports 18443/19443. Release still requires verification of the actual public IP, both ECS private IPs, VPC reachability, managed service details, OIDC clients and platform MFA policy, image registry, VPN/CIDR, and an edge rule/security group that restricts the platform endpoint before proxying. The Caddy fragment is not merged into the live Caddyfile, and no release or cloud resource has been changed.

## Required release inputs and evidence

Supply non-secret identifiers through the deployment record and secrets only through the cloud secret manager:

| Item | Required evidence |
|---|---|
| Application and platform origins | One verified public IPv4; tenant HTTPS on `:18443`, platform HTTPS on `:19443`; valid certificate at both ports; OIDC callbacks exactly `https://<ip>:18443/auth/oidc/callback` and `https://<ip>:19443/auth/oidc/callback` |
| Compute | New Linux ECS instance, OS patching, resource sizing, and inbound rules |
| Private routing | Windows ECS private IP, Linux ECS private IP, same-VPC routing, Linux ingress TCP/18080 limited to the Windows ECS only |
| PostgreSQL | Managed service/version, private endpoint, TLS verification, backup/PITR setting, role/ownership capabilities |
| Redis | Managed service/version, private endpoint, TLS and ACL separation for broker, rate-limit state, and sessions |
| OIDC | Tenant and platform issuer plus separate client registrations; platform MFA policy and callback URLs |
| Images | Registry and immutable digests built by CI; provenance and vulnerability scan records |
| Platform access | VPN/office CIDRs applied both to Alibaba Cloud security group ingress for TCP/19443 and to the edge Caddy allowlist; tested deny response from outside the allowlist |
| Source registry | Approved secret references, network allowlist, read-only source accounts, and owner-approved mapping |
| Export files | Private storage configuration, retention, access review, and restore evidence; current adapter is local filesystem |
| Operations | Alerts, dashboards, migration/rollback runbook, PITR restore drill, and load-test results |

The migration runner currently creates roles and changes database ownership. Confirm that the chosen managed PostgreSQL administrator can perform those operations in a disposable database before production. Never elevate the runtime roles to work around a managed-service restriction.

## Preflight and deployment procedure

1. Build and scan images in CI, push them to the approved registry, then set all `BI_*_IMAGE` values to immutable `@sha256:` references.
2. Inject the required environment and secret references from the cloud secret manager into a protected runtime environment file outside the repository. Restrict its file permissions and do not attach it to logs or CI artifacts.
3. Run `python scripts/check-production-config.py` and `docker compose -f infra/compose/compose.production.yaml config --quiet` in the target environment.
4. Confirm the existing Windows edge still serves Stable Cloud on 80/443, and BI on 18443/19443 with a valid TLS certificate. In Alibaba Cloud, allow tenant TCP/18443 as intended, restrict TCP/19443 to the approved VPN/CIDR, and restrict Linux ECS TCP/18080 to the Windows ECS private IP only. Back up the database, run the one-shot migration service, verify role grants and RLS, then start the application services.
5. Verify health, tenant/platform OIDC flows, MFA, external network denial, A/B tenant and brand/store denial, source TLS/read-only access, export authorization, alerts, and backup status.
6. Restore a recent backup to an isolated database and verify RLS, tenant records, routing/checkpoints, and export permissions before opening production traffic.

The steps above describe the required order; they are not a claim that cloud deployment, monitoring, backup, or recovery has already been performed.
