"""Validate non-secret production release inputs without printing their values."""
from ipaddress import ip_address, ip_network
import argparse
import os
import re
import sys
from urllib.parse import urlsplit, parse_qs, unquote


IMAGE_NAMES = ("BI_PYTHON_IMAGE", "BI_WEB_IMAGE", "BI_CADDY_IMAGE")
IMAGE_RE = re.compile(r"[^\s@]+@sha256:[0-9a-fA-F]{64}\Z")
PRIVATE_NETWORKS = tuple(map(ip_network, ('192.0.2.20/8', '192.0.2.21/12', '192.0.2.22/16')))


def validate_release_environment(env=None):
    env = os.environ if env is None else env
    errors = []
    for name in IMAGE_NAMES:
        image = env.get(name, "")
        if not IMAGE_RE.fullmatch(image):
            errors.append(f"{name} must end with @sha256:<64 hex>")

    public_ip = None
    try:
        candidate = ip_address(env.get("BI_PUBLIC_IP", "").strip())
        if candidate.version != 4 or not candidate.is_global:
            errors.append("BI_PUBLIC_IP must be a globally routable IPv4 address")
        else:
            public_ip = str(candidate)
    except ValueError:
        errors.append("BI_PUBLIC_IP must be a globally routable IPv4 address")

    origins = {}
    for name, expected_port in (("BI_TENANT_PUBLIC_ORIGIN", 18443), ("BI_PLATFORM_PUBLIC_ORIGIN", 19443)):
        raw = env.get(name, "").strip()
        try:
            parsed = urlsplit(raw)
            if parsed.scheme != "https" or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
                raise ValueError
            host_ip = ip_address(parsed.hostname or "")
            if host_ip.version != 4 or parsed.port != expected_port or (public_ip and str(host_ip) != public_ip):
                raise ValueError
            origins[name] = parsed.geturl().rstrip("/")
        except ValueError:
            errors.append(f"{name} must be https://BI_PUBLIC_IP:{expected_port} with no path")
    if len(origins) == 2 and origins["BI_TENANT_PUBLIC_ORIGIN"] == origins["BI_PLATFORM_PUBLIC_ORIGIN"]:
        errors.append("tenant and platform origins must share BI_PUBLIC_IP and use ports 18443/19443")

    private_addresses = {}
    for name in ("BI_PRIVATE_BIND_IP", "BI_UPSTREAM_PRIVATE_ADDR"):
        value = env.get(name, "").strip()
        try:
            address = ip_address(value)
            if address.version != 4 or not any(address in network for network in PRIVATE_NETWORKS):
                errors.append(f"{name} must be a private IPv4 address")
            else:
                private_addresses[name] = str(address)
        except ValueError:
            errors.append(f"{name} must be a private IPv4 address")
    if len(private_addresses) == 2 and private_addresses["BI_PRIVATE_BIND_IP"] != private_addresses["BI_UPSTREAM_PRIVATE_ADDR"]:
        errors.append("BI_UPSTREAM_PRIVATE_ADDR must match BI_PRIVATE_BIND_IP")

    cidrs = env.get("BI_PLATFORM_ALLOWED_CIDRS", "").replace(",", " ").split()
    if not cidrs:
        errors.append("BI_PLATFORM_ALLOWED_CIDRS must contain at least one private VPN/network range")
    for cidr in cidrs:
        try:
            network = ip_network(cidr, strict=False)
            if network.version != 4 or not any(network.subnet_of(allowed) for allowed in PRIVATE_NETWORKS):
                errors.append("BI_PLATFORM_ALLOWED_CIDRS must contain only approved RFC1918 IPv4 networks")
                break
        except ValueError:
            errors.append("BI_PLATFORM_ALLOWED_CIDRS contains an invalid network")
            break
    return errors


def validate_dependency_environment(env=None):
    """Offline shape checks only; does not prove credentials, reachability, MFA or readiness."""
    env = os.environ if env is None else env
    errors = []

    def present(name):
        value = env.get(name, '')
        if not value or any(c in value for c in '<>\r\n') or value == 'GENERATE_WITH_INIT_ENV':
            errors.append(f'{name} is missing or still a placeholder')
            return ''
        return value

    def parse(name, schemes):
        raw = present(name)
        if not raw:
            return None
        try:
            parsed = urlsplit(raw)
            if parsed.scheme not in schemes or not parsed.hostname or parsed.fragment:
                raise ValueError
            if ',' in parsed.hostname or any(c.isspace() for c in raw):
                raise ValueError
            if parsed.port is not None and not 0 < parsed.port < 65536:
                raise ValueError
            return parsed
        except ValueError:
            errors.append(f'{name} has an invalid URL or transport scheme')
            return None

    roles = {'API': 'api', 'PLATFORM': 'platform_admin', 'IDENTITY': 'identity',
             'CONNECTOR': 'connector_admin', 'SCHEDULER': 'scheduler',
             'SYNC_WORKER': 'sync_worker', 'EXPORT_WORKER': 'export_worker'}
    expected = {f'BI_{key}_DATABASE_URL': f'bi_{role}_login' for key, role in roles.items()}
    expected |= {'BI_MIGRATION_DATABASE_URL': 'bi_migrator', 'BI_MIGRATION_ADMIN_DSN': None}
    monitoring = 'monitoring' in env.get('COMPOSE_PROFILES', '').split(',')
    if monitoring:
        expected['BI_MONITOR_DATABASE_URL'] = 'bi_monitor_login'
        present('BI_MONITOR_PASSWORD')
        present('BI_OPERATIONS_METRICS_TOKEN')
    databases = set()
    passwords = []
    for name, role in expected.items():
        parsed = parse(name, {'postgresql', 'postgresql+psycopg'})
        if not parsed:
            continue
        query = parse_qs(parsed.query, keep_blank_values=True)
        if (query.get('sslmode') != ['verify-full'] or len(query.get('sslrootcert', [])) != 1
                or not query['sslrootcert'][0] or set(query) - {'sslmode', 'sslrootcert', 'connect_timeout'}):
            errors.append(f'{name} requires verify-full, an explicit CA and no connection overrides')
        username, password = unquote(parsed.username or ''), unquote(parsed.password or '')
        if not username or not password or (role is not None and username != role):
            errors.append(f'{name} requires its dedicated database role and injected password')
        if role is None and username in set(expected.values()):
            errors.append(f'{name} must use a separately approved migration administrator')
        if not parsed.path or parsed.path == '/' or '/' in parsed.path[1:]:
            errors.append(f'{name} requires one explicit database name')
        databases.add((parsed.hostname, parsed.port or 5432, unquote(parsed.path)))
        if password:
            passwords.append(password)
    if len(databases) > 1:
        errors.append('database role URLs must target the same BI database and endpoint')
    if len(passwords) != len(set(passwords)):
        errors.append('database roles must not reuse passwords')

    redis_names = ['BI_REDIS_URL', 'BI_TENANT_SESSION_REDIS_URL', 'BI_PLATFORM_SESSION_REDIS_URL']
    if monitoring:
        redis_names.append('BI_MONITOR_REDIS_URL')
    redis_identities = []
    for name in redis_names:
        parsed = parse(name, {'rediss'})
        if not parsed:
            continue
        query = parse_qs(parsed.query, keep_blank_values=True)
        if (query.get('ssl_cert_reqs') != ['required'] or query.get('ssl_check_hostname') != ['true']
                or set(query) - {'ssl_cert_reqs', 'ssl_check_hostname', 'ssl_ca_certs'}):
            errors.append(f'{name} requires certificate and hostname verification without connection overrides')
        if not parsed.username or not parsed.password or not re.fullmatch(r'/\d+', parsed.path):
            errors.append(f'{name} requires a dedicated ACL user, password and database number')
        redis_identities.append((parsed.hostname, parsed.port or 6379, unquote(parsed.username or '')))
    if len(redis_identities) != len(set(redis_identities)):
        errors.append('broker, session and monitor Redis ACL identities must be separate')

    for plane in ('TENANT', 'PLATFORM'):
        for suffix in ('ISSUER', 'INTERNAL_URL'):
            name = f'BI_{plane}_OIDC_{suffix}'
            parsed = parse(name, {'https'})
            if parsed and (parsed.username or parsed.password or parsed.query):
                errors.append(f'{name} must not contain credentials or query parameters')
        present(f'BI_{plane}_OIDC_CLIENT_ID')
        present(f'BI_{plane}_OIDC_CLIENT_SECRET')
    if env.get('BI_TENANT_OIDC_CLIENT_ID') == env.get('BI_PLATFORM_OIDC_CLIENT_ID'):
        errors.append('tenant and platform OIDC client IDs must be separate')
    if env.get('BI_TENANT_OIDC_CLIENT_SECRET') == env.get('BI_PLATFORM_OIDC_CLIENT_SECRET'):
        errors.append('tenant and platform OIDC client secrets must be separate')
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ingress-only', action='store_true', help='Only validate ingress/image shapes, never release readiness')
    args = parser.parse_args()
    failures = validate_release_environment()
    if not args.ingress_only:
        failures += validate_dependency_environment()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        sys.exit(1)
    print("PASS: configuration shapes only; NOT VERIFIED: cloud connectivity, credentials, MFA, storage, backups, scans or release readiness")
