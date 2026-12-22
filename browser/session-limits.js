// Independent daily overrides. All writes use the existing per-plan Undo command.
function sessionLimitsBusy(value){
 $('session-limit-day').disabled=value;
 for(const kind of ['count','length']){
  const mode=$('session-'+kind+'-mode');mode.disabled=value;
  const disabled=value||['inherit','none'].includes(mode.value);
  for(const id of kind==='count'?['session-count-value']:['session-length-hours','session-length-minutes'])$(id).disabled=disabled;
 }
}
function sessionLimitsRefresh(){
 if(!state.session_limits)return;
 const chosen=$('session-limit-day').value;
 $('session-limit-day').replaceChildren(new Option('Convention Defaults',''),...[...new Set(state.events.filter(e=>e.present||e.registered).map(e=>e.day))].sort().map(d=>new Option(date(d),d)));
 $('session-limit-day').value=[...$('session-limit-day').options].some(o=>o.value===chosen)?chosen:'';
 const day=$('session-limit-day').value,rules=state.session_limits,summary=[];
 for(const kind of ['count','length']){
  const override=rules.overrides[day]?.[kind],rule=override||rules.daily[kind];
  const mode=$('session-'+kind+'-mode');
  mode.replaceChildren(...(day?[new Option('Inherit Convention Default','inherit')]:[]),new Option('No Limit','none'),new Option('Soft Preference','soft'),new Option('Hard Limit','hard'));
  mode.value=day&&!override?'inherit':rule.mode;
  if(kind==='count')$('session-count-value').value=rule.value;
  else{$('session-length-hours').value=Math.floor(rule.value/60);$('session-length-minutes').value=rule.value%60}
  summary.push((kind==='count'?'Daily sessions':'Session length')+': '+(rule.mode==='none'?'no limit':(rule.mode==='hard'?'hard limit':'soft preference')+' of '+rule.value+(kind==='count'?' sessions':' minutes'))+(day&&!override?' (inherited)':''));
 }
 $('session-limit-summary').textContent=summary.join(' · ');
 const counts=state.schedule?.session_counts||{};
 if(state.schedule&&!state.schedule.session_counts){
  const selected=new Set(state.schedule.ids||[]);
  for(const e of state.events)if(selected.has(e.id)&&(!state.visit_configs[e.group_id]||state.visit_configs[e.group_id].mode==='fixed'))counts[e.day]=(counts[e.day]||0)+1;
 }
 $('session-load').textContent=state.schedule?'Scheduled fixed sessions: '+[...$('session-limit-day').options].filter(o=>o.value&&(!day||o.value===day)).map(o=>o.textContent+': '+(counts[o.value]||0)).join(' · '):'';
 sessionLimitsBusy(busy);
}
function saveSessionLimit(kind){
 if(busy)return;
 const day=$('session-limit-day').value,mode=$('session-'+kind+'-mode').value;
 const rules=JSON.parse(JSON.stringify(state.session_limits));
 if(mode==='inherit'){
  if(rules.overrides[day]){delete rules.overrides[day][kind];if(!Object.keys(rules.overrides[day]).length)delete rules.overrides[day]}
 }else{
  for(const id of kind==='count'?['session-count-value']:['session-length-hours','session-length-minutes']){
   const input=$(id);if(!input.value||!input.checkValidity()){input.reportValidity();return}
  }
  const value=kind==='count'?Number($('session-count-value').value):Number($('session-length-hours').value)*60+Number($('session-length-minutes').value);
  if(kind==='length'&&(value<1||value>1440)){error('Maximum Session Length must be between 1 minute and 24 hours.');return}
  if(day){rules.overrides[day]??={};rules.overrides[day][kind]={mode,value}}else rules.daily[kind]={mode,value};
 }
 if(JSON.stringify(rules)===JSON.stringify(state.session_limits))return;
 mutate('/api/session-limits',{session_limits:rules});
}
$('session-limit-day').onchange=()=>sessionLimitsRefresh();
for(const kind of ['count','length']){
 for(const id of kind==='count'?['session-count-mode','session-count-value']:['session-length-mode','session-length-hours','session-length-minutes']){
  $(id).addEventListener('change',()=>saveSessionLimit(kind));
  $(id).addEventListener('keydown',event=>{if(event.key==='Enter')$(id).blur()});
 }
}
if(state.session_limits)sessionLimitsRefresh();
