-- PostgreSQL 17 requires SET membership to transfer the fixed function to its restricted owner.
SET LOCAL createrole_self_grant = 'set';
CREATE ROLE bi_secondary_order_writer NOLOGIN NOSUPERUSER NOBYPASSRLS;
SET LOCAL createrole_self_grant = '';
CREATE ROLE bi_secondary_order_runner NOLOGIN NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA bi_platform TO bi_secondary_order_writer,bi_secondary_order_runner;
GRANT USAGE ON SCHEMA bi TO bi_secondary_order_writer;
GRANT EXECUTE ON FUNCTION bi.current_tenant_uuid() TO bi_secondary_order_writer;
GRANT SELECT(id,is_active) ON bi.user_accounts TO bi_secondary_order_writer;
GRANT SELECT(user_id,status,platform_role) ON bi_platform.platform_admins TO bi_secondary_order_writer;
GRANT INSERT(actor_user_id,tenant_id,action,resource_type,resource_id,outcome,change_ticket)
    ON bi_platform.platform_audit_events TO bi_secondary_order_writer;
DO $permissions$
DECLARE
    tbl text;
    field text;
    read_scope uuid[] := ARRAY['3092753b-8a82-5ec3-b902-fef2958973cf','2527621e-f214-563d-974b-ef2065be60d5',
        'a486ada3-098a-5a63-8e0f-432fb593b9d5','6555f854-dcab-5c10-bc84-1a4dde565dd5','b2f2eb39-925f-573c-a0ff-8a71c774788c']::uuid[];
BEGIN
    FOREACH tbl IN ARRAY ARRAY['tenants','brands','tenant_memberships','roles','role_permissions','role_assignments'] LOOP
        field := CASE WHEN tbl='tenants' THEN 'id' ELSE 'tenant_id' END;
        EXECUTE format('GRANT SELECT,INSERT ON bi.%I TO bi_secondary_order_writer',tbl);
        EXECUTE format('CREATE POLICY secondary_order_read ON bi.%I FOR SELECT TO bi_secondary_order_writer
            USING (%I=bi.current_tenant_uuid() AND %I=ANY(%L::uuid[]))',tbl,field,field,read_scope);
        EXECUTE format('CREATE POLICY secondary_order_insert ON bi.%I FOR INSERT TO bi_secondary_order_writer
            WITH CHECK (%I=bi.current_tenant_uuid() AND %I=ANY(%L::uuid[]))',tbl,field,field,read_scope[4:5]);
    END LOOP;
END;
$permissions$;

-- Only the private platform approval service can issue a receipt. The database supplies its time.
CREATE TABLE bi_platform.secondary_workspace_approvals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_digest text NOT NULL CHECK (order_digest='6b883ad6127072d451875a421dce07b7dc5cbec85ef7ab0fd0575a4903fd15eb'),
    actor_id uuid NOT NULL REFERENCES bi.user_accounts(id),
    issued_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE bi_platform.secondary_workspace_completions (
    order_digest text PRIMARY KEY CHECK (order_digest='6b883ad6127072d451875a421dce07b7dc5cbec85ef7ab0fd0575a4903fd15eb'),
    approval_id uuid NOT NULL UNIQUE REFERENCES bi_platform.secondary_workspace_approvals(id),
    completed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
REVOKE ALL ON bi_platform.secondary_workspace_approvals,bi_platform.secondary_workspace_completions FROM PUBLIC;
GRANT INSERT(order_digest,actor_id) ON bi_platform.secondary_workspace_approvals TO bi_platform_admin;
GRANT SELECT ON bi_platform.secondary_workspace_approvals,bi_platform.secondary_workspace_completions TO bi_secondary_order_writer;
GRANT INSERT(order_digest,approval_id) ON bi_platform.secondary_workspace_completions TO bi_secondary_order_writer;

CREATE FUNCTION bi_platform.provision_secondary_workspace_pair() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $job$
DECLARE
    digest CONSTANT text := '6b883ad6127072d451875a421dce07b7dc5cbec85ef7ab0fd0575a4903fd15eb';
    ref record;
    target record;
    approval record;
    reader uuid;
    member_user uuid;
    member_id uuid;
    role_id_new uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(9000101,9000102);
    IF EXISTS (SELECT FROM bi_platform.secondary_workspace_completions WHERE order_digest=digest)
        THEN RAISE NOTICE 'ORDER_ALREADY_COMPLETED'; RETURN; END IF;
    SELECT s.id,s.actor_id INTO approval FROM bi_platform.secondary_workspace_approvals s
        JOIN bi_platform.platform_admins a ON a.user_id=s.actor_id
        JOIN bi.user_accounts u ON u.id=a.user_id
        WHERE s.order_digest=digest AND s.issued_at BETWEEN clock_timestamp()-interval '10 minutes' AND clock_timestamp()
          AND a.platform_role='platform_owner' AND a.status='active' AND u.is_active
        ORDER BY s.issued_at DESC LIMIT 1;
    IF NOT FOUND THEN RAISE EXCEPTION 'FRESH_PLATFORM_APPROVAL_REQUIRED'; END IF;

    FOR ref IN SELECT * FROM (VALUES
        ('3092753b-8a82-5ec3-b902-fef2958973cf'::uuid,'2b91f76d-85d2-5b5a-a7c7-f64cd2494dc5'::uuid),
        ('2527621e-f214-563d-974b-ef2065be60d5','8192d219-3c59-5dea-8486-383fb42bb76e'),
        ('a486ada3-098a-5a63-8e0f-432fb593b9d5','43aa7866-61c6-531b-919d-0bcdde80135b')
    ) v(tenant,brand) LOOP
        PERFORM set_config('app.tenant_id',ref.tenant::text,true);
        IF NOT EXISTS (SELECT FROM bi.tenants WHERE id=ref.tenant AND status='active')
            OR (SELECT count(*) FROM bi.brands WHERE tenant_id=ref.tenant AND status='active') <> 1
            OR NOT EXISTS (SELECT FROM bi.brands WHERE tenant_id=ref.tenant AND id=ref.brand AND status='active')
            OR (SELECT count(*) FROM bi.tenant_memberships WHERE tenant_id=ref.tenant AND status='active') <> 1
        THEN RAISE EXCEPTION 'REFERENCE_WORKSPACE_CHANGED'; END IF;
        SELECT m.user_id INTO STRICT member_user FROM bi.tenant_memberships m
            JOIN bi.user_accounts u ON u.id=m.user_id AND u.is_active
            JOIN bi.role_assignments a ON a.tenant_id=m.tenant_id AND a.membership_id=m.id
            JOIN bi.roles r ON r.tenant_id=a.tenant_id AND r.id=a.role_id
            JOIN bi.role_permissions p ON p.tenant_id=r.tenant_id AND p.role_id=r.id
            WHERE m.tenant_id=ref.tenant AND m.status='active'
            GROUP BY m.user_id
            HAVING count(*)=1 AND bool_and(r.role_key='isolated_reader' AND p.permission_key='data.query'
                                           AND a.scope_type='tenant' AND a.expires_at IS NULL);
        IF reader IS NOT NULL AND reader<>member_user THEN RAISE EXCEPTION 'REFERENCE_READER_CHANGED'; END IF;
        reader := member_user;
    END LOOP;

    FOR target IN SELECT * FROM (VALUES
        ('9000101','示例甲','6555f854-dcab-5c10-bc84-1a4dde565dd5'::uuid,'1970ecdb-5bea-5794-8ec3-6e90a2d46324'::uuid),
        ('9000102','示例乙','b2f2eb39-925f-573c-a0ff-8a71c774788c','dc41f717-ea5c-55d6-9311-cbf4ed7828ed')
    ) v(source_id,name,tenant,brand) LOOP
        PERFORM set_config('app.tenant_id',target.tenant::text,true);
        INSERT INTO bi.tenants(id,slug,display_name)
            VALUES (target.tenant,'isolated-'||target.source_id,target.name||'（隔离采集）');
        INSERT INTO bi.brands(id,tenant_id,brand_code,name) VALUES (target.brand,target.tenant,target.source_id,target.name);
        INSERT INTO bi.tenant_memberships(tenant_id,user_id,joined_at) VALUES(target.tenant,reader,now()) RETURNING id INTO member_id;
        INSERT INTO bi.roles(tenant_id,role_key,label) VALUES(target.tenant,'isolated_reader','品牌只读查询') RETURNING id INTO role_id_new;
        INSERT INTO bi.role_permissions(tenant_id,role_id,permission_key) VALUES(target.tenant,role_id_new,'data.query');
        INSERT INTO bi.role_assignments(tenant_id,membership_id,role_id,scope_type) VALUES(target.tenant,member_id,role_id_new,'tenant');
        INSERT INTO bi_platform.platform_audit_events(actor_user_id,tenant_id,action,resource_type,resource_id,outcome,change_ticket)
            VALUES(approval.actor_id,target.tenant,'secondary_workspaces.provision','brand',target.brand,'allowed',digest);
    END LOOP;
    INSERT INTO bi_platform.secondary_workspace_completions(order_digest,approval_id) VALUES(digest,approval.id);
END;
$job$;
REVOKE ALL ON FUNCTION bi_platform.provision_secondary_workspace_pair() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION bi_platform.provision_secondary_workspace_pair() TO bi_secondary_order_runner;
GRANT CREATE ON SCHEMA bi_platform TO bi_secondary_order_writer;
ALTER FUNCTION bi_platform.provision_secondary_workspace_pair() OWNER TO bi_secondary_order_writer;
REVOKE CREATE ON SCHEMA bi_platform FROM bi_secondary_order_writer;
REVOKE SET OPTION FOR bi_secondary_order_writer FROM CURRENT_USER;
CREATE ROLE bi_secondary_order_login LOGIN INHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;
GRANT bi_secondary_order_runner TO bi_secondary_order_login WITH ADMIN FALSE;
DO $connection$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO bi_secondary_order_login',current_database());
END;
$connection$;
