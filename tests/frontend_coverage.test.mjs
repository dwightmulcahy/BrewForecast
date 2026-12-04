import { test } from 'node:test';
import assert from 'node:assert/strict';
import { measure, report } from '../scripts/check_frontend_coverage.mjs';

test('union of overlapping ranges excludes whitespace',()=>{
  assert.deepEqual(measure('a b c', [{start:0,end:3},{start:2,end:5}]), {total:3,executed:3,percent:100});
  assert.equal(measure('abc', []).percent,0);
  assert.equal(measure('', []).percent,0);
  for (const range of [{start:-1,end:2},{start:0,end:4},{start:2,end:1},{start:0.1,end:1}]) {
    assert.throws(()=>measure('abc',[range]),/Invalid/);
  }
});
test('missing files count as zero; multiple visits combine',()=>{
  const rows=report({'app.mjs':'abc','about.mjs':'xyz'},[
    {url:'http://localhost/app.mjs',text:'abc',ranges:[{start:0,end:1}]},
    {url:'http://localhost/app.mjs',text:'abc',ranges:[{start:1,end:3}]},
  ]);
  assert.equal(rows[0].percent,100);
  assert.equal(rows[1].percent,0);
  assert.throws(()=>report({'app.mjs':'abc'},[{url:'http://localhost/app.mjs',text:'old',ranges:[]}]),/mismatch/);
});

test('CDP nested unexecuted ranges override parent execution; visits union',()=>{
  const record={url:'http://localhost/app.mjs',source:'abcdefgh',functions:[
    {ranges:[{startOffset:0,endOffset:8,count:1},{startOffset:2,endOffset:6,count:0}]},
    {ranges:[{startOffset:3,endOffset:4,count:1}]},
  ]};
  assert.equal(report({'app.mjs':'abcdefgh'},[record])[0].executed,5);
  const other={...record,functions:[{ranges:[{startOffset:2,endOffset:6,count:1}]}]};
  assert.equal(report({'app.mjs':'abcdefgh'},[record,other])[0].percent,100);
});
