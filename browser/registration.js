// Queue actions reuse the existing registration command and its Undo snapshot.
function renderRegistrationQueue(stale){
 const root=$('registration-queue');root.replaceChildren();
 root.append(node('h2','Registration Queue'),node('p','Current suggested schedule only, across all days. Catalog filters do not apply. Book on Tabletop.Events first, then mark the completed booking here. This app does not purchase or cancel tickets.','muted'));
 root.append(node('p',state.imported_at?'Seat counts from '+format(state.imported_at,{dateStyle:'medium',timeStyle:'short'})+'. Availability may have changed; verify on the source site.':'No availability snapshot imported.','notice'));
 if(!state.schedule||stale){root.append(node('p',stale?'The schedule is out of date. Update your plan before using the registration queue.':'Import an export to generate a suggested schedule.','empty'));return}
 const rows=RegistrationQueue.queue(state);
 root.append(node('p',rows.length+' suggested attendance '+(rows.length===1?'item needs':'items need')+' registration review · '+state.events.filter(e=>e.registered).length+' recorded registrations','notice'));
 root.append(node('p','Recorded registrations, no-registration activities, meals and deadline reminders/tasks are omitted. Unknown availability means registration requirements and seats need checking.','muted'));
 if(!rows.length){root.append(node('p','No suggested sessions need registration review.','empty'));return}
 for(const row of rows){
  const e=row.event,card=node('article','','queue-card');card.append(node('h3',e.title),node('p',format(row.start,{dateStyle:'full'})+' · '+time(row.start)+'–'+time(row.end)),node('p',e.location||'Location not supplied'),node('p',availabilityLabel(e),'pill'),node('p',snapshotLabel(e),'muted'));
  if(e.family_name)card.append(node('p','Family: '+e.family_name+' · Variant: '+e.variant,'muted'));
  if(e.convention_guest)card.append(node('p','Convention Guest · '+(e.session_preference_label||'Guest session'),'muted'));
  if(row.visit)card.append(node('p','Planned visit: recording this booking locks the attendance interval above. Only one recorded interval per source session is supported.','muted'));
  const bar=node('div','','bar'),link=node('a','Check Session On Tabletop.Events');link.href=RegistrationQueue.sourceUrl(e);link.target='_blank';link.rel='noopener noreferrer';
  const details=node('button','View Details');details.disabled=busy;details.onclick=()=>show(e.id,row.visit?.id||null);
  const register=node('button','Mark As Registered');register.className='primary';register.disabled=busy;register.setAttribute('aria-label','Mark As Registered: '+e.title+' · '+e.id);
  register.onclick=()=>{if(busy||state.schedule_stale||settingsChanged()||!RegistrationQueue.queue(state).some(r=>r.id===row.id))return;mutate('/api/register',{id:e.id,registered:true,...(row.visit?{visit_start:row.start,visit_minutes:(new Date(row.end)-new Date(row.start))/60000}:{})})};
  bar.append(link,details,register);card.append(bar);
  const alternatives=RegistrationQueue.alternatives(state,e),panel=node('details');panel.append(node('summary','Review Alternatives ('+alternatives.length+')'),node('p','Other sessions in this activity or confirmed family. These may conflict with your plan or preferences; opening details does not replace your selection.','muted'));
  if(!alternatives.length)panel.append(node('p','No other sessions found.','muted'));
  for(const other of alternatives){const option=node('div','','session-option');option.append(node('strong',other.title),node('p',format(other.start,{dateStyle:'medium'})+' · '+time(other.start)+'–'+time(other.end)),node('p',other.location||'Location not supplied'),node('p',availabilityLabel(other)));
   const labels=[other.variant?'Variant: '+other.variant:'',other.convention_guest?'Convention Guest':'',other.registered?'Registered · Locked':'',other.excluded?other.preference_reason||'Excluded From Suggestions':'',!other.present?'Missing From Latest Import':''];option.append(node('p',labels.filter(Boolean).join(' · '),'muted'));
   const open=node('button','Review Session');open.disabled=busy;open.onclick=()=>show(other.id);option.append(open);panel.append(option);
  }
  card.append(panel);root.append(card);
 }
}
$('registration-view').onclick=()=>{view='registration';render()};
