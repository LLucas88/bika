export function sourceLoginRequired(url) {
  try {
    const u = new URL(url);
    return u.protocol === 'https:' && u.hostname === 'xy.ele.me' && /^\/login\/?$/.test(u.pathname);
  } catch { return false; }
}

export function safeSourceFailure(code) {
  return new Set(['LOGIN_REQUIRED', 'LOGIN_OR_REPORT_NOT_READY', 'CHUNK_TIMEOUT', 'CHUNK_TERMINATED',
    'APPROVED_BRAND_NOT_AVAILABLE', 'COLLECTION_HAS_FAILED_TABS', 'SOURCE_SCHEMA_MISMATCH',
    'SOURCE_QUERY_PERMISSION_DENIED', 'COLLECTION_FAILED', 'pagination_example_unavailable',
    'pagination_template_unobserved']).has(code) ? code : 'COLLECTION_FAILED';
}

export function retryableSourceFailure(code) {
  // A report readiness timeout is ambiguous; permit the existing single retry.
  // An explicit login redirect or missing approved brand still stops immediately.
  return ['COLLECTION_HAS_FAILED_TABS', 'COLLECTION_FAILED', 'SOURCE_SCHEMA_MISMATCH', 'LOGIN_OR_REPORT_NOT_READY', 'CHUNK_TIMEOUT', 'CHUNK_TERMINATED'].includes(code);
}
