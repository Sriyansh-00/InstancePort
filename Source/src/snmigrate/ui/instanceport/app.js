const $ = (s) => document.querySelector(s),
  esc = (v) =>
    String(v)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll('"', "&quot;"),
  fmt = (n) => n.toLocaleString("en-US");
const pages = [
    "Dashboard",
    "New Migration",
    "Migration History",
    "Logs",
    "Settings",
  ],
  steps = ["Connections", "Tables", "Validation", "Configuration", "Review"];
const paths = [
  "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  "M3 7h18l-5-5M21 17H3l5 5",
  "M3 12a9 9 0 1 0 3-7L3 8 M3 3v5h5 M12 7v5l4 2",
  "M4 5h16M4 12h16M4 19h12",
  "M3 6h18M3 18h18M8 3v6M16 15v6",
];
$("nav").innerHTML = pages
  .map(
    (p, i) =>
      `<button onclick="go(${i})"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="${paths[i]}"/></svg>${p}</button>`,
  )
  .join("");
const tag = (s) =>
  `<span class="tag ${["Completed", "Compatible", "Verified"].includes(s) ? "good" : ["Sign-in rejected", "Table access rejected", "Partial", "Blocked", "References missing", "Stopped", "Error", "Failed"].includes(s) ? "bad" : ""}">${s}</span>`;
const button = (text, action, kind = "", off = false) =>
  `<button class="${kind}" onclick="${action}" ${off ? "disabled" : ""}>${text}</button>`;
const stats = (o) =>
  '<div class="stats">' +
  Object.entries(o)
    .map(([k, v]) => `<div><small>${k}</small><b>${fmt(v)}</b></div>`)
    .join("") +
  "</div>";
const table = (cols, rows) =>
  '<div class="scroll"><table><thead><tr>' +
  cols.map((c) => "<th>" + c + "</th>").join("") +
  "</tr></thead><tbody>" +
  rows
    .map((r) => "<tr>" + r.map((c) => "<td>" + c + "</td>").join("") + "</tr>")
    .join("") +
  "</tbody></table></div>";
const select = (opts, val, action) =>
  `<select onchange="${action}">${opts.map((x) => `<option ${x === val ? "selected" : ""}>${x}</option>`).join("")}</select>`;
const tick = (text, val, action) =>
  `<label><input type="checkbox" ${val ? "checked" : ""} onchange="${action}"> ${text}</label>`;
function dashboard() {
  return (
    stats({
      "Total runs": runs.length,
      Completed: runs.filter((r) => r.state === "Completed").length,
      Partial: runs.filter((r) => r.state === "Partial").length,
      Stopped: runs.filter((r) => r.state === "Stopped").length,

    }) +
    `<section class="hero"><div class="row"><div><small>${active ? "ACTIVE MIGRATION" : "MIGRATION WORKSPACE"}</small><h2>${active ? esc(active.label) : "Move records between instances"}</h2><p>${active ? active.progress + "% · " + active.state : "Compare fields and references before copying records."}</p></div>${button(active ? "View progress →" : "New migration →", "go(1)")}</div><div class="flow"><b>${esc(hosts[0]||"Source instance")}</b>→<b>${esc(hosts[1]||"Target instance")}</b></div></section>
 <section><div class="row"><h2>Recent migrations</h2>${button("View history →", "go(2)", "link")}</div>${jobList(runs.slice(0, 4))}</section><div class="grid">${hosts.map((h, i) => `<section><div class="row"><h3>${i ? "Target" : "Source"} instance</h3>${tag(checks[i]?.[0] || "Not tested")}</div><p>${esc(h)}</p></section>`).join("")}</div>`
  );
}

let diffs=[],discovery=[],extra={},since='',report=[],reportTitle='';
function dateChange(value){since=value?value.replace('T',' ')+':00':'';clearRows();render()}
function discover(){clearRows();discovery=[];extra={};work('discover',{tables:[...chosen]})}
function addField(i,on){
 const [t,k]=discovery[i];extra[t]=(extra[t]||[]).filter(v=>v!==k);
 if(on)extra[t].push(k);clearRows();render()
}
function fieldsPanel(){
 if(!discovery.length)return '';
 return '<details open><summary>Field comparison · '+discovery.length+' fields</summary><p>Select compatible custom fields to add to the standard mapping.</p>'+
 table(['Table','Field','Source','Target','Differences','Include'],discovery.map(([t,k,a,b,d,ok],i)=>[esc(t),esc(k),esc(a),esc(b),esc(d),ok?tick('',(extra[t]||[]).includes(k),'addField('+i+',this.checked)'):'']))+'</details>'
}
let callerInfo={},callerChoices={};
function changes(i){
 const data=Object.entries(diffs[i]||{});
 return data.length?'<details><summary>Compare '+data.length+' fields</summary>'+table(['Field','Current target','Proposed value'],data.map(([k,pair])=>[esc(k),...pair.map(esc)]))+'</details>':''
}
function historyAction(cmd){
 report=[];work(cmd,{key:runs[detail].id})
}
function pauseRun(el){
 let paused=el.textContent==='Pause';
 send(paused?'pause':'continue');el.textContent=paused?'Continue':'Pause';
 $('#pauseNote').textContent=paused?'Pausing at the next request boundary.':'Working…'
}
let remember=false;
let api,page=0,step=0,hosts=[],users=[],tested=[false,false],checks=[],checkNames=[],tables={},chosen=new Set(),files=false,rows=[],picked=new Set(),status=[],ready=[],policy='review',overrides={},runs=[],logs=[],message='',busy='',active=null,detail=-1;
const policies={review:'Manual review',target:'Keep target',source:'Use source',latest:'Keep newer target or review'};
const send=(cmd,data={})=>api.request(JSON.stringify({cmd,...data}));
const btn=(text,handler,disabled=false)=>button(text,handler,'primary',disabled);
const route=()=>hosts.map(esc).join(' → ');
function go(i){report=[];page=i;detail=-1;message='';render()}
function jump(i){step=i;message='';render()}
function work(cmd,data={}){
 if(busy)return;
 busy=cmd;message='Working…';logs.unshift(new Date().toLocaleTimeString()+' · '+cmd+' started');
 render();send(cmd,data);
}
function receive(raw){
 const x=JSON.parse(raw);
 if(x.cmd==='progress'){message=x.message;$('#notice').textContent=message;return}
 busy='';message=x.error||'';
 if(x.history)runs=x.history;
 if(x.cmd==='init'){
   hosts=x.profiles.map(p=>p[0]);users=x.profiles.map(p=>p[1]);tables=x.tables;archives=x.archives||{};checkNames=x.checks;
   window.studioReady=true;
 }else{
   logs.unshift(new Date().toLocaleTimeString()+' · '+x.cmd+' · '+(message||'Finished'));
   if(x.cmd==='run' && x.error && !x.history){
     ready=[];step=3;page=1;
   }else if(x.cmd==='run'){report=[];
     clearRows();step=0;page=2;detail=runs.length?0:-1;
   }else if(!x.error){
     if(x.catalog){catalog=x.catalog;message=Object.keys(catalog).length+' source matches (up to 100). Select a result below.'}
     if(x.exported)message=x.exported+' source records exported to JSON.';
     if(x.cmd==='purge'){detail=-1}
     if(x.report){report=x.report;reportTitle=x.cmd==='related'?'Related records':x.cmd==='audit'?'Reconciliation':'Recovery plan'}
     if(x.cmd==='resume'){
       const saved=runs[detail]||{};
       clearRows();rows=x.rows;picked=new Set(rows.map((_,i)=>i));
       chosen=new Set(rows.map(r=>r[0]).filter(t=>t!=='sys_attachment'));
       files=rows.some(r=>r[0]==='sys_attachment');
       extra=Object.fromEntries(Object.entries(saved.extra||{}).filter(([k])=>Object.hasOwn(tables,k)));discovery=[];since='';
       page=1;step=1;detail=-1;message='Unsent rows loaded. Review and preview again.'
     }
     if(x.cmd==='discover'){discovery=x.discovery}
     if(x.cmd==='connect'){
       catalog={};term='';hosts=x.profiles.map(p=>p[0]);users=x.profiles.map(p=>p[1]);checks=x.checks;tested=checks.map(a=>['Checks passed','Limited access'].includes(a[0]));
       message=connectionSummary(x.ok);
     }
     if(x.cmd==='load'){rows=x.rows;message=rows.length?rows.length+' rows loaded. Select records and files to preview.':'No visible rows. Check data and permissions.'}
     if(x.cmd==='preview'){callerInfo=x.callers||{};report=[];diffs=x.diffs;status=x.status;ready=x.ready;step=step===3?4:2}
   }
 }
 render();
}
function clearRows(){callerInfo={};callerChoices={};report=[];rows=[];picked.clear();status=[];ready=[];diffs=[];overrides={};policy='review'}
function connectionSummary(ok){
 if(ok)return 'Both connections verified. Review table access below.';
 return checks.map(([status],i)=>{
   const side=i?'Target':'Source';
   if(status==='Sign-in rejected')return side+' rejected sign-in (401) at '+hosts[i];
   return side+' - '+status;
 }).join(' / ')
}
function inspectInstance(raw){
 const value=raw.trim().toLowerCase();
 const address=value.match(/^https:\/\/([^/?#]+)(?:[/?#][\s\S]*)?$/);
 const name=address?address[1]:value.replace(/\/$/,'');
 const valid=/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
 const suffix='.service-now.com';
 if(name.endsWith(suffix)&&valid.test(name.slice(0,-suffix.length)))return {host:name};
 if(valid.test(name)&&(!address||value==='https://'+name||value==='https://'+name+'/'))return {host:name+suffix};
 const prefix=name.slice(0,-'service-now.com'.length);
 if(name.endsWith('service-now.com')&&valid.test(prefix)){
   return {error:'Missing dot after '+prefix+'. Confirm the address before testing.',suggestion:prefix+suffix};
 }
 return {error:'Enter the instance name or its HTTPS address, such as dev123456.service-now.com.'}
}
function showAddress(i,required=false){
 const field=$('#url'+i),note=$('#urlNote'+i);
 const result=inspectInstance(field.value);
 const bad=!result.host&&(required||!!field.value.trim());
 field.setAttribute('aria-invalid',String(bad));
 note.replaceChildren();
 if(!bad)return result.host;
 note.textContent=result.error;
 if(result.suggestion){
   const fix=document.createElement('button');
   fix.type='button';
   fix.textContent='Use '+result.suggestion;
   fix.onclick=()=>{
     field.value=result.suggestion;
     $('#pass'+i).value='';
     invalidate(i);
     $('#pass'+i).focus()
   };
   note.append(fix)
 }
 return null
}
function pasteInstance(event,i){
 const value=event.clipboardData?.getData('text/plain').trim()||'';
 const match=value.match(/^https:\/\/([a-z0-9-]+[.]service-now[.]com)(?:[/?#]|$)/i);
 if(!match)return;
 event.preventDefault();
 $('#url'+i).value=match[1].toLowerCase();
 $('#pass'+i).value='';
 invalidate(i)
}
function pairButton(){
 if(tested[0]!==tested[1]){
   const i=tested[0]?1:0;
   return button(i?'Test target only':'Test source only','test('+i+')','primary');
 }
 return button('Test both','test()')
}
function connections(){
 return '<p>Paste the address from each signed-in ServiceNow tab. Only the hostname is used. Test one side at a time or both together.</p>'+'<div class="grid">'+hosts.map((h,i)=>`<section><div class="row"><h2>${i?"Target":"Source"} instance</h2>${tag(checks[i]?.[0] || 'Not tested')}</div>
 <label>Instance URL<input id="url${i}" aria-describedby="urlNote${i}" onpaste="pasteInstance(event,${i})" spellcheck="false" placeholder="dev123456.service-now.com" value="${esc(h)}" oninput="$('#pass${i}').value='';invalidate(${i})"></label>
 <div class="urlNote" id="urlNote${i}" role="status"></div>
 <label>Email or username<input id="user${i}" autocomplete="username" spellcheck="false" value="${esc(users[i])}" oninput="$('#pass${i}').value='';invalidate(${i})"></label>
 <label>Password<input type="password" autocomplete="off" id="pass${i}" placeholder="${tested[i]?'Verified for this session':checks[i]?.[0]==='Sign-in rejected'?'Re-enter the instance password':'Enter the instance password'}" oninput="invalidate(${i})"></label>
 <label><input type="checkbox" id="vault${i}" onchange="if(this.checked){$('#pass${i}').value='';invalidate(${i});this.checked=true}"> Use saved ${i?'target':'source'} password for this test</label>
 <p>${checks[i]?esc(checks[i][1].find(v=>v.startsWith('401')||v.startsWith('The saved email'))||checks[i][0]):'Test this account before choosing tables.'}</p>
 <div class="row">${button(i?'Test target':'Test source','test('+i+')','',busy!=='')}</div></section>`).join('')+'</div>'+
 `<section class="row"><label><input id="save" type="checkbox" ${remember?'checked':''} onchange="remember=this.checked"> Save passwords in Windows Credential Manager and remember verified email links</label><div id="pairButton">${pairButton()}</div></section>`+
 (checks.some(c=>c[0]==='Sign-in rejected')?`<section id="authHelp"><h3>Check the rejected connection</h3><p>Compare the hostname above with the address where you granted snc_basic_auth_api_access. Paste that address here before entering its password. A 401 alone cannot identify the cause.</p><p>If the address matches, check the failed sign-in time below against the authentication logs on that instance. Stop repeated attempts if the account is locked.</p></section>`:'')+
 (checks.some(c=>c[0]!=='Not tested')?table(['Table','Source','Target'],checkNames.map((k,i)=>[esc(k),...checks.map(c=>esc(c[1][i]))])):'')+
 actions('Select tables','jump(1)',!tested.every(Boolean));
}
function invalidate(i){
 showAddress(i);
 const card=$('#url'+i).closest('section');
 const badge=card.querySelector('.tag');
 badge.textContent='Not tested';badge.className='tag';
 card.querySelector('p').textContent='Test this account before choosing tables.';
 $('#pass'+i).placeholder='Enter the instance password';
 document.querySelector('#view .scroll')?.remove();
 if($('#vault'+i))$('#vault'+i).checked=false;
 tested[i]=false;
 hosts[i]=$('#url'+i).value.trim();
 users[i]=$('#user'+i).value.trim();
 $('#pairButton').innerHTML=pairButton();
 if(checks.length)checks[i]=['Not tested',checkNames.map(()=>'Skipped')];
 if(!checks.some(c=>c[0]==='Sign-in rejected'))$('#authHelp')?.remove();
 clearRows();$('#next').disabled=true;
 $('#notice').textContent=(i?'Target':'Source')+' details changed. Test this connection.'
}
function test(side=null){
 if(busy)return;
 for(const i of side===null?[0,1]:[side]){
   if(!showAddress(i,true)){
     $('#notice').textContent=(i?'Target':'Source')+' URL - '+inspectInstance($('#url'+i).value).error;
     $('#url'+i).focus();
     return
   }
 }
 for(const i of side===null?[0,1]:[side]){
   if(!$('#pass'+i).value&&!$('#vault'+i).checked){
     $('#notice').textContent=(i?'Target':'Source')+(tested[i]?' is already verified. Enter a password to retest.':' requires a password. Enter it or explicitly select the saved password.');
     $('#pass'+i).focus();
     return
   }
 }
 extra={};discovery=[];since='';
 const accounts=[0,1].map(i=>[$('#url'+i).value.trim(),$('#user'+i).value.trim(),$('#pass'+i).value]);
 const other=side===0?1:0;
 const keep=side!==null&&tested[other]&&!accounts[other][2]&&accounts[other][0]===hosts[other]&&accounts[other][1]===users[other];
 if(side!==null)accounts[other][2]='';
 hosts=accounts.map(a=>a[0]);users=accounts.map(a=>a[1]);
 if(!keep){tested=[false,false];checks=[]}
 else{tested[side]=false;checks[side]=['Not tested',checkNames.map(()=>'Skipped')]}
 clearRows();
 remember=$('#save').checked;
 work('connect',{accounts,side,keep,save:remember})
}
function actions(label,handler,off){
 return `<div class="actions">${button('← Back','jump(step-1)','',!step)}<button class="primary" id="next" onclick="${handler}" ${off?'disabled':''}>${label} →</button></div>`
}
function setScope(t,on){extra={};discovery=[];if(on)chosen.add(t);else chosen.delete(t);clearRows();render()}
function load(){clearRows();work('load',{tables:[...chosen],files,since,extra})}
function preview(){work('preview',{selected:[...picked],policy,overrides,callers:callerChoices})}
function mark(i,on){report=[];if(on)picked.add(i);else picked.delete(i);status=[];ready=[];delete overrides[i];delete callerChoices[i];$('#count').textContent=picked.size+' selected';$('#next').disabled=!picked.size}
function allRows(on){callerChoices={};report=[];picked=new Set(on?rows.map((_,i)=>i):[]);status=[];ready=[];overrides={};render()}
function search(v){document.querySelectorAll('#records tbody tr').forEach((tr,i)=>tr.hidden=!rows[i].join(' ').toLowerCase().includes(v.toLowerCase()))}
let catalog={},archives={},term='',archive='sys_script_include',filterText='';
const customName=k=>/^(u_|x_)[a-z0-9_]+$/.test(k);
function options(){
 const clean=v=>v.toLowerCase().replace(/[_ .-]/g,'');
 const local=Object.entries({...tables,...archives}).filter(([k,n])=>clean(n+' '+k).includes(clean(term)));
 const found=Object.entries(catalog);
 if(customName(term))local.push([term,'Exact table name']);
 return '<option value="">Select a result</option>'+Object.entries(Object.fromEntries([...local,...found])).map(([k,n])=>
   '<option value="'+esc(k)+'">'+esc(n)+' ('+esc(k)+')'+(archives[k]?' - export':Object.hasOwn(tables,k)||customName(k)?'':' - catalog only')+'</option>').join('');
}
function pickTable(k){
 if(!k)return;
 if(Object.hasOwn(archives,k)){archive=k;render();$('#archivePanel').scrollIntoView();return}
 if(Object.hasOwn(tables,k)||customName(k)){if(customName(k))files=false;term='';catalog={};setScope(k,true);return}
 $('#notice').textContent=k+' is catalog-only. Transfer configuration through a reviewed ServiceNow update set where supported.';
}
function choose(){
 const custom=[...chosen].some(customName);
 return `<section><h2>Find source tables</h2>
 <div class="row"><label style="flex:1">Table label or technical name<input id="lookup" maxlength="80" placeholder="UMS Student, u_ums_student, incident..." value="${esc(term)}" oninput="term=this.value.trim();catalog={};$('#matches').innerHTML=options()" onkeydown="if(event.key==='Enter')work('catalog',{term})"></label>${button('Search source',"work('catalog',{term})")}</div>
 <label>Matching tables and exports<select id="matches" onchange="pickTable(this.value)">${options()}</select></label>
 <p>Search source for custom labels, or enter a full u_ or x_ table name. Custom tables must already exist on the target. All visible fields are checked during validation.</p>
 <div class="row" style="flex-wrap:wrap">${[...chosen].map(k=>button(esc(k)+' &times;', "setScope('"+k+"',false)")).join('')}</div>
`+`
 <div class="row"><label>Updated since (instance time)<input type="datetime-local" value="${since.replace(' ','T').slice(0,16)}" onchange="dateChange(this.value)"></label>${custom?'':button('Compare fields','discover()','',!chosen.size)}</div>
 ${fieldsPanel()}
 <div class="row">${custom?'':tick('Compare attachments',files,'files=this.checked;clearRows();render()')}${btn('Load records','load()',!chosen.size)}</div>
 <p>The date filter applies to records only. Files are listed separately. Select their parents too if missing on the target. Limit 32 MiB per file.</p></section>
<section id="archivePanel"><h2>Scripts and logs</h2>
<p>Export up to 100 newest accessible records as JSON. Files may contain sensitive data. Use a reviewed ServiceNow update set to deploy supported scripts. Logs are archived separately.</p>
<div class="row"><select aria-label="Export type" onchange="archive=this.value">${Object.entries(archives).map(([k,v])=>'<option value="'+k+'" '+(archive===k?'selected':'')+'>'+esc(v)+'</option>').join('')}</select>
<input placeholder="Name, message or URL contains" maxlength="80" value="${esc(filterText)}" oninput="filterText=this.value">
${button('Export JSON',"work('archive',{table:archive,term:filterText})")}</div></section>`+
 (rows.length?`<section id="records"><div class="row"><h2 id="count">${picked.size} selected</h2><input placeholder="Search number, text or ID" oninput="search(this.value)">${button('Select all loaded','allRows(true)')}${button('Clear selection','allRows(false)')}</div>
 ${button('Check related records',"work('related',{selected:[...picked]})")}
 ${reportTitle==='Related records'&&report.length?'<details open><summary>Journals, approvals and references</summary><p>Read-only comparison. Visibility and private note access need separate checks.</p>'+button('Export check',"send('export',{index:-2})")+table(['Table','Source or parent ID','Target ID','Result'],report.map(row=>row.map(esc)))+'</details>':''}
 ${table(['Pick','Table','Number / ID','Description / file'],rows.map(([t,n,d,id,parent],i)=>[tick('',picked.has(i),'mark('+i+',this.checked)'),esc(parent?'File · '+parent:t),esc(n),esc(d)+'<small>'+esc(id)+'</small>']))}</section>`:'')+actions('Check compatibility','preview()',!picked.size)
}
function policySelect(value,handler,inherit=false){
 return '<select onchange="'+handler+'">'+Object.entries(inherit?{'':'Use batch policy',...policies}:policies).map(([k,v])=>'<option value="'+k+'" '+(k===value?'selected':'')+'>'+v+'</option>').join('')+'</select>'
}
function callerPanel(){
 const list=[...picked].filter(i=>callerInfo[i]);
 if(!list.length)return '';
 return '<section><h2>Match incident callers</h2><p>Find the same person under User Administration &gt; Users on the target. Enter their exact User ID, then refresh the preview. Leave blank to keep the original reference. No users will be created.</p>'+
 table(['Incident','Source caller','Target User ID'],list.map(i=>{
   const [id,login]=callerInfo[i];
   return [esc(rows[i][1]),esc(login||'User ID unavailable')+'<small>'+esc(id)+'</small>',
     '<input id="caller'+i+'" aria-label="Target caller for '+esc(rows[i][1])+'" autocomplete="off" maxlength="128" placeholder="Exact User ID" value="'+esc(callerChoices[i]||'')+'" oninput="callerChoices['+i+']=this.value">'];
 }))+'</section>'
}
function callerDetail(i){
 if(!callerInfo[i])return '';
 const [id,user,target,login]=callerInfo[i];
 const origin='<small>Source caller: '+esc(user||'User ID unavailable')+' ('+esc(id)+')</small>';
 if(target)return origin+'<strong>Target caller: '+esc(login)+'</strong><small>'+esc(target)+'</small>';
 return origin+(step===3?'':button('Match caller','jump(3)','link'))
}
function results(config=false){
 return table(['Table','Record','Validation',...(config?['Decision']:[])],[...picked].map(i=>[esc(rows[i][0]),esc(rows[i][1])+'<small>'+esc(rows[i][2])+'</small>',esc(status[i]||'')+callerDetail(i)+changes(i),...(config?[rows[i][0]==='sys_attachment'?'Check contents':policySelect(overrides[i]||'','override('+i+',this.value)',true)]:[])]))
}
function override(i,v){if(v)overrides[i]=v;else delete overrides[i]}
function validation(){
 return `<section><div class="row"><h2>Schema and reference checks</h2>${button('Export report',"send('export',{index:-1})")}</div><p>${ready.length} ready out of ${picked.size} selected. Review differences before choosing a conflict policy.</p>${results()}</section>`+actions('Configure migration','jump(3)',false)
}
function configure(){
 return callerPanel()+`<section><h2>Conflict resolution</h2><label>Batch policy ${policySelect(policy,'policy=this.value')}</label>
 <p>Manual review leaves differences blocked until you choose a policy. Source can overwrite mapped business fields. A newer target can be kept. Strict verification blocks overwriting different system fields.</p>
 <h3>Previous validation</h3>${results(true)}</section>`+actions('Refresh preview and review','preview()',false)
}
function review(){
 const updates=ready.filter(i=>status[i].startsWith('Update proposed')).length;
 const count=ready.filter(i=>rows[i][0]==='sys_attachment').length;
 return stats({'New records':ready.length-updates-count,'Updates':updates,'Files':count,'Skipped / blocked':picked.size-ready.length})+
 `<section><h2>${route()}</h2><p>Only ready records and proposed updates will be sent. Files are compared only. New uploads cannot preserve IDs. System field changes can stop the batch after a write. No automatic rollback.</p>${results()}
 <label><input type="checkbox" ${ready.length?'':'disabled'} onchange="document.querySelector('#next').disabled=!this.checked||!ready.length"> I reviewed the target, caller matches, changes and exclusions.</label></section>`+actions('Start migration',"work('run')",true)
}
function wizard(){
 return '<div class="steps">'+steps.map((s,i)=>button((i+1)+'  '+s,'jump('+i+')',step===i?'active':'',i>=step)).join('')+'</div>'+[connections,choose,validation,configure,review][step]()
}
function jobList(list){
 return list.length?table(['Time','Route','Status','Report'],list.map((r,i)=>[esc(r.time),esc(r.route),tag(r.state),button('View','go(2);detail='+i+';render()')])):'<p>No saved migrations yet.</p>'
}
function historyPage(){
 const r=runs[detail];
 return '<section>'+(r?`<div class="row">${button('← History','go(2)')}${tag(r.state)}${button('Export report',"send('export',{index:"+detail+"})")}</div><h3>${esc(r.route)}</h3>
 <p>Use the same connection pair to reconcile or resume. Resume includes only unsent rows.</p>
 <div class="row">${button('Reconcile',"historyAction('audit')")}${button('Recovery plan',"historyAction('recovery')")}
 ${['Interrupted','Stopped'].includes(r.state)?button('Resume unsent',"historyAction('resume')"):''}
 ${button('Delete local history',"historyAction('purge')")}</div>
 ${report.length?'<h3>'+reportTitle+'</h3>'+button('Export check',"send('export',{index:-2})")+table(['Table','Source ID','Target write ID','Check'],report.map(row=>row.map(esc))):''}
 <h3>Original run · ${r.rows.length} selected</h3>${table(['Table','Source ID','Target write ID','Result'],r.rows.map(row=>row.map(esc)))}`:jobList(runs))+'</section>'
}
function settings(){return `<section><small>InstancePort 0.11.0</small><h2>Appearance</h2>${tick('Dark theme',document.body.classList.contains('dark'),"document.body.classList.toggle('dark',this.checked)")}</section><section><h2>Migration safeguards</h2><p>Strict field verification · Stop on difference · Manual conflict review by default</p><p>Migration payloads are protected under your Windows account. Delete old reports from history. Exported files contain plain text.</p></section>`}
function render(){
 $('h1').textContent=pages[page];
 document.querySelectorAll('nav button').forEach((b,i)=>{b.classList.toggle('active',i===page);b.disabled=!!busy});
 $('#action').innerHTML=busy?tag('Working'):page===1?tag('Step '+(step+1)+' of 5'):page===0?tag('Local workspace'):btn('Migration →','go(1)');
 $('#view').innerHTML='<div id="notice">'+esc(message)+'</div>'+(busy?'<section><progress></progress><p id="pauseNote">Wait for the current request to finish.</p>'+(busy==='connect'?button('Stop',"send('stop')"):button('Pause','pauseRun(this)')+button('Stop',"send('stop')"))+'</section>':[dashboard,wizard,historyPage,()=>'<section><h2>Session log</h2>'+logs.map(s=>'<p>'+esc(s)+'</p>').join('')+'</section>',settings][page]());
 window.scrollTo(0,0)
}
new QWebChannel(qt.webChannelTransport,channel=>{api=channel.objects.studio;api.reply.connect(receive);send('init')});
