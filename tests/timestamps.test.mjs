import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';

test('timestamps use the browser or process local zone without changing date-only values',()=>{
  const script = `import {formatTimestamp as fmt} from './src/timestamps.mjs';
    console.log(JSON.stringify([
      fmt('2026-12-06T19:59:46.562519+00:00'),
      fmt('2026-12-07T03:00:00Z'),
      fmt('2026-12-06'),
      fmt(null),
      fmt('invalidT00:00Z')
    ]));`;
  const run=spawnSync(process.execPath,['--input-type=module','-e',script],
    {encoding:'utf8',env:{...process.env,TZ:'America/Costa_Rica'}});
  assert.equal(run.status,0,run.stderr);
  assert.deepEqual(JSON.parse(run.stdout),[
    'Dec 6, 2026, 1:59:46 PM','Dec 6, 2026, 9:00:00 PM','2026-12-06','Unavailable','Unavailable'
  ]);
  const utc=spawnSync(process.execPath,['--input-type=module','-e',script],
    {encoding:'utf8',env:{...process.env,TZ:'UTC'}});
  assert.equal(utc.status,0,utc.stderr);
  assert.equal(JSON.parse(utc.stdout)[0],'Dec 6, 2026, 7:59:46 PM');
});
