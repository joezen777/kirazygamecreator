// AgentCore Runtime container for the categorysolitaire `qa-harness-agentcore-browser/` variant (PLATFORM half).
// Contract (Amazon Bedrock AgentCore Runtime, HTTP protocol): listen on 0.0.0.0:8080, POST /invocations, GET /ping.
//   {"action":"start","url":"https://...","games":1,"max_steps":300,"max_seconds":1500,"device":"iphone-15-pro",
//    "input":"tap","model":"<bedrock model id>","ref":"main"}  -> {"run_id","status":"RUNNING","s3_prefix"}
//   {"action":"status","run_id":"..."}                        -> {"status":"RUNNING|DONE|FAILED",...}
// A run is long (minutes), so it runs in the background; /ping answers HealthyBusy meanwhile so the session is not
// reaped as idle. Status calls must use the same runtimeSessionId as the start call (same microVM).
// The GAME half is fetched from categorysolitaire at `ref` before each run (the commit is recorded); results go to
// s3://$RESULTS_BUCKET/runs/<run_id>/. Credentials: the runtime execution role (default chain).
import http from 'node:http';
import {spawn,execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {mkdir,readdir,readFile,writeFile,appendFile} from 'node:fs/promises';
import {join,relative,extname} from 'node:path';
import {randomBytes} from 'node:crypto';
import {fileURLToPath} from 'node:url';

const pexec=promisify(execFile);
const CONTENT_TYPES={'.png':'image/png','.json':'application/json','.jsonl':'application/x-ndjson','.html':'text/html',
  '.csv':'text/csv','.log':'text/plain','.txt':'text/plain'};
const REF_RE=/^[A-Za-z0-9._/-]{1,100}$/;

export function validateStart(body){
  const errors=[];
  if(typeof body.url!=='string'||!/^https?:\/\/[^\s]+$/.test(body.url))errors.push('url must be an http(s) URL the AgentCore browser can reach');
  for(const k of ['games','max_steps','max_seconds'])if(body[k]!==undefined&&!(Number.isInteger(body[k])&&body[k]>0))errors.push(`${k} must be a positive integer`);
  if(body.games>10)errors.push('games must be 10 or fewer');
  if(body.max_seconds>7200)errors.push('max_seconds must be 7200 or fewer (per game)');
  for(const k of ['device','input','model'])if(body[k]!==undefined&&!(typeof body[k]==='string'&&/^[A-Za-z0-9._:-]{1,120}$/.test(body[k])))errors.push(`${k} has unexpected characters`);
  if(body.ref!==undefined&&!(typeof body.ref==='string'&&REF_RE.test(body.ref)&&!body.ref.includes('..')))errors.push('ref must be a branch, tag or commit name');
  return errors;
}

export function harnessArgs(body,output){
  const args=['qa-harness-agentcore-browser/run.mjs','--url',body.url,'--output',output];
  const map={games:'--games',max_steps:'--max-steps',max_seconds:'--max-seconds',device:'--device',input:'--input',model:'--model'};
  for(const [k,flag] of Object.entries(map))if(body[k]!==undefined)args.push(flag,String(body[k]));
  return args;
}

// deps: {prepare(ref)->{commit}, execute(args,{cwd,logFile})->exitCode, upload(dir,prefix), now(), newId()}
export function createApp(deps){
  const jobs=new Map();let lastChange=deps.now();
  const busy=()=>[...jobs.values()].some(j=>j.status==='RUNNING');
  const touch=()=>{lastChange=deps.now();};

  async function runJob(job,body){
    try{
      await mkdir(job.output,{recursive:true});
      const log=join(job.output,'run.log');
      const {commit}=await deps.prepare(body.ref||'main');job.harness_commit=commit;
      await appendFile(log,`categorysolitaire ${body.ref||'main'} @ ${commit}\n`);
      job.exit_code=await deps.execute(harnessArgs(body,job.output),{logFile:log});
      try{job.summary=JSON.parse(await readFile(join(job.output,'harness-run.json'),'utf8'));}catch{job.summary=null;}
      job.status=job.exit_code===0&&job.summary?'DONE':'FAILED';
      if(job.status==='FAILED')job.error=job.summary?`harness exited ${job.exit_code}`:`harness exited ${job.exit_code} without harness-run.json (see run.log)`;
    }catch(e){job.status='FAILED';job.error=`${e.name}: ${e.message}`;}
    job.ended=new Date(deps.now()).toISOString();
    try{
      await writeFile(join(job.output,'status.json'),JSON.stringify(publicJob(job),null,2));
      await deps.upload(job.output,job.prefix);job.uploaded=true;
    }catch(e){job.uploaded=false;job.upload_error=`${e.name}: ${e.message}`;}
    touch();
  }

  function publicJob(j){
    const {output,...rest}=j;return rest;
  }

  async function invoke(body){
    if(!body||typeof body!=='object')return [400,{error:'JSON object body required'}];
    if(body.action==='start'){
      const errors=validateStart(body);if(errors.length)return [400,{error:errors.join('; ')}];
      if(busy())return [409,{error:'a run is already in progress in this session; poll it or use a new runtimeSessionId',running:[...jobs.values()].filter(j=>j.status==='RUNNING').map(j=>j.run_id)}];
      const run_id=deps.newId();
      const job={run_id,status:'RUNNING',url:body.url,ref:body.ref||'main',started:new Date(deps.now()).toISOString(),
        prefix:`runs/${run_id}/`,s3_prefix:`s3://${deps.bucket}/runs/${run_id}/`,output:join(deps.runRoot,run_id)};
      jobs.set(run_id,job);touch();
      job.done=runJob(job,body);Object.defineProperty(job,'done',{enumerable:false});
      return [200,publicJob(job)];
    }
    if(body.action==='status'){
      const j=jobs.get(body.run_id);
      if(!j)return [404,{error:`unknown run_id in this session (${jobs.size} known); status must use the start call's runtimeSessionId`}];
      let tail='';try{tail=(await readFile(join(j.output,'run.log'),'utf8')).split('\n').slice(-6).join('\n');}catch{}
      return [200,{...publicJob(j),log_tail:tail}];
    }
    return [400,{error:'action must be "start" or "status"'}];
  }

  const ping=()=>({status:busy()?'HealthyBusy':'Healthy',time_of_last_update:Math.floor(lastChange/1000)});
  return {invoke,ping,jobs};
}

// ---- real dependencies (container)
export function realDeps(env=process.env){
  const repo=env.CS_REPO||'/opt/cs';
  const bucket=env.RESULTS_BUCKET;
  let s3;
  return {
    bucket,runRoot:env.RUN_ROOT||'/tmp/runs',now:()=>Date.now(),
    newId:()=>`${new Date().toISOString().replace(/[-:]/g,'').replace(/\..*/,'')}-${randomBytes(4).toString('hex')}`,
    async prepare(ref){
      await pexec('git',['-C',repo,'fetch','--quiet','--depth','1','origin',ref],{timeout:120000});
      await pexec('git',['-C',repo,'checkout','--quiet','--force','FETCH_HEAD'],{timeout:60000});
      const {stdout}=await pexec('git',['-C',repo,'rev-parse','HEAD']);return {commit:stdout.trim()};
    },
    execute(args,{logFile}){
      return new Promise(resolve=>{
        const child=spawn(process.execPath,args,{cwd:repo,env:{...env,QA_PYTHON:env.QA_PYTHON||'/opt/venv/bin/python'},stdio:['ignore','pipe','pipe']});
        const write=chunk=>{appendFile(logFile,chunk).catch(()=>{});process.stdout.write(chunk);};
        child.stdout.on('data',write);child.stderr.on('data',write);
        child.on('error',e=>{write(`spawn error: ${e.message}\n`);resolve(127);});
        child.on('close',code=>resolve(code??1));
      });
    },
    async upload(dir,prefix){
      if(!bucket)throw new Error('RESULTS_BUCKET is not set');
      if(!s3){const m=await import('@aws-sdk/client-s3');s3={client:new m.S3Client({}),Put:m.PutObjectCommand};}
      const walk=async d=>(await Promise.all((await readdir(d,{withFileTypes:true})).map(e=>e.isDirectory()?walk(join(d,e.name)):[join(d,e.name)]))).flat();
      for(const file of await walk(dir)){
        await s3.client.send(new s3.Put({Bucket:bucket,Key:prefix+relative(dir,file),Body:await readFile(file),
          ContentType:CONTENT_TYPES[extname(file)]||'application/octet-stream'}));
      }
    },
  };
}

export function listen(app,port=8080){
  const server=http.createServer(async(req,res)=>{
    const send=(code,obj)=>{res.writeHead(code,{'Content-Type':'application/json'});res.end(JSON.stringify(obj));};
    try{
      if(req.method==='GET'&&req.url==='/ping')return send(200,app.ping());
      if(req.method==='POST'&&req.url==='/invocations'){
        let raw='';for await(const chunk of req){raw+=chunk;if(raw.length>65536)return send(413,{error:'payload too large'});}
        let body;try{body=JSON.parse(raw||'{}');}catch{return send(400,{error:'invalid JSON'});}
        const [code,obj]=await app.invoke(body);return send(code,obj);
      }
      send(404,{error:'not found'});
    }catch(e){send(500,{error:`${e.name}: ${e.message}`});}
  });
  server.listen(port,'0.0.0.0');return server;
}

if(process.argv[1]===fileURLToPath(import.meta.url)){
  listen(createApp(realDeps()));
  console.log('kirazy-qa runtime listening on :8080');
}
