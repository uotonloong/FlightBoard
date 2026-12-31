/* Personal, local public-page reader. Only normal rendered table and visible controls.
   No credentials, API replay, challenge solving, or retrying access-denied requests. */
const {chromium}=require(process.env.PLAYWRIGHT_ROOT);
const base='https://www.baiyunairport.com';
const dayAt=d=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(d);
const today=dayAt(new Date()),tomorrow=dayAt(new Date(Date.now()+86400000));
const maxLoads=Math.min(5,Math.max(1,Number(process.env.CAN_MAX_LOADS||5)));
const end=Date.now()+6*3600000;
const expectedOrigin=new URL(base).origin;
async function readDirection(b,dir){
  const p=await b.newPage(); let denied=false,loads=0,rows=[],tags=new Set(),date=today,complete=false;
  p.on('response',r=>{const u=new URL(r.url());if(u.origin===expectedOrigin&&u.pathname.includes('/byairport-flight/flight/')&&[401,403,429].includes(r.status()))denied=true});
  const capture=async()=>{
    if(denied)throw Error('Access or rate restriction');
    if(new URL(p.url()).origin!==expectedOrigin)throw Error('Unexpected navigation');
    const text=await p.locator('body').innerText();
    if(/确认你是人类|验证您是真人|请完成验证码|captcha|verify you are human|访问受限|访问过于频繁/i.test(text))throw Error('Challenge or restriction');
    const items=await p.locator('tr').evaluateAll(els=>els.filter(e=>e.getClientRects().length).map(e=>Array.from(e.querySelectorAll('td')).map(c=>c.innerText.trim())).filter(r=>r.length>=7&&/^\d{2}:\d{2}$/.test(r[0])));
    for(const r of items){
      const ts=Date.parse(date+'T'+r[0]+':00+08:00');
      const key=JSON.stringify([date,r]);
      if(!tags.has(key)){tags.add(key);rows.push({date,cells:r});}
      if(ts>end)complete=true;
    }
    return items.length;
  };
  try{
    let response=await p.goto(base+'/flight/'+dir,{waitUntil:'domcontentloaded',timeout:25000});loads++;
    if(!response)throw Error('Public page unavailable');
    if(response.status()>=400)throw Error('HTTP '+response.status());
    await p.locator('tr').nth(1).waitFor({timeout:15000});
    if(!(await capture()))throw Error('No visible flight rows');
    while(loads<maxLoads&&!complete){
      if(denied)throw Error('Access or rate restriction');
      const more=p.getByRole('button',{name:'加载更多',exact:true});
      if(await more.count()&&await more.isVisible()&&await more.isEnabled()){
        const before=await p.locator('tr').count();
        await p.waitForTimeout(1200);
        await more.click({timeout:5000});loads++;
        try{await p.waitForFunction(n=>document.querySelectorAll('tr').length>n,before,{timeout:8000});}catch{break;}
        await capture();
      } else if(date===today&&dayAt(new Date(end))===tomorrow){
        const next=p.getByRole('button',{name:'明天',exact:true});
        if(!await next.isVisible()||!await next.isEnabled())break;
        const before=await p.locator('tr').nth(1).innerText();
        await p.waitForTimeout(1200);await next.click({timeout:5000});loads++;
        try{await p.waitForFunction(v=>document.querySelectorAll('tr')[1]?.innerText!==v,before,{timeout:8000});}catch{break;}
        date=tomorrow;await capture();
      } else {complete=true;break;}
    }
    if(denied)throw Error('Access or rate restriction');
    return {rows,loads,complete};
  }finally{await p.close()}
}
(async()=>{const b=await chromium.launch({channel:'chrome',headless:true});try{
 const dep=await readDirection(b,'dep');
 const arr=await readDirection(b,'arr');
 console.log(JSON.stringify({fetched_at:Date.now()/1000,source:'CAN official',dep,arr}));
}finally{await b.close()}})().catch(e=>{console.error(String(e.message).slice(0,140));process.exitCode=1})
