import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {seal,open} from '../cloud_auth.mjs';
test('isolated synthetic session encrypts and authenticates',()=>{
 const k=crypto.randomBytes(32),text=JSON.stringify({fixture:true});
 const sealed=seal(text,k);assert.equal(open(sealed,k),text);assert.ok(!sealed.includes('fixture'));
 assert.throws(()=>open(sealed,crypto.randomBytes(32)));
 const x=JSON.parse(sealed);x.tag=Buffer.alloc(16).toString('base64');assert.throws(()=>open(JSON.stringify(x),k));
});
