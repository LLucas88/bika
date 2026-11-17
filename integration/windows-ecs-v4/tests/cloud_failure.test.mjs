import test from 'node:test';
import assert from 'node:assert/strict';
import {sourceLoginRequired, safeSourceFailure,retryableSourceFailure} from '../cloud_failure.mjs';

test('recognize source login including query without emitting query', () => {
  assert.equal(sourceLoginRequired('https://xy.ele.me/login?redirect=private'), true);
  assert.equal(sourceLoginRequired('https://xy.ele.me/login/'), true);
  for (const u of ['https://xy.ele.me/report', 'https://other.invalid/login', 'invalid']) {
    assert.equal(sourceLoginRequired(u), false);
  }
});
test('only known error codes can enter top-level status', () => {
  assert.equal(safeSourceFailure('LOGIN_REQUIRED'), 'LOGIN_REQUIRED');
  assert.equal(safeSourceFailure('secret or response text'), 'COLLECTION_FAILED');
  assert.equal(safeSourceFailure(undefined), 'COLLECTION_FAILED');
});
test('report readiness may retry, confirmed login and brand denial cannot',()=>{
 assert.equal(retryableSourceFailure('LOGIN_OR_REPORT_NOT_READY'),true);
 for(const code of ['LOGIN_REQUIRED','APPROVED_BRAND_NOT_AVAILABLE','unknown'])assert.equal(retryableSourceFailure(code),false);
});

test('source permission denial is explicit and does not repeat a whole chunk',()=>{
 assert.equal(safeSourceFailure('SOURCE_QUERY_PERMISSION_DENIED'),'SOURCE_QUERY_PERMISSION_DENIED');
 assert.equal(retryableSourceFailure('SOURCE_QUERY_PERMISSION_DENIED'),false);
});
