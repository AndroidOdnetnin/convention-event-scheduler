// Direct avoidance and its inherited effect are intentionally shown separately.
function avoidRestoreLabel(scope,target){
 const previous=state.quick_avoid?.previous?.[scope]||{};
 if(Object.prototype.hasOwnProperty.call(previous,target))return previous[target]?preferenceLevels.find(([key])=>key===previous[target])?.[1]||previous[target]:(scope==='activities'?'Use Type And Age Preferences':'Neutral');
 return scope==='activities'?'Use Type And Age Preferences (no previous choice saved)':'Neutral (no previous choice saved)';
}
function changeAvoid(scope,target,avoid){
 return mutate('/api/quick-avoid',{scope,target,avoid},()=>{if($('details').open&&state.events.some(e=>e.id===selected))show(selected)});
}
function renderQuickAvoid(e){
 const direct=state.preferences.activities[e.group_id]==='avoid',family=state.families[e.family_id];
 $('quick-avoid-session').checked=!!e.session_avoided;
 $('quick-avoid-session-note').textContent=format(e.start,{dateStyle:'medium'})+' · '+time(e.start)+'–'+time(e.end)+' · Session '+e.id+'. Other sessions remain eligible unless another rule excludes them.';
 $('quick-avoid-activity').checked=direct;
 const activityCount=state.events.filter(x=>x.group_id===e.group_id&&(x.present||x.registered)).length;
 $('quick-avoid-activity-note').textContent=activityCount+' '+(activityCount===1?'session':'sessions')+' in this activity. '+(direct?'Unchecking restores '+avoidRestoreLabel('activities',e.group_id)+'.':'Checking remembers the current activity preference.');
 $('quick-avoid-family-label').hidden=!family;$('quick-avoid-family-note').hidden=!family;
 $('quick-avoid-family').checked=!!e.family_avoided;
 $('quick-avoid-family-note').textContent=family?family.name+' · '+state.events.filter(x=>x.family_id===e.family_id&&(x.present||x.registered)).length+' sessions. Individual activity preferences stay intact.':'';
 $('quick-avoid-source').textContent=e.preference_reason+(e.excluded?' Other Avoid rules remain active until removed. Registered sessions stay locked.':'');
}
$('quick-avoid-session').onchange=()=>changeAvoid('sessions',selected,$('quick-avoid-session').checked);
$('quick-avoid-activity').onchange=()=>{const e=state.events.find(e=>e.id===selected);changeAvoid('activities',e.group_id,$('quick-avoid-activity').checked)};
$('quick-avoid-family').onchange=()=>{const e=state.events.find(e=>e.id===selected);changeAvoid('families',e.family_id,$('quick-avoid-family').checked)};
function renderAvoidList(query){
 const matches=text=>text.toLowerCase().includes(query),root=$('avoid-list');
 for(const [scope,title] of [['sessions','Sessions'],['activities','Activities'],['families','Families'],['types','Event Types'],['ages','Age Ranges']]){
  const id='avoided-'+scope;let section=$(id);
  if(!section){section=node('details','','avoid-section');section.id=id;section.append(node('summary'),node('div','','avoid-section-body'));root.append(section);rememberSectionState(section)}
  const body=section.querySelector('.avoid-section-body');body.replaceChildren();let count=0;
  if(scope==='sessions'||scope==='families')body.append(node('p','Removing a '+(scope==='sessions'?'session':'family')+' rule leaves other preferences intact.','muted avoid-section-note'));
  const entries=scope==='sessions'?(state.quick_avoid?.sessions||[]).map(id=>{const e=state.events.find(e=>e.id===id);return [id,e?e.title+' · '+format(e.start,{dateStyle:'medium'})+' '+time(e.start)+' · Session '+id+(e.present?'':' · Missing From Latest Import'):'Missing Session '+id]}):scope==='families'?(state.quick_avoid?.families||[]).filter(id=>state.families[id]).map(id=>[id,state.families[id].name]):Object.entries(state.preferences[scope]).filter(([id,level])=>level==='avoid').map(([id])=>[id,scope==='activities'?state.groups.find(g=>g.id===id)?.name||'Missing Activity':id||'Not Supplied']);
  for(const [target,name] of entries){if(!matches(name))continue;count++;const row=node('div','','avoid-rule'),button=node('button','Remove Avoid');button.className='pref-control';button.disabled=busy;button.setAttribute('aria-label','Remove Avoid: '+title+' — '+name);button.onclick=()=>changeAvoid(scope,target,false);
   const label=node('div');label.append(node('strong',name));if(scope!=='sessions'&&scope!=='families')label.append(node('p','Restores '+avoidRestoreLabel(scope,target)+'.','muted'));row.append(label,button);body.append(row);
  }
  if(scope==='activities')for(const g of state.groups){const e=state.events.find(e=>e.group_id===g.id&&e.family_avoided);if(!e||state.preferences.activities[g.id]==='avoid'||!matches(g.name+' '+e.family_name))continue;count++;body.append(node('p',g.name+' · Avoided Through '+e.family_name,'muted avoid-inherited'))}
  if(!count)body.replaceChildren(node('p','No matching avoided '+title.toLowerCase()+'.','muted avoid-section-note'));section.querySelector('summary').textContent=title+' ('+count+')';
 }
}
