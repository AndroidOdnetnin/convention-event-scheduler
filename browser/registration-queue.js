// Pure selection: only the current schedule supplies queue membership.
const RegistrationQueue=(()=>{
 const order=(a,b)=>new Date(a.start)-new Date(b.start)||String(a.id).localeCompare(String(b.id));
 function queue(state){
  if(!state.schedule||state.schedule_stale)return [];
  const events=new Map(state.events.map(e=>[e.id,e]));
  const eligible=e=>e&&e.present&&!e.registered&&e.availability!=='no_registration'&&state.visit_configs?.[e.group_id]?.mode!=='deadline';
  const rows=[];
  for(const id of state.schedule.ids||[]){const e=events.get(id);if(eligible(e)&&state.visit_configs?.[e.group_id]?.mode!=='flexible')rows.push({id:e.id,start:e.start,end:e.end,event:e,visit:null})}
  for(const visit of state.schedule.visits||[]){const e=events.get(visit.source_id);if(eligible(e))rows.push({id:visit.id,start:visit.start,end:visit.end,event:e,visit})}
  return rows.sort(order);
 }
 function alternatives(state,current){return state.events.filter(e=>e.id!==current.id&&(e.present||e.registered)&&(e.group_id===current.group_id||(current.family_id&&e.family_id===current.family_id))).sort(order)}
 function sourceUrl(e){return 'https://tabletop.events/conventions/'+encodeURIComponent(e.edition)+'/schedule/'+encodeURIComponent(e.id)}
 return {queue,alternatives,sourceUrl};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=RegistrationQueue;
