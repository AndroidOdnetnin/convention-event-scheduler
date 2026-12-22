function snapshotLabel(e){
 const estimate=e.availability_source==='CSV Estimate'?' (CSV Estimate)':'';
 return 'Event ID: '+e.id+' · Available Seats: '+(e.seats_available??'Unknown')+estimate+' · Waitlisted People: '+(e.wait_count??'Unknown');
}
function availabilityDetail(e){
 const counts=[];
 if(e.api_id){
  const at=e.api_imported_at?' · '+format(e.api_imported_at,{dateStyle:'medium',timeStyle:'short'}):'';
  counts.push('API Snapshot'+at+': '+(e.max_quantity??'unknown')+' total · '+(e.unreserved_quantity??'unknown')+' unreserved · '+(e.taken_count??'unknown')+' taken · '+(e.reserved_tickets??'unknown')+' reserved attendee tickets · '+(e.available_quantity??'unknown')+' available.');
 }
 if(e.max_tickets!=null||e.sold_count!=null){
  const at=e.csv_imported_at?' · '+format(e.csv_imported_at,{dateStyle:'medium',timeStyle:'short'}):'';
  counts.push('CSV Estimate'+at+': '+(e.sold_count??'unknown')+' sold out of '+(e.max_tickets??'unknown')+' total.');
 }
 return [availabilityLabel(e)+'.',...counts].join(' ');
}
if(typeof module!=='undefined')module.exports={snapshotLabel};
function waitlistChange(id,mode){return mutate('/api/waitlist',{id,mode},()=>{if($('details').open)show(selected)})}
function capacityChange(id,mode){return mutate('/api/availability',{id,mode},()=>{if($('details').open)show(selected)})}
function waitlistBusy(value){
 $('refresh-schedule').disabled=value;
 for(const id of ['mark-capacity','my-waitlist','exclude-waitlists'])$(id).disabled=value;
 $('waitlist-protection').disabled=value||!$('my-waitlist').checked;
}
function renderWaitlistSession(e){
 $('session-snapshot').textContent=snapshotLabel(e);
 $('mark-capacity').checked=e.availability_mode==='full';
 $('my-waitlist').checked=!!e.waitlisted;
 $('waitlist-protection').value=e.waitlist_mode||'strict';
 $('waitlist-session-note').textContent=e.registered?'Confirmed registration stays locked. A retained waitlist record does not create a second reservation.':e.waitlisted&&!e.waitlist_active?'Waitlist record retained, but this is not a fixed session. No waitlist time is reserved.':'Waitlisted means not confirmed. Strict Reservation protects the full session and transition buffers. Allow Priority Alternatives permits explicit priorities to overlap, with a warning.';
 waitlistBusy(busy);
}
function waitlistsRefresh(){
 $('exclude-waitlists').checked=!!state.exclude_waitlists;
 $('refresh-schedule').hidden=!state.schedule_stale;
 for(const [id,title,predicate] of [['my-waitlist-panel','My Waitlist',e=>e.waitlisted],['capacity-panel','Marked At Capacity',e=>e.availability_mode==='full']]){
  const root=$(id+'-list'),rows=state.events.filter(predicate);root.replaceChildren();$(id+'-heading').textContent=title+' ('+rows.length+')';
  for(const e of rows){
   const row=node('article','','waitlist-row'),text=node('div');text.append(node('strong',e.title),node('p',format(e.start,{dateStyle:'medium'})+' · '+time(e.start)+'–'+time(e.end)),node('p',snapshotLabel(e),'muted'));
   if(!e.present)text.append(node('p','Missing From Latest Import — verify the last known time.','notice'));
   if(id==='my-waitlist-panel'){
    text.append(node('p',e.registered?'Registered · Locked':!e.waitlist_active?'Waitlist Record · No Time Reserved':e.waitlist_mode==='priority'?'Waitlisted — Not Confirmed · Priority Alternatives Allowed':'Waitlisted — Not Confirmed · Time Reserved','notice'));
    if(state.schedule?.waitlist_conflicts?.some(c=>c.id===e.id))text.append(node('p','Conflict — review the calendar warning before choosing an alternative.','warning-box'));
   }
   const buttons=node('div','','change-controls'),edit=node('button','Edit Session','pref-control'),clear=node('button',id==='my-waitlist-panel'?'Clear My Waitlist Record':'Clear Capacity Override','pref-control');
   edit.disabled=clear.disabled=busy;edit.onclick=()=>show(e.id);
   clear.onclick=()=>id==='my-waitlist-panel'?waitlistChange(e.id,'none'):capacityChange(e.id,'imported');buttons.append(edit,clear);row.append(text,buttons);root.append(row);
  }
  if(!rows.length)root.append(node('p',id==='my-waitlist-panel'?'No personal waitlist records.':'No manual capacity overrides.','muted'));
 }
}
if(typeof document!=='undefined'){
 $('exclude-waitlists').onchange=()=>mutate('/api/waitlist-filter',{enabled:$('exclude-waitlists').checked});
 $('refresh-schedule').onclick=()=>mutate('/api/settings',{gap_minutes:state.schedule?.gap_minutes??15,avoid_repeats:state.schedule?.avoid_repeats??true});
 for(const id of ['my-waitlist-panel','capacity-panel'])rememberSectionState($(id));
 $('mark-capacity').onchange=()=>capacityChange(selected,$('mark-capacity').checked?'full':'imported');
 $('my-waitlist').onchange=()=>waitlistChange(selected,$('my-waitlist').checked?'strict':'none');
 $('waitlist-protection').onchange=()=>waitlistChange(selected,$('waitlist-protection').value);
 if(state.events)waitlistsRefresh();
}
