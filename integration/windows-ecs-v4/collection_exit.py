"""An exited process cannot leave a current collection marked as running."""
def final_status(status, exit_code, checked_at):
    if not isinstance(status, dict) or status.get('status') != 'collecting':
        return status
    if status.get('test_only') is not True or type(exit_code) is not int:
        raise ValueError('unapproved_process_status')
    reason = 'CHUNK_TIMEOUT' if exit_code == 124 else 'CHUNK_TERMINATED' if exit_code in (137, 143) else 'COLLECTION_FAILED'
    return dict(status, status='blocked', error_code='CLOUD_CHUNK_FAILED',
                source_error_code=reason, collected=False, process_exit_code=exit_code,
                checked_at=checked_at)
