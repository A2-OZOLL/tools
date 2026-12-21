(()=>{
  'use strict';
  const get=id=>document.getElementById(id);
  if(location.protocol==='file:')get('back').href='../index.html';

  function selectText(el){
    const range=document.createRange(), selection=window.getSelection();
    range.selectNodeContents(el);
    el.focus({preventScroll:true});
    selection.removeAllRanges();
    selection.addRange(range);
    el.scrollIntoView({block:'nearest'});
  }

  // The original read-only prompt still works if the calculator is missing.
  const instructions=get('instructions'), prompt=instructions.querySelector('pre');
  const copyPrompt=get('copy-prompt'), promptStatus=get('prompt-status');
  let promptAttempt=0;
  instructions.open=false;
  copyPrompt.hidden=false;
  copyPrompt.onclick=async()=>{
    const attempt=++promptAttempt;
    try{
      await navigator.clipboard.writeText(prompt.textContent);
      if(attempt!==promptAttempt)return;
      get('manual-prompt').hidden=true;
      promptStatus.textContent='Copied. Paste into your open project.';
    }catch{
      if(attempt!==promptAttempt)return;
      instructions.open=true;
      get('manual-prompt').hidden=false;
      promptStatus.textContent='Use Copy on the selected prompt below.';
      selectText(prompt);
    }
  };

  const engine=globalThis.FirstFive;
  if(!Array.isArray(engine?.demo)||engine.demo.length!==11||
     typeof engine.analyze!=='function'||typeof engine.parse!=='function')return;

  const explorer=get('explorer'),display=get('display'),plot=get('plot'),source=get('source');
  const seconds=get('seconds'),jump=get('jump'),scrub=get('scrub'),timeError=get('time-error');
  const scenario=get('scenario-note');
  const file=get('csv'),restore=get('restore'),fileError=get('file-error');
  const copyQuestion=get('copy-question'),question=get('question'),manual=get('manual');
  const copyExample=get('copy-example'),linkStatus=get('link-status');
  const linkBox=get('manual-link'),linkText=get('example-url');
  // A cached page may predate the optional example-link controls.
  const exampleBase=document.querySelector('link[rel="canonical"]')?.href;
  const canShare=copyExample&&linkStatus&&linkBox&&linkText&&exampleBase;
  const status=get('question-status'),reading=get('reading'),drop=get('drop'),half=get('half');
  let points=null, report=null, own=false, revision=0, copyAttempt=0;

  // Fixed labels and numbers only. A file name, row or header never enters the DOM.
  const windowText=w=>w.seconds.join('–')+' s';
  const pct=n=>n+'%';
  const loss=r=>r.largest_drop_pp===0&&r.windows.length?'less than 0.01':String(r.largest_drop_pp);
  const unit=r=>r.largest_drop_pp===1?'percentage point':'percentage points';
  function labelDrop(r){
    if(!r.windows.length)return 'No drop between readings.';
    const intervals=r.windows.map(windowText).join(', ');
    return loss(r)+' '+unit(r)+' · '+intervals;
  }
  function describe(r){
    const values=r.surrounding_samples.map(s=>pct(s.still_playing_pct)+' at '+s.second+' s').join(' and ');
    return 'Result time '+r.scenario_s_since_join+' s after join. Still playing, '+values+'.';
  }
  function playtest(r){
    const label=own?'My aggregate data.':'Fictional data.';
    const largest=r.windows.length?'Largest drop '+labelDrop(r)+'.':'No drop between readings.';
    return label+' '+describe(r)+' '+largest+
      ' How would you privately time the first choice and first visible result from join on a fresh server and mid-round? Check waits separately. Do not assume who saw the result or why anyone left. No edits or uploads.';
  }

  function node(parent,name,attrs,text){
    const el=document.createElementNS('http://www.w3.org/2000/svg',name);
    for(const [key,value] of Object.entries(attrs))el.setAttribute(key,value);
    if(text!==undefined)el.textContent=text;
    parent.appendChild(el);
    return el;
  }
  function draw(){
    if(!report||display.hidden)return;
    const w=plot.clientWidth,h=plot.clientHeight;
    if(!w||!h)return;
    const pad=parseFloat(getComputedStyle(scrub.parentElement).marginLeft)+10, step=(w-2*pad)/10;
    const x=i=>pad+step*i, floor=h-12, y=i=>floor-points[i]*(floor-63);
    const barWidth=Math.min(36,step*.58,pad*2-2);
    const samples=report.surrounding_samples, selected=samples.map(s=>s.second/30);
    const svg=document.createDocumentFragment(),defs=node(svg,'defs',{});
    function gradient(id,top,bottom){
      const grad=node(defs,'linearGradient',{id,x1:0,x2:0,y1:0,y2:1});
      node(grad,'stop',{offset:'0%','stop-color':top});
      node(grad,'stop',{offset:'100%','stop-color':bottom});
    }
    gradient('other','#626a79','#343947');
    gradient('selected','#a8e6ff','#3674b8');
    for(const level of [63,(63+floor)/2,floor]){
      node(svg,'line',{x1:0,y1:level,x2:w,y2:level,class:'grid'});
    }
    // Bars represent actual samples only. The clock does not create a point on the curve.
    points.forEach((_,i)=>{
      const height=Math.max(1,floor-y(i));
      node(svg,'rect',{x:x(i)-barWidth/2,y:floor-height,width:barWidth,height,
        rx:Math.min(5,barWidth/4),class:selected.includes(i)?'selected':'other'});
    });
    for(const interval of report.windows){
      const [start,end]=interval.seconds.map(t=>x(t/30));
      node(svg,'path',{d:`M${start} ${floor+4}v4H${end}v-4`,class:'loss'});
    }
    // Space the two numeric labels independently of their true sample positions.
    const gap=Math.min(w*.35,Math.max(100,step*1.8)),edge=Math.min(w*.18,51);
    const center=selected.reduce((n,i)=>n+x(i),0)/selected.length;
    const span=selected.length===2?gap/2:0;
    const middle=Math.min(w-edge-span,Math.max(edge+span,center));
    samples.forEach((sample,j)=>{
      const i=selected[j],tx=middle+(j?span:-span),pinX=x(i),pinY=y(i);
      node(svg,'path',{d:`M${tx} 50 L${pinX} 57 V${pinY}`,class:'lead'});
      node(svg,'circle',{cx:pinX,cy:pinY,r:4.1,class:'pin'});
      node(svg,'text',{x:tx,y:27,'text-anchor':'middle',class:'value'},pct(sample.still_playing_pct));
      node(svg,'text',{x:tx,y:45,'text-anchor':'middle',class:'stamp'},sample.second+' s');
    });
    plot.replaceChildren(svg);
  }

  // Share only plain decimals that round-trip exactly through the calculator.
  // A number input can accept extra zeroes or silently round a long fraction.
  function decimal(value){
    if(value.length>340||!/^(?:\d+|\d*\.\d+)$/.test(value))return null;
    const n=Number(value);
    if(n>300||!Number.isFinite(n))return null;
    const [whole,fraction='']=value.split('.');
    const tail=fraction.replace(/0+$/,'');
    const normalized=(whole.replace(/^0+/,'')||'0')+(tail?'.'+tail:'');
    const [digits,exponent]=String(n).split('e-');
    const canonical=exponent?'0.'+'0'.repeat(Number(exponent)-1)+digits.replace('.',''):digits;
    return normalized===canonical?canonical:null;
  }
  function linkedTime(){
    const hash=location.hash;
    if(!hash.startsWith('#demo-'))return '165';
    const value=hash.slice(6);
    return decimal(value)===value?value:'165';
  }
  function exampleTime(){
    if(own||points!==engine.demo||!report||!seconds.validity.valid||
       report.scenario_s_since_join!==seconds.valueAsNumber)return null;
    return decimal(seconds.value);
  }
  let linkAttempt=0;
  function clearLink(){
    if(!canShare)return;
    linkAttempt++;
    linkStatus.textContent=linkText.textContent='';
    linkBox.hidden=true;
    copyExample.textContent='Copy example link';
    copyExample.hidden=copyExample.disabled=exampleTime()===null;
  }
  if(canShare)copyExample.onclick=async()=>{
    const value=exampleTime();
    if(value===null)return;
    clearLink();
    const attempt=linkAttempt, url=exampleBase+'#demo-'+value;
    try{
      await navigator.clipboard.writeText(url);
      if(attempt!==linkAttempt)return;
      copyExample.textContent='Link copied';
      linkStatus.textContent='Fictional example link copied.';
      setTimeout(()=>{if(attempt===linkAttempt)clearLink()},2200);
    }catch{
      if(attempt!==linkAttempt)return;
      linkText.textContent=url;
      linkBox.hidden=false;
      linkStatus.textContent='Use Copy on the selected link.';
      selectText(linkText);
    }
  };
  function forgetQuestion(){
    copyAttempt++;
    status.textContent=question.textContent='';
    manual.hidden=true;
  }
  function clearReading(){
    report=null;
    clearLink();
    display.hidden=half.hidden=true;
    copyQuestion.disabled=true;
    plot.replaceChildren();drop.replaceChildren();
    half.textContent=reading.textContent=get('interpretation').textContent='';
    forgetQuestion();
  }
  function update(){
    forgetQuestion();
    seconds.closest('.scenario').classList.toggle('precise',seconds.value.length>6);
    const n=seconds.valueAsNumber;
    const valid=Number.isFinite(n)&&n>=0&&n<=300&&seconds.validity.valid;
    seconds.setAttribute('aria-invalid',String(!valid));
    timeError.textContent=valid?'':'Enter 0 to 300 seconds from join.';
    jump.textContent=n===45?'Try 165 s':'Try 45 s';
    if(!valid||!points){clearReading();return}
    try{
      report=engine.analyze(points,n);
    }catch{
      clearReading();
      fileError.textContent='Unable to check these readings. Choose another total CSV or restore the demo.';
      restore.hidden=false;
      return;
    }
    copyQuestion.disabled=false;
    clearLink();
    display.hidden=false;
    scrub.value=String(n);
    scrub.setAttribute('aria-valuetext',n+' seconds after join');
    reading.textContent=describe(report);
    const strong=document.createElement('b');
    strong.textContent=report.windows.length?'Largest drop':'No drop';
    drop.replaceChildren(strong,document.createTextNode(report.windows.length?
      '  '+labelDrop(report):' between readings.'));
    get('interpretation').textContent=report.surrounding_samples.length===1?
      'One reading at this exact time. It cannot tell who saw the result.':
      'No reading at '+n+' s. The two samples cannot tell who saw the result.';
    half.hidden=false;
    half.textContent=report.first_at_or_below_half_s===null?
      'Every reading stays above 50% through 300 s.':
      'The first reading at or below 50% is at '+report.first_at_or_below_half_s+' s.';
    draw();
  }

  function clearPromptStatus(){
    promptAttempt++;
    promptStatus.textContent='';
    get('manual-prompt').hidden=true;
  }
  explorer.addEventListener('input',clearPromptStatus);
  explorer.addEventListener('click',clearPromptStatus);
  seconds.addEventListener('input',update);
  jump.onclick=()=>{seconds.value=seconds.valueAsNumber===45?'165':'45';update()};
  scrub.oninput=()=>{seconds.value=String(Math.round(scrub.valueAsNumber));update()};
  scrub.addEventListener('keydown',event=>{
    const up=['ArrowUp','ArrowRight'].includes(event.key);
    if(!up&&!['ArrowDown','ArrowLeft'].includes(event.key))return;
    event.preventDefault();
    seconds.value=String(Math.min(300,Math.max(0,seconds.valueAsNumber+(up?1:-1))));
    update();
  });
  copyQuestion.onclick=async()=>{
    if(!report)return;
    forgetQuestion();
    const attempt=copyAttempt, text=playtest(report);
    try{
      await navigator.clipboard.writeText(text);
      if(copyAttempt===attempt)status.textContent='Playtest question copied.';
    }catch{
      if(copyAttempt!==attempt)return;
      question.textContent=text;
      manual.hidden=false;
      status.textContent='Select Copy on your device.';
      selectText(question);
    }
  };

  function reset(time='165'){
    revision++;
    file.value='';fileError.textContent='';
    restore.hidden=true;own=false;
    source.textContent='Fictional data';
    scenario.textContent='A Roblox player picks a route. How soon after joining could the bridge open?';
    seconds.value=time;
    points=engine.demo;
    update();
  }
  function failed(message){
    source.textContent='No data loaded';
    fileError.textContent=message;
  }
  file.onchange=async()=>{
    const chosen=file.files[0];
    if(!chosen)return;
    file.value='';
    const ticket=++revision;
    points=null;own=false;
    clearReading();
    restore.hidden=false;
    scenario.textContent='Time the first visible result from join, including the wait before a player can choose.';
    fileError.textContent='';
    source.textContent='Reading locally…';
    if(!chosen.size)return failed('This file is empty. Choose a total CSV.');
    if(chosen.size>1024*1024)return failed('Choose a CSV no larger than 1 MiB.');
    let text;
    try{
      const bytes=await chosen.arrayBuffer();
      if(ticket!==revision)return;
      text=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
    }catch{
      if(ticket===revision)failed('Cannot read this file. Choose a UTF-8 CSV.');
      return;
    }
    try{
      points=engine.parse(text);
    }catch(error){
      // The local parser emits only fixed validation messages, never source data.
      failed(error instanceof Error?error.message:'Choose one total retention CSV.');
      return;
    }
    own=true;
    source.textContent='Your CSV';
    update();
  };
  restore.onclick=()=>{reset();seconds.focus({preventScroll:true})};
  // Incoming examples may change the fictional clock, never a local import,
  // including a pending read or a failed parse waiting for the user's choice.
  function followExample(){
    if(points!==engine.demo||own)return;
    if(location.hash&&!/^#demo(?:-|$)/.test(location.hash))return;
    seconds.value=linkedTime();
    update();
  }
  window.addEventListener('hashchange',followExample);
  window.addEventListener('pagehide',()=>reset());
  window.addEventListener('pageshow',event=>{if(event.persisted)followExample()});
  if('ResizeObserver' in window)new ResizeObserver(draw).observe(plot);
  else window.addEventListener('resize',draw);
  explorer.hidden=false;
  get('unavailable').hidden=true;
  reset(linkedTime());
})();
