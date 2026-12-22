// Candidate checkpoints are separate from the active schedule; only Apply changes it.
let improvementStatus=null, improvementTimer=null, improvementFetching=false, improvementSending=false;
let improvementEpoch=0, comparisonKey=null;
async function refreshImprovement(){
 if(improvementFetching||improvementSending)return;
 improvementFetching=true;const requestedRevision=state.revision,requestedPlan=state.plan_id,epoch=improvementEpoch;
 try{const reply=await request('/api/improve-status');if(epoch===improvementEpoch&&requestedPlan===state.plan_id&&requestedRevision===state.revision){improvementStatus=reply;renderImprovement()}}
 catch(e){$('improve-status').textContent=e.message}
 finally{improvementFetching=false;clearTimeout(improvementTimer);if(requestedPlan!==state.plan_id||requestedRevision!==state.revision||improvementStatus?.status==='running')improvementTimer=setTimeout(refreshImprovement,750)}
}
function renderImprovement(){
 const info=improvementStatus,plan=state.schedule,valid=info&&info.plan_id===state.plan_id&&info.revision===state.revision,running=valid&&info.status==='running';
 const ready=valid&&info.comparison?.better&&!running;
 $('improve-start').disabled=busy||improvementSending||running||!plan||state.schedule_stale||(valid&&info.next_budget===null);
 $('improve-start').textContent=valid&&info.next_budget===null?'Search Budget Reached':`Improve Schedule${valid?' · Up To '+info.next_budget+' Seconds':''}`;
 $('improve-custom').disabled=busy||improvementSending||running||!plan||state.schedule_stale;
 for(const part of ['hours','minutes','seconds'])$('search-'+part).disabled=running||improvementSending;
 if(running&&info.mode==='custom'){
  $('search-hours').value=Math.floor(info.budget/3600);$('search-minutes').value=Math.floor(info.budget/60)%60;$('search-seconds').value=info.budget%60;
 }
 $('improve-cancel').hidden=!running;$('improve-cancel').disabled=improvementSending;
 $('improve-apply').hidden=!ready;$('improve-apply').disabled=busy||improvementSending;
 const diagnostics=plan?.search_diagnostics;
 $('quality-diagnostics').textContent=diagnostics?`Active schedule: up to ${diagnostics.width} alternatives retained per search step; ${diagnostics.discarded} discarded. ${(diagnostics.limitations||[]).join(' ')} Maximum not proven.`:'';
 if(!valid){comparisonKey=null;$('improve-comparison').replaceChildren();$('improve-save').textContent='';$('improve-status').textContent='Ready to search after the live schedule updates.';return}
 const last=info.last_improvement==null?'No improvement found in this run.':`Last improvement at ${searchTime(info.last_improvement)} elapsed.`;
 $('improve-status').textContent=info.status==='idle'?'No deeper search yet.':`${info.mode==='custom'?'Custom Search':'Quick Search · Level '+info.level} · ${searchTime(info.elapsed)} elapsed / ${searchTime(info.budget)} budget · ${searchTime(info.remaining)} remaining · ${info.completed_passes} completed passes · up to ${info.width||0} alternatives. Best: ${info.best_activity_count??info.comparison?.activity_after??plan?.activity_count??0} activities. ${last} ${running?'Searching; your active schedule is unchanged.':info.message}`;
 $('improve-save').textContent=info.save_message+(info.saved_at?' Last saved '+format(info.saved_at,{timeStyle:'medium'})+'.':'');
 // Polling updates the timer without replacing focused buttons or closing details.
 const key=JSON.stringify([info.plan_id,info.revision,info.job_id,info.review_id,info.newer_proposal]);
 const comparison=$('improve-comparison');
 for(const button of comparison.querySelectorAll('button'))button.disabled=busy||improvementSending;
 if(comparisonKey===key && info.review_id)return;
 comparisonKey=key;comparison.replaceChildren();
 const c=info.comparison;if(!c||info.status==='idle')return;
 $('improve-comparison').append(node('p',c.better?`Better Candidate: ${c.reason}. Activities: ${c.activity_before} → ${c.activity_after}. Review all changes before applying.`:'No Better Schedule Found. Your active schedule remains the best found so far.'));
 if(c.guest_attendance){
  const {before,after}=c.guest_attendance;
  comparison.append(node('p',`Guest sessions attended: ${before} → ${after}. Guest count is for reference only.`,'muted'));
 }
 if(!c.better)return;
 for(const m of c.metrics||[])$('improve-comparison').append(node('p',`${m.label}: ${m.before} → ${m.after}${m.unit?' '+m.unit:''}.`,'muted'));
 if(info.swaps?.length || info.kept_count || info.newer_proposal){
  const section=node('section','');section.append(node('h3','Equal-Score Swaps'));
  section.append(node('p','Keep a session from your active schedule or explore the catalog alternatives below. Each exchange preserves the score and all other attendance.'));
  for(const swap of info.swaps){
   const row=node('p',''), button=node('button',(swap.restore?'Restore ':'Keep ')+swap.to_title);
   row.append(node('span',format(swap.start,{weekday:'short',month:'short',day:'numeric'})+' · '+time(swap.start)+'–'+time(swap.end)+' · '+(swap.restore?'Keeping ':'Proposed ')+swap.from_title+' '));
   const guestChange=guestSwapNote(swap.from_id,swap.to_id);
   if(guestChange)row.append(node('small',guestChange+' '));
   button.type='button';button.disabled=busy||improvementSending;
   button.onclick=()=>improvementCommand('swap',{review_id:info.review_id,from_id:swap.from_id,to_id:swap.to_id});
   row.append(button);section.append(row);
  }
  if(info.kept_count)section.append(node('p','Your session choices are saved with this proposal. Apply Improved Schedule saves them to your plan.','muted'));
  if(info.newer_proposal){
   section.append(node('p','The search found a better proposal while you were reviewing. You can keep reviewing this one or discard these choices to see the latest result.'));
   const latest=node('button','Review Latest Proposal');latest.type='button';latest.disabled=busy||improvementSending;
   latest.onclick=()=>improvementCommand('swap',{review_id:info.review_id,latest:true});section.append(latest);
  }
  comparison.append(section);
 }
 for(const [label,rows] of [['Removed Attendance',c.removed],['Added Attendance',c.added]]){
  const details=document.createElement('details');details.open=true;details.append(node('summary',`${label} (${rows.length})`));
  const list=document.createElement('ul');
  for(const e of rows){
   const item=node('li',e.title+' · '+format(e.start,{weekday:'short',month:'short',day:'numeric'})+' · '+time(e.start)+'–'+time(e.end));
   if(label==='Added Attendance')appendAlternatives(item,e,info.alternatives?.[e.id],info);
   list.append(item);
  }
  details.append(list);comparison.append(details);
 }
 const added=new Set(c.added.map(e=>e.id));
 const unchanged=Object.keys(info.alternatives||{}).filter(id=>!added.has(id))
  .map(id=>state.events.find(e=>e.id===id)).filter(Boolean).sort((a,b)=>new Date(a.start)-new Date(b.start));
 if(unchanged.length){
  const more=node('details','');
  more.append(node('summary','Other Proposed Fixed Sessions ('+unchanged.length+')'));
  for(const e of unchanged){
   const row=node('div','');row.append(node('strong',e.title),node('small',' · '+format(e.start,{weekday:'short',month:'short',day:'numeric'})+' · '+time(e.start)+'–'+time(e.end)));
   appendAlternatives(row,e,info.alternatives[e.id],info);more.append(row);
  }
  comparison.append(more);
 }
 if(c.unmet_after?.length)$('improve-comparison').append(node('p','Unmet priorities: '+c.unmet_after.map(id=>plan.priority_names?.[id]||id).join(', '),'warning-box'));
 for(const w of c.warnings||[])$('improve-comparison').append(node('p',w.message||String(w),'warning-box'));
 $('improve-comparison').append(node('p','A shifted visit or meal appears in both lists. Apply saves this candidate as one Undo action.','muted'));
}
async function improvementCommand(action,extra={}){
 if(improvementSending||busy)return;
 improvementSending=true;improvementEpoch++;if(typeof plansBusy==='function')plansBusy(busy);renderImprovement();$('improve-status').textContent=action==='start'?'Starting search… Your active schedule is unchanged.':action==='swap'?'Updating your proposal…':'Cancelling search…';
 try{improvementStatus=await request('/api/improve-'+action,{revision:state.revision,job_id:improvementStatus?.job_id,...extra});}
 catch(e){error(e.message);improvementStatus=null}
 finally{improvementSending=false;if(typeof plansBusy==='function')plansBusy(busy);renderImprovement();clearTimeout(improvementTimer);if(!improvementStatus||improvementStatus.status==='running')improvementTimer=setTimeout(refreshImprovement,750)}
}
$('improve-start').onclick=()=>improvementCommand('start');
$('improve-cancel').onclick=()=>improvementCommand('cancel');
$('improve-apply').onclick=()=>mutate('/api/improve-apply',{job_id:improvementStatus?.job_id,review_id:improvementStatus?.review_id},refreshImprovement);

$('improve-custom').onclick=()=>{
 try{
  const seconds=searchSeconds($('search-hours').value,$('search-minutes').value,$('search-seconds').value);
  $('custom-search-error').hidden=true;
  try{localStorage.setItem('custom-search-duration',JSON.stringify(['hours','minutes','seconds'].map(p=>$('search-'+p).value)))}catch{}
  improvementCommand('start',{custom_seconds:seconds});
 }catch(e){$('custom-search-error').textContent=e.message;$('custom-search-error').hidden=false}
};

try{
 const saved=JSON.parse(localStorage.getItem('custom-search-duration'));
 if(Array.isArray(saved)&&saved.length===3){searchSeconds(...saved);['hours','minutes','seconds'].forEach((p,i)=>$('search-'+p).value=saved[i])}
}catch{}
