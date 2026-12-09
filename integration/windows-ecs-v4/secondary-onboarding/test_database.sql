-- Run only on a disposable fixture database that has the project schema.
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE test_secondary_job;
GRANT bi_secondary_order_runner TO test_secondary_job;
DO $test$
BEGIN
 IF has_table_privilege('test_secondary_job','bi.tenants','INSERT') OR
    has_function_privilege('bi_api','bi_platform.provision_secondary_workspace_pair()','EXECUTE') OR
    has_column_privilege('test_secondary_job','bi_platform.secondary_workspace_approvals','actor_id','INSERT')
 THEN RAISE EXCEPTION 'OVERPRIVILEGED_JOB'; END IF;
END;
$test$;
SET LOCAL ROLE test_secondary_job;
DO $test$
BEGIN
 PERFORM bi_platform.provision_secondary_workspace_pair();
 RAISE EXCEPTION 'ACCEPTED_WITHOUT_APPROVAL';
EXCEPTION WHEN raise_exception THEN IF SQLERRM <> 'FRESH_PLATFORM_APPROVAL_REQUIRED' THEN RAISE; END IF; END;
$test$;
RESET ROLE;
INSERT INTO bi.user_accounts(id,email,display_name) VALUES
 ('00000000-0000-4000-8000-000000000001','reader@test.invalid','reader'),
 ('00000000-0000-4000-8000-000000000002','owner@test.invalid','owner');
INSERT INTO bi_platform.platform_admins(user_id,platform_role) VALUES ('00000000-0000-4000-8000-000000000002','platform_owner');
DO $fixture$
DECLARE v record; r uuid; m uuid;
BEGIN
 FOR v IN SELECT * FROM (VALUES
 ('3092753b-8a82-5ec3-b902-fef2958973cf'::uuid,'2b91f76d-85d2-5b5a-a7c7-f64cd2494dc5'::uuid),
 ('2527621e-f214-563d-974b-ef2065be60d5','8192d219-3c59-5dea-8486-383fb42bb76e'),
 ('a486ada3-098a-5a63-8e0f-432fb593b9d5','43aa7866-61c6-531b-919d-0bcdde80135b')) f(t,b) LOOP
  INSERT INTO bi.tenants(id,slug,display_name) VALUES(v.t,v.t::text,'Fixture');
  INSERT INTO bi.brands(id,tenant_id,brand_code,name) VALUES(v.b,v.t,'ref','reference');
  INSERT INTO bi.tenant_memberships(tenant_id,user_id) VALUES(v.t,'00000000-0000-4000-8000-000000000001') RETURNING id INTO m;
  INSERT INTO bi.roles(tenant_id,role_key,label) VALUES(v.t,'isolated_reader','test reader') RETURNING id INTO r;
  INSERT INTO bi.role_permissions VALUES(v.t,r,'data.query');
  INSERT INTO bi.role_assignments(tenant_id,membership_id,role_id,scope_type) VALUES(v.t,m,r,'tenant');
 END LOOP;
END;
$fixture$;
INSERT INTO bi_platform.secondary_workspace_approvals(order_digest,actor_id,issued_at) VALUES
 ('6b883ad6127072d451875a421dce07b7dc5cbec85ef7ab0fd0575a4903fd15eb','00000000-0000-4000-8000-000000000002',now()-interval '1 day');
SET LOCAL ROLE test_secondary_job;
DO $test$
BEGIN
 PERFORM bi_platform.provision_secondary_workspace_pair();
 RAISE EXCEPTION 'ACCEPTED_EXPIRED_APPROVAL';
EXCEPTION WHEN raise_exception THEN IF SQLERRM <> 'FRESH_PLATFORM_APPROVAL_REQUIRED' THEN RAISE; END IF; END;
$test$;
RESET ROLE;
SET LOCAL ROLE bi_platform_admin;
INSERT INTO bi_platform.secondary_workspace_approvals(actor_id,order_digest)
 SELECT user_id,'6b883ad6127072d451875a421dce07b7dc5cbec85ef7ab0fd0575a4903fd15eb' FROM bi_platform.platform_admins WHERE status='active' AND platform_role='platform_owner';
RESET ROLE;
INSERT INTO bi.tenants(slug,display_name) VALUES('isolated-9000102','fixture collision');
SET LOCAL ROLE test_secondary_job;
DO $test$
BEGIN
 PERFORM bi_platform.provision_secondary_workspace_pair();
 RAISE EXCEPTION 'ACCEPTED_COLLISION';
EXCEPTION WHEN unique_violation THEN NULL; END;
$test$;
RESET ROLE;
DO $test$ BEGIN
 IF EXISTS(SELECT FROM bi.tenants WHERE slug='isolated-9000101') THEN RAISE EXCEPTION 'PARTIAL_COMMIT'; END IF;
END; $test$;
DELETE FROM bi.tenants WHERE display_name='fixture collision';
SET LOCAL ROLE test_secondary_job;
SELECT bi_platform.provision_secondary_workspace_pair();
SELECT bi_platform.provision_secondary_workspace_pair();
RESET ROLE;
DO $test$
BEGIN
 IF (SELECT count(*) FROM bi_platform.secondary_workspace_completions)<>1
 OR (SELECT count(*) FROM bi_platform.platform_audit_events WHERE action='secondary_workspaces.provision')<>2
 OR (SELECT count(*) FROM bi.tenants t JOIN bi.brands b ON b.tenant_id=t.id
       JOIN bi.tenant_memberships m ON m.tenant_id=t.id JOIN bi.role_assignments a ON a.tenant_id=t.id AND a.membership_id=m.id
       JOIN bi.role_permissions p ON p.tenant_id=t.id AND p.role_id=a.role_id
       WHERE t.slug IN('isolated-9000102','isolated-9000101') AND a.scope_type='tenant' AND p.permission_key='data.query'
       AND m.user_id='00000000-0000-4000-8000-000000000001')<>2
 THEN RAISE EXCEPTION 'WORKSPACE_OR_AUDIT_MISMATCH'; END IF;
END;
$test$;
ROLLBACK;
