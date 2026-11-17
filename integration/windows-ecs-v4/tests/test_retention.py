"""Technical retention fixtures; never business data or seven-day live evidence."""
import importlib.util
from pathlib import Path
import sys
import unittest
import json
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'deploy/identity'))
import retention


class RetentionTests(unittest.TestCase):
    def state(self):
        prefix='bi-isolated/'
        rows=[]
        objects={}
        for n,finished in [(1,100),(2,200),(3,300)]:
            clusters={}
            for label in ['facts','identity']:
                key=prefix+'base/'+label+'/'+str(n)+'.enc'
                objects[key]={'bytes':10}
                clusters[label]={'key':key,'system_id':label,'timeline':1,'segment_size':16777216,
                                 'start_segment':'0000000100000000%08X'%(n*2)}
            key=prefix+'catalog/'+str(n)+'.enc'
            objects[key]={'bytes':1}
            rows.append({'key':key,'completed_at':finished,'clusters':clusters})
        for label in ['facts','identity']:
            for n in range(2,10):
                objects[prefix+'wal/'+label+'/0000000100000000%08X.gz.enc'%n]={'bytes':1}
        return rows,objects

    def plan(self,rows=None,objects=None,cutoff=250):
        r,o=self.state()
        return retention.plan(rows or r,objects or o,cutoff,'bi-isolated/')

    def test_anchor_before_window_and_second_backup_retained(self):
        p=self.plan()
        self.assertEqual(p['anchor'],'bi-isolated/catalog/2.enc')
        self.assertIn('bi-isolated/base/facts/1.enc',p['delete'])
        self.assertNotIn('bi-isolated/base/facts/2.enc',p['delete'])
        self.assertNotIn('bi-isolated/wal/facts/000000010000000000000004.gz.enc',p['delete'])

    def test_short_history_never_deletes(self):
        self.assertEqual(self.plan(cutoff=50)['delete'],[])

    def test_keep_two_sets_when_all_old(self):
        self.assertEqual(self.plan(cutoff=400)['anchor'],'bi-isolated/catalog/2.enc')

    def test_missing_wal_blocks_all_deletion(self):
        r,o=self.state(); del o['bi-isolated/wal/facts/000000010000000000000005.gz.enc']
        with self.assertRaises(ValueError):self.plan(r,o)

    def test_timeline_change_blocks(self):
        r,o=self.state(); r[-1]['clusters']['facts']['timeline']=2
        with self.assertRaises(ValueError):self.plan(r,o)

    def test_cluster_reset_blocks(self):
        r,o=self.state(); r[-1]['clusters']['facts']['system_id']='new'
        with self.assertRaises(ValueError):self.plan(r,o)

    def test_missing_base_blocks(self):
        r,o=self.state(); del o[r[1]['clusters']['facts']['key']]
        with self.assertRaises(ValueError):self.plan(r,o)

    def test_unknown_objects_and_history_preserved(self):
        r,o=self.state()
        for k in ['bi-isolated/unknown.enc','bi-isolated/wal/facts/00000001.history.gz.enc']:
            o[k]={'bytes':1}
        p=self.plan(r,o)
        self.assertNotIn('bi-isolated/unknown.enc',p['delete'])
        self.assertNotIn('bi-isolated/wal/facts/00000001.history.gz.enc',p['delete'])

    def test_cross_prefix_catalog_rejected(self):
        r,o=self.state(); r[0]['clusters']['facts']['key']='other/base.enc'
        with self.assertRaises(ValueError):self.plan(r,o)

    def test_duplicate_catalog_alias_preserves_shared_base(self):
        r,o=self.state(); alias=dict(r[1],key='bi-isolated/catalog/alias.enc',completed_at=190)
        o[alias['key']]={'bytes':1}; r.append(alias)
        p=self.plan(r,o)
        self.assertNotIn(r[1]['clusters']['facts']['key'],p['delete'])

    def test_foreign_timeline_wal_blocks(self):
        r,o=self.state(); o['bi-isolated/wal/facts/000000020000000000000009.gz.enc']={'bytes':1}
        with self.assertRaises(ValueError):self.plan(r,o)

    def test_logical_dumps_keep_two_and_use_upload_time(self):
        r,o=self.state()
        for n in range(5):o['bi-isolated/logical/facts/%s.enc'%n]={'bytes':1,'uploaded_at':n*100}
        p=self.plan(r,o)
        self.assertIn('bi-isolated/logical/facts/1.enc',p['delete'])
        self.assertNotIn('bi-isolated/logical/facts/3.enc',p['delete'])

    def test_changed_object_aborts_before_delete(self):
        p=self.plan(); _,o=self.state()
        with patch.object(retention,'authenticated',return_value=(b'changed',{'etag':'new'})),patch.object(retention.ops,'request') as req:
            for v in o.values():v['etag']='old'
            with self.assertRaises(ValueError):retention.apply_deletes(p,o,'bi-isolated/')
            req.assert_not_called()

    def test_delete_failure_keeps_ledger_and_stops(self):
        import hashlib
        p=self.plan(); _,o=self.state()
        with tempfile.TemporaryDirectory(dir='.local/resilience-20261026') as folder:
            root=Path(folder)
            for v in o.values():v.update(etag='e',sha256=hashlib.sha256(b'x').hexdigest())
            original=json.dumps(o);(root/'uploads.json').write_text(original)
            with patch.object(retention.ops,'ROOT',root),patch.object(retention,'authenticated',return_value=(b'x',{'etag':'e'})),patch.object(retention.ops,'request',side_effect=RuntimeError('403')) as req:
                with self.assertRaises(RuntimeError):retention.apply_deletes(p,o,'bi-isolated/')
                self.assertEqual((root/'uploads.json').read_text(),original)
                self.assertEqual(req.call_count,1)
                self.assertIn('/catalog/',req.call_args[0][1])

    def test_only_confirmed_deletions_reduce_active_capacity(self):
        import hashlib
        p=self.plan(); _,o=self.state()
        with tempfile.TemporaryDirectory(dir='.local/resilience-20261026') as folder:
            root=Path(folder)
            for v in o.values():v.update(etag='e',sha256=hashlib.sha256(b'x').hexdigest())
            (root/'uploads.json').write_text(json.dumps(o))
            def request(method,key,**kwargs):
                if method=='HEAD':raise RuntimeError('OSS HTTP 404')
                return b'',{}
            with patch.object(retention.ops,'ROOT',root),patch.object(retention,'authenticated',return_value=(b'x',{'etag':'e'})),patch.object(retention.ops,'request',side_effect=request):
                deleted=retention.apply_deletes(p,o,'bi-isolated/')
            active=json.loads((root/'uploads.json').read_text())
            self.assertTrue(all(k not in active for k in deleted))
            self.assertTrue(all(k in active for k in p['protected']))
            self.assertEqual(len((root/'retention-deletions.jsonl').read_text().splitlines()),len(deleted))

    def test_delete_not_visible_keeps_receipt(self):
        import hashlib
        p=self.plan(); _,o=self.state()
        for v in o.values():v.update(etag='e',sha256=hashlib.sha256(b'x').hexdigest())
        with patch.object(retention,'authenticated',return_value=(b'x',{'etag':'e'})),patch.object(retention.ops,'request',return_value=(b'',{})):
            with self.assertRaisesRegex(ValueError,'still present'):retention.apply_deletes(p,o,'bi-isolated/')


if __name__=='__main__':unittest.main()
