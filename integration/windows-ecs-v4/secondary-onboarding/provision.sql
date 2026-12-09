\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL SERIALIZABLE;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
SELECT bi_platform.provision_secondary_workspace_pair();
COMMIT;
