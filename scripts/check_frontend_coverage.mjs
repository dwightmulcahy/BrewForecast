// Chromium reports executed source ranges in UTF-16 offsets.
// Count non-whitespace source characters, including unexecuted files as zero.
// This is executed-source coverage, not a claim of JS branch or statement coverage.
import { readFile, readdir } from 'node:fs/promises';
import { basename, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

export function measure(source, ranges) {
  const covered = new Uint8Array(source.length);
  for (const {start, end} of ranges) {
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end < start || end > source.length) {
      throw new Error('Invalid browser coverage range');
    }
    covered.fill(1, start, end);
  }
  let total = 0, executed = 0;
  for (let i = 0; i < source.length; i++) {
    if (/\s/u.test(source[i])) continue;
    total++;
    executed += covered[i];
  }
  return {total, executed, percent:total ? 100 * executed / total : 0};
}

// Current Chromium coverage uses CDP source/functions, with nested zero-count
// ranges overriding their executed parents. Normalize each visit independently.
export function normalize(record) {
  if (typeof record.source !== 'string' || !Array.isArray(record.functions)) {
    if (typeof record.text !== 'string' || !Array.isArray(record.ranges)) throw new Error('Unsupported browser coverage format');
    return record;
  }
  const covered = new Uint8Array(record.source.length);
  const ranges = record.functions.flatMap(f => f.ranges).sort((a,b) =>
    (b.endOffset-b.startOffset)-(a.endOffset-a.startOffset) || b.count-a.count);
  for (const {startOffset:start,endOffset:end,count} of ranges) {
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end < start || end > covered.length || !Number.isFinite(count) || count < 0) throw new Error('Invalid CDP range');
    covered.fill(count > 0 ? 1 : 0,start,end);
  }
  const executed = [];
  for (let i=0;i<covered.length;) {
    if (!covered[i]) { i++; continue; }
    const start=i++;
    while (i<covered.length && covered[i]) i++;
    executed.push({start,end:i});
  }
  return {...record,text:record.source,ranges:executed};
}

export function report(sources, records) {
  records = records.map(normalize);
  return Object.entries(sources).map(([name, source]) => {
    const matches = records.filter(r => basename(new URL(r.url).pathname) === name);
    if (matches.some(r => r.text !== source)) throw new Error('Browser source mismatch: ' + name);
    return {name, ...measure(source, matches.flatMap(r => r.ranges))};
  });
}

export async function main() {
  const dir = 'dist/web';
  const names = (await readdir(dir)).filter(name => /\.(m?js)$/.test(name));
  if (!names.length) throw new Error('No production browser modules found');
  const sources = Object.fromEntries(await Promise.all(names.map(async name => [name, await readFile(dir+'/'+name,'utf8')])));
  const files = (await readdir('frontend-coverage')).filter(name => name.endsWith('.json'));
  const records = (await Promise.all(files.map(async name => JSON.parse(await readFile('frontend-coverage/'+name,'utf8'))))).flat();
  const rows = report(sources, records);
  let failed = false;
  for (const row of rows) {
    console.log(row.name + ': ' + row.percent.toFixed(2) + '% (' + row.executed + '/' + row.total + ' source characters)');
    if (row.percent < 91) failed = true;
  }
  if (failed) {
    console.error('Frontend executed-source coverage must reach at least 91% per module.');
    process.exitCode = 1;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) await main();
