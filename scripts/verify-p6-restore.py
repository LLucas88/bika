"""Read-only verification of the fixed disposable test restore target."""
import os
from core.observability.restore import verify_restored

if __name__ == '__main__':
    result = verify_restored(os.environ['ADMIN_DSN'])
    print(f"PASS: {result['tables_verified']} tables matched; RLS verified for {result['tenants_verified']} tenants")
