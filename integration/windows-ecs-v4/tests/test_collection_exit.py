from collection_exit import final_status
def test_interrupted_process_is_not_left_collecting():
 s={'status':'collecting','test_only':True,'brand':'演示品牌丙','run_id':'fixture-run'}
 for code,reason in [(143,'CHUNK_TERMINATED'),(137,'CHUNK_TERMINATED'),(124,'CHUNK_TIMEOUT'),(2,'COLLECTION_FAILED'),(0,'COLLECTION_FAILED')]:
  x=final_status(s,code,'2026-11-17T00:00:00Z')
  assert x['status']=='blocked' and x['source_error_code']==reason and x['process_exit_code']==code
  assert x['run_id']==s['run_id'] and x['collected'] is False
 assert s['status']=='collecting'
def test_existing_auth_failure_or_export_is_not_overwritten():
 for s in [{'status':'exported','test_only':True},{'status':'blocked','error_code':'LOGIN_REQUIRED'},{},None]:
  assert final_status(s,143,'2026-11-17T00:00:00Z') is s
