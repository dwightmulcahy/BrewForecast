import { test } from 'node:test';
import assert from 'node:assert/strict';
import { measure, report, missingSource } from '../scripts/check_frontend_coverage.mjs';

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

test('missing-source diagnostics retain exact UTF-16 locations and skip blank fragments',()=>{
  assert.deepEqual(missingSource('ab cd\n  xy z\n  ',[{start:0,end:2},{start:9,end:10}]),[
    {line:1,column:4,endColumn:6,text:'cd'},
    {line:2,column:3,endColumn:4,text:'x'},
    {line:2,column:6,endColumn:7,text:'z'},
  ]);
  assert.deepEqual(missingSource('a😀b',[{start:0,end:3}]),[
    {line:1,column:4,endColumn:5,text:'b'},
  ]);
  assert.deepEqual(missingSource(' \n\t',[]),[]);
  assert.throws(()=>missingSource('abc',[{start:0,end:9}]),/Invalid/);
});

test('detailed report uses normalized visit union without changing measured coverage',()=>{
  const source='abc def';
  const records=[
    {url:'http://localhost/app.mjs',source,functions:[{ranges:[
      {startOffset:0,endOffset:7,count:1},{startOffset:2,endOffset:7,count:0}]}]},
    {url:'http://localhost/app.mjs',text:source,ranges:[{start:4,end:6}]},
  ];
  const row=report({'app.mjs':source},records,{details:true})[0];
  assert.equal(row.executed,4);
  assert.deepEqual(row.missing,[{line:1,column:3,endColumn:4,text:'c'},{line:1,column:7,endColumn:8,text:'f'}]);
  assert.deepEqual(report({'app.mjs':source},records)[0],{name:'app.mjs',total:6,executed:4,percent:100*4/6});
});
