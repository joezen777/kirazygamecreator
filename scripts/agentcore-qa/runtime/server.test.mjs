// No-cost tests for the AgentCore Runtime server: node --test scripts/agentcore-qa/runtime/server.test.mjs
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,writeFileSync,existsSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createApp,validateStart,harnessArgs,listen} from './server.mjs';

function fakeDeps(over={}){
  const calls={prepare:[],execute:[],upload:[]};
  let t=1_700_000_000_000,n=0;
  const deps={bucket:'example-bucket',runRoot:mkdtempSync(join(tmpdir(),'acqa-')),now:()=>t+=1000,newId:()=>`run-${++n}`,
    prepare:async ref=>{calls.prepare.push(ref);return {commit:'abc1234def'};},
    execute:async(args,{logFile})=>{calls.execute.push(args);const out=args[args.indexOf('--output')+1];
      writeFileSync(join(out,'harness-run.json'),JSON.stringify({counts:{INCOMPLETE:1},vision_usage:{calls:3}}));writeFileSync(logFile,'game-01: INCOMPLETE\n',{flag:'a'});return 0;},
    upload:async(dir,prefix)=>{calls.upload.push({dir,prefix});},...over};
  return {deps,calls};
}

test('validateStart rejects bad input and accepts a minimal start', () => {
  assert.deepEqual(validateStart({url:'https://example.com/'}),[]);
  assert.match(validateStart({url:'file:///etc/passwd'}).join(),/url/);
  assert.match(validateStart({url:'https://x/',games:0}).join(),/games/);
  assert.match(validateStart({url:'https://x/',games:11}).join(),/10 or fewer/);
  assert.match(validateStart({url:'https://x/',ref:'../../x'}).join(),/ref/);
  assert.match(validateStart({url:'https://x/',ref:'main; rm -rf /'}).join(),/ref/);
  assert.match(validateStart({url:'https://x/',model:'a b'}).join(),/model/);
});

test('harnessArgs maps only the given options to run.mjs flags', () => {
  assert.deepEqual(harnessArgs({url:'https://x/',games:2,max_steps:9,model:'m'},'/o'),
    ['qa-harness-agentcore-browser/run.mjs','--url','https://x/','--output','/o','--games','2','--max-steps','9','--model','m']);
});

test('start runs in the background, ping is HealthyBusy until done, results are uploaded, status reports DONE', async () => {
  const {deps,calls}=fakeDeps();
  let release;const gate=new Promise(r=>release=r);
  deps.execute=(orig=>async(...a)=>{await gate;return orig(...a);})(deps.execute);
  const app=createApp(deps);
  assert.equal(app.ping().status,'Healthy');
  const [code,job]=await app.invoke({action:'start',url:'https://example.com/',games:1,ref:'feature/main/x'});
  assert.equal(code,200);assert.equal(job.status,'RUNNING');assert.equal(job.s3_prefix,'s3://example-bucket/runs/run-1/');
  assert.equal(job.output,undefined,'local paths are not exposed');
  assert.equal(app.ping().status,'HealthyBusy');
  const [busy]=await app.invoke({action:'start',url:'https://example.com/'});
  assert.equal(busy,409,'one run per session');
  release();await app.jobs.get('run-1').done;
  assert.equal(app.ping().status,'Healthy');
  const [sc,st]=await app.invoke({action:'status',run_id:'run-1'});
  assert.equal(sc,200);assert.equal(st.status,'DONE');assert.equal(st.harness_commit,'abc1234def');
  assert.deepEqual(st.summary.counts,{INCOMPLETE:1});assert.equal(st.uploaded,true);
  assert.match(st.log_tail,/categorysolitaire feature\/main\/x @ abc1234def/);
  assert.deepEqual(calls.prepare,['feature/main/x']);
  assert.equal(calls.upload[0].prefix,'runs/run-1/');
  const status=JSON.parse(readFileSync(join(deps.runRoot,'run-1','status.json'),'utf8'));
  assert.equal(status.status,'DONE');
});

test('a harness failure or a prepare failure is FAILED with a reason, and still uploaded', async () => {
  const a=fakeDeps({execute:async()=>2});const appA=createApp(a.deps);
  await appA.invoke({action:'start',url:'https://x/'});await appA.jobs.get('run-1').done;
  const [,sa]=await appA.invoke({action:'status',run_id:'run-1'});
  assert.equal(sa.status,'FAILED');assert.match(sa.error,/exited 2 without harness-run.json/);assert.equal(a.calls.upload.length,1);
  const b=fakeDeps({prepare:async()=>{throw new Error('fatal: couldn\'t find remote ref nope');}});const appB=createApp(b.deps);
  await appB.invoke({action:'start',url:'https://x/',ref:'nope'});await appB.jobs.get('run-1').done;
  const [,sb]=await appB.invoke({action:'status',run_id:'run-1'});
  assert.equal(sb.status,'FAILED');assert.match(sb.error,/remote ref nope/);assert.equal(b.calls.execute.length,0);
});

test('unknown action / run id / missing bucket are reported', async () => {
  const {deps}=fakeDeps({upload:async()=>{throw new Error('RESULTS_BUCKET is not set');}});const app=createApp(deps);
  assert.equal((await app.invoke({action:'nope'}))[0],400);
  assert.equal((await app.invoke({action:'status',run_id:'x'}))[0],404);
  await app.invoke({action:'start',url:'https://x/'});await app.jobs.get('run-1').done;
  const [,s]=await app.invoke({action:'status',run_id:'run-1'});
  assert.equal(s.uploaded,false);assert.match(s.upload_error,/RESULTS_BUCKET/);
});

test('HTTP contract: GET /ping and POST /invocations on the listening server', async () => {
  const {deps}=fakeDeps();const server=listen(createApp(deps),0);
  await new Promise(r=>server.once('listening',r));const base=`http://127.0.0.1:${server.address().port}`;
  try{
    const ping=await (await fetch(`${base}/ping`)).json();
    assert.equal(ping.status,'Healthy');assert.equal(typeof ping.time_of_last_update,'number');
    const r=await fetch(`${base}/invocations`,{method:'POST',body:JSON.stringify({action:'start',url:'https://x/'})});
    assert.equal(r.status,200);assert.equal((await r.json()).status,'RUNNING');
    assert.equal((await fetch(`${base}/invocations`,{method:'POST',body:'{bad'})).status,400);
    assert.equal((await fetch(`${base}/nope`)).status,404);
  }finally{server.close();}
});
