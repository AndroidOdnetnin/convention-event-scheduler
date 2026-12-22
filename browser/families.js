// Draft family editing is local UI state; only Save/Remove/Dismiss commits a command.
let familyDraft=null, familyGuestDraft=null, familyGuestChanges={}, familyTournamentChanges={}, familyCandidateLimit=60, familyPickerGroup=null;
function sessionCount(n){return n+' '+(n===1?'session':'sessions')}
function familyEvents(group){return state.events.filter(e=>e.group_id===group&&(e.present||e.registered))}
function familyBusy(value){
 document.querySelectorAll('#families-dialog input,#families-dialog select,#families-dialog button').forEach(e=>e.disabled=value&&e.id!=='families-close');
 $('delete-family').disabled=value||!familyDraft?.id;$('family-undo').disabled=value||!state.undo_count;
 document.querySelectorAll('[data-family-occupied]').forEach(e=>e.disabled=true);
 document.querySelectorAll('#family-picker select,#family-picker button').forEach(e=>e.disabled=value);
 $('save-family').disabled=value||!familyDraft||!Object.keys(familyDraft.members).length;
}
function familyRefresh(){
 const selected=$('family-select').value;
 $('family-select').replaceChildren(new Option('Choose A Family',''),...Object.entries(state.families||{}).map(([id,f])=>new Option(f.name,id)));
 $('family-select').value=selected;renderMatches();renderDifferentGames();renderFamilyOverview();familyBusy(busy);
}
function renderMatches(){
 const query=$('match-search').value.trim().toLowerCase(),dismissed=new Set(state.dismissed_matches||[]);
 const matches=(state.family_matches||[]).filter(m=>!dismissed.has(m.key)&&($('possible-matches').checked||m.confidence==='strong')&&[m.name,...m.groups.map(id=>state.groups.find(g=>g.id===id)?.name||'')].join(' ').toLowerCase().includes(query));
 $('match-count').textContent=matches.length+' matching suggestions across the full catalog · '+dismissed.size+' dismissed';
 $('match-list').replaceChildren();
 for(const m of matches){
  const card=node('article','','match-card');card.append(node('h3',m.name),node('p',(m.confidence==='strong'?'Strong Match':'Possible Match')+' · '+m.groups.length+' titles · '+m.session_count+' sessions'));
  for(const id of m.groups){const g=state.groups.find(g=>g.id===id);card.append(node('p',(g?.name||id)+' — '+sessionCount(familyEvents(id).length),'muted'))}
  card.append(node('p',m.reasons.join(' '),'muted'));
  const comparison=node('details'),heading=node('summary','Compare Activities');comparison.append(heading);
  const columns=node('div','','match-comparison');
  for(const id of m.groups){
   const group=state.groups.find(g=>g.id===id),rows=familyEvents(id),owner=Object.entries(state.families).find(([key,f])=>id in f.members),column=node('article','','comparison-activity');
   column.append(node('h4',group?.name||id),node('p',sessionCount(rows.length)));
   column.append(node('p',owner?'Family: '+owner[1].name+' · Variant: '+owner[1].members[id]:'No family assigned','muted'));
   if(owner){const base=node('p'),variant=node('p');renderBggLink(base,owner[1].bgg_id,'Base Game On BGG');renderBggLink(variant,owner[1].variant_bgg_ids?.[owner[1].members[id]],'Variant On BGG');column.append(base,variant)}
   for(const e of rows){const source=node('details');source.append(node('summary',e.title+' · '+format(e.start,{dateStyle:'medium'})+' '+time(e.start)),node('p',e.description||'No description supplied.'));column.append(source)}
   columns.append(column);
  }
  comparison.append(columns,node('p','Shared wording and BGG references are clues, not proof. Confirm which activities belong together.','muted'));
  const pairs=node('div','','bar');const left=document.createElement('select'),right=document.createElement('select');
  left.setAttribute('aria-label','First Activity For Different Games');right.setAttribute('aria-label','Second Activity For Different Games');
  for(const id of m.groups){const name=state.groups.find(g=>g.id===id)?.name||id;left.append(new Option(name,id));right.append(new Option(name,id))}right.value=m.groups[1];
  const different=node('button','Different Games');different.type='button';
  const sync=()=>different.disabled=busy||left.value===right.value;left.onchange=sync;right.onchange=sync;
  different.onclick=()=>familyCommand('/api/different-games',{groups:[left.value,right.value]});
  pairs.append(left,right,different);comparison.append(node('p','Choose a pair to hide until you reverse its Different Games decision.'),pairs);card.append(comparison);
  const bar=node('div','','bar'),dismiss=node('button','Dismiss Suggestion');
  const owners=Object.entries(state.families).filter(([id,f])=>m.groups.some(g=>g in f.members));
  if(!owners.length){const review=node('button','Review New Family');review.onclick=()=>openFamily(null,m);bar.append(review)}
  else for(const [id,f] of owners){const review=node('button','Review In '+f.name);review.onclick=()=>{
   openFamily(id);
   for(const g of m.groups)if(!Object.values(state.families).some(other=>g in other.members))familyDraft.members[g]=/deluxe/i.test(state.groups.find(x=>x.id===g)?.name||'')?'Deluxe':'Standard';
   renderFamilyMembers();renderVariantOptions();
   if(owners.length>1){$('family-error').textContent='Some activities belong to other families and were not added. Review their existing mappings separately.';$('family-error').hidden=false}
  };bar.append(review)}
  dismiss.onclick=()=>familyCommand('/api/dismiss-match',{key:m.key});bar.append(dismiss);card.append(bar);$('match-list').append(card);
 }
 if(!matches.length)$('match-list').append(node('p','No suggestions match this view. You can enable possible matches or create a family manually.','muted'));
}
function openFamily(id=null,match=null){
 const saved=id?state.families[id]:null;familyCandidateLimit=60;
 familyGuestDraft=structuredClone(state.session_rules);familyGuestChanges={};familyTournamentChanges={};
 familyDraft=saved?{id,bgg_id:null,variant_bgg_ids:{},tournament:false,guest_policy:'prefer',...structuredClone(saved)}:{id:null,bgg_id:null,variant_bgg_ids:{},tournament:false,guest_policy:'prefer',name:match?.name||'',repeat_rule:'family',priority:false,preferred_variant:null,required_variants:[],members:{}};
 if(match)for(const g of match.groups)familyDraft.members[g]=/deluxe/i.test(state.groups.find(x=>x.id===g)?.name||'')?'Deluxe':'Standard';
 if(match&&Object.values(familyDraft.members).includes('Deluxe'))familyDraft.preferred_variant='Deluxe';
 $('family-editor').hidden=false;$('family-editor-heading').textContent=id?'Edit Family':'Review Family Draft';
 $('family-tournament').checked=familyDraft.tournament;
 $('family-guest-policy').value=familyDraft.guest_policy;
 $('family-bgg').value=familyDraft.bgg_id||'';renderBggLink($('family-bgg-link'),familyDraft.bgg_id,'Base Game On BGG');
 $('family-name').value=familyDraft.name;$('family-repeat').value=familyDraft.repeat_rule;$('family-priority').checked=familyDraft.priority;$('family-group-search').value='';$('family-select').value=id||'';
 $('family-error').hidden=true;renderFamilyMembers();renderVariantOptions();familyBusy(busy);$('family-editor-heading').scrollIntoView({block:'start'});
}
function renderFamilyMembers(){
 if(!familyDraft)return;
 const members=familyDraft.members;
 const selected=Object.keys(members);$('family-member-count').textContent=selected.length+' selected groups · '+selected.reduce((n,g)=>n+familyEvents(g).length,0)+' sessions. Uncheck an activity to remove it from this draft.';
 const expanded=new Set([...document.querySelectorAll('#family-members details[open]')].map(e=>e.dataset.group));
 $('family-members').replaceChildren();
 const groups=state.groups.filter(g=>g.id in members);
 for(const g of groups){
  const rows=familyEvents(g.id),other=Object.entries(state.families||{}).find(([id,f])=>id!==familyDraft.id&&g.id in f.members),card=node('div','','family-member'),bar=node('div','','bar');
  const label=node('label'),box=document.createElement('input');box.type='checkbox';box.checked=g.id in members;box.setAttribute('aria-label','Include '+g.name);if(other){box.disabled=true;box.dataset.familyOccupied='true'}label.append(box,document.createTextNode(' '+g.name+' ('+sessionCount(rows.length)+')'));bar.append(label);
  if(g.id in members){const vl=node('label','Variant '),input=document.createElement('input');input.value=members[g.id];input.maxLength=100;input.setAttribute('aria-label','Variant For '+g.name);input.onchange=()=>{const old=members[g.id],next=input.value.trim();members[g.id]=next;if(!Object.values(members).includes(old)&&!familyDraft.variant_bgg_ids[next]&&familyDraft.variant_bgg_ids[old]){familyDraft.variant_bgg_ids[next]=familyDraft.variant_bgg_ids[old];delete familyDraft.variant_bgg_ids[old]}renderVariantOptions();renderMembershipPreview()};vl.append(input);bar.append(vl)}
  box.onchange=()=>{if(box.checked)members[g.id]=/deluxe/i.test(g.name)?'Deluxe':'Standard';else delete members[g.id];renderFamilyMembers();renderVariantOptions()};card.append(bar);
  if(g.id in members&&typeof appendFamilyTournamentControl==='function')appendFamilyTournamentControl(card,g);
  if(other)card.append(node('p','Already belongs to '+other[1].name+'. Choose that saved family to edit its membership.','notice'));
  const details=node('details'),summary=node('summary','Inspect '+rows.length+' '+(rows.length===1?'Session':'Sessions'));details.dataset.group=g.id;details.open=expanded.has(g.id);details.append(summary);
  for(const e of rows){const item=node('article');item.append(node('strong',e.title),node('p',format(e.start,{dateStyle:'medium'})+' · '+time(e.start)+'–'+time(e.end)+' · '+(e.location||'Location not supplied')+' · '+(e.host||'Host not supplied'),'muted'),node('p',typeName(e.type)+' · '+(e.age_range||'Age not supplied')+' · '+availabilityLabel(e)+(e.registered?' · Registered · Locked':''),'muted'),node('p',e.description||'No description supplied.'));if(g.id in members)appendFamilyGuestControls(item,e);details.append(item)}
  card.append(details);$('family-members').append(card);
 }
 if(!groups.length)$('family-members').append(node('p','No activities selected yet. Choose activities above.','muted'));
 renderFamilyCandidates();renderMembershipPreview();
}
function renderVariantOptions(){
 const variants=[...new Set(Object.values(familyDraft.members).filter(Boolean))].sort();
 if(!variants.includes(familyDraft.preferred_variant))familyDraft.preferred_variant=null;
 familyDraft.required_variants=familyDraft.required_variants.filter(v=>variants.includes(v));
 $('family-preferred').replaceChildren(new Option('No Preference',''),...variants.map(v=>new Option(v,v)));$('family-preferred').value=familyDraft.preferred_variant||'';
 renderVariantBgg(variants);
 $('family-required').replaceChildren();
 for(const v of variants){const label=node('label'),box=document.createElement('input');box.type='checkbox';box.checked=familyDraft.required_variants.includes(v);box.setAttribute('aria-label','Require '+v);box.onchange=()=>{familyDraft.required_variants=box.checked?[...familyDraft.required_variants,v]:familyDraft.required_variants.filter(x=>x!==v)};label.append(box,document.createTextNode(' '+v));$('family-required').append(label)}
}
async function familyCommand(path,payload,after){
 $('family-error').hidden=true;await mutate(path,payload,()=>{if(after)after();familyRefresh()});
 const message=$('error').textContent;if(message){$('family-error').textContent=message;$('family-error').hidden=false}
}
$('review-families').onclick=()=>{familyRefresh();$('families-dialog').showModal()};
$('families-close').onclick=()=>$('families-dialog').close();
$('match-search').oninput=renderMatches;$('possible-matches').onchange=renderMatches;
$('restore-matches').onclick=()=>familyCommand('/api/dismiss-match',{restore:true});
$('new-family').onclick=()=>openFamily();$('family-select').onchange=()=>{if($('family-select').value)openFamily($('family-select').value)};
$('family-group-search').oninput=()=>{familyCandidateLimit=60;renderFamilyCandidates()};
$('family-preferred').onchange=()=>familyDraft.preferred_variant=$('family-preferred').value||null;
$('save-family').onclick=()=>{
 if(!familyDraft||!$('family-name').reportValidity())return;
 for(const input of document.querySelectorAll('#family-editor .bgg-id'))if(!input.reportValidity())return;
 familyDraft.bgg_id=$('family-bgg').value.trim()||null;
 const variants=new Set(Object.values(familyDraft.members));familyDraft.variant_bgg_ids=Object.fromEntries(Object.entries(familyDraft.variant_bgg_ids).filter(([v,id])=>variants.has(v)&&id));
 const {id,...config}=familyDraft;config.name=$('family-name').value;config.repeat_rule=$('family-repeat').value;config.priority=$('family-priority').checked;
 familyCommand('/api/family',{id,config,tournament_changes:Object.entries(familyTournamentChanges).filter(([g])=>g in config.members).map(([group_id,value])=>({group_id,value})),guest_changes:Object.values(familyGuestChanges).filter(c=>state.events.some(e=>e.id===c.id&&e.group_id in config.members))},()=>{const saved=id||Object.keys(state.families).find(k=>state.families[k].name===config.name.trim());openFamily(saved)});
};
$('delete-family').onclick=()=>{if(familyDraft?.id)familyCommand('/api/family',{id:familyDraft.id,config:null},()=>{familyDraft=null;$('family-editor').hidden=true})};
$('family-undo').onclick=()=>familyCommand('/api/undo',{},()=>{familyDraft=null;$('family-editor').hidden=true});

function renderBggLink(container,id,label){
 container.replaceChildren();const value=String(id??'').trim().replace(/^0+/,'');
 if(!/^[0-9]{1,12}$/.test(value))return;
 const link=node('a',label);link.href='https://boardgamegeek.com/boardgame/'+value;link.target='_blank';link.rel='noopener noreferrer';container.append(link);
}
function renderVariantBgg(variants){
 $('variant-bgg-fields').replaceChildren();
 for(const v of variants){
  const row=node('div','','bgg-reference'),label=node('label',v+' BGG ID (Optional) '),input=document.createElement('input'),link=node('span');
  input.className='bgg-id';input.inputMode='numeric';input.pattern='[0-9]+';input.maxLength=12;input.placeholder='Numeric ID';input.value=familyDraft.variant_bgg_ids[v]||'';input.setAttribute('aria-label','BGG ID For '+v);
  input.oninput=()=>{familyDraft.variant_bgg_ids[v]=input.value.trim();renderBggLink(link,input.value,v+' On BGG')};
  renderBggLink(link,input.value,v+' On BGG');label.append(input);row.append(label,link);$('variant-bgg-fields').append(row);
 }
}
function renderFamilyOverview(){
 const all=Object.entries(state.families||{}),query=$('family-overview-search').value.trim().toLowerCase();
 const shown=all.filter(([id,f])=>[f.name,...Object.values(f.members),...Object.keys(f.members).map(g=>state.groups.find(x=>x.id===g)?.name||'')].join(' ').toLowerCase().includes(query));
 $('family-overview-count').textContent=shown.length+' of '+all.length+' saved families · '+all.reduce((n,[id,f])=>n+Object.keys(f.members).length,0)+' mapped activity groups';$('family-overview').replaceChildren();
 for(const [id,f] of shown){
  const card=node('article','','family-map'),header=node('div','','dialogbar'),edit=node('button','Edit Family');edit.setAttribute('aria-label','Edit Family: '+f.name);edit.onclick=()=>openFamily(id);header.append(node('h3',f.name),edit);card.append(header);
  card.append(node('p',({'default':'Use Convention Repeat Rule','family':'One Session Per Family','variant':'One Session Per Variant'}[f.repeat_rule])+' · Preferred: '+(f.preferred_variant||'No Preference')+(f.priority?' · Family Prioritized':''),'muted'));
  if(f.tournament)card.append(node('p','Tournament Family','notice'));
  const guests=Object.keys(f.members).flatMap(familyEvents).filter(e=>e.convention_guest);card.append(node('p','Convention Guests: '+guests.length+' · '+guestPolicyLabels[f.guest_policy||'prefer'],'muted'));
  const base=node('p');renderBggLink(base,f.bgg_id,'Base Game On BGG');if(f.bgg_id)card.append(base);
  const table=node('table'),head=node('thead'),hr=node('tr');for(const title of ['Variant','Mapped Activity Group','Sessions','BGG Reference'])hr.append(node('th',title));head.append(hr);table.append(head);const body=node('tbody');
  for(const [group,variant] of Object.entries(f.members).sort((a,b)=>a[1].localeCompare(b[1]))){
   const row=node('tr'),name=state.groups.find(g=>g.id===group)?.name||'Missing Activity Group',events=familyEvents(group),details=node('details'),summary=node('summary',events.length+' '+(events.length===1?'Session':'Sessions'));
   details.append(summary);for(const e of events)details.append(node('p',e.title+' · '+format(e.start,{dateStyle:'medium'})+' '+time(e.start)+'–'+time(e.end)+(e.registered?' · Registered · Locked':'')));
   const sessions=node('td');sessions.append(details);const bgg=node('td');renderBggLink(bgg,f.variant_bgg_ids?.[variant],variant+' On BGG');if(!bgg.childNodes.length)bgg.textContent='—';
   row.append(node('td',variant+(f.required_variants.includes(variant)?' · Required':'')),node('td',name),sessions,bgg);body.append(row);
  }
  table.append(body);card.append(table);$('family-overview').append(card);
 }
 if(!shown.length)$('family-overview').append(node('p',all.length?'No saved families match this search.':'No saved families yet. Review a suggestion or create a family manually, then choose Save Family. Unsaved drafts do not appear here.','muted'));
}
$('family-bgg').oninput=()=>{if(familyDraft)familyDraft.bgg_id=$('family-bgg').value.trim()||null;renderBggLink($('family-bgg-link'),$('family-bgg').value,'Base Game On BGG')};
$('family-overview-search').oninput=renderFamilyOverview;
$('view-families').onclick=()=>{familyRefresh();$('family-overview-panel').open=true;$('families-dialog').showModal();$('family-overview-panel').scrollIntoView({block:'start'})};

$('family-guest-policy').onchange=()=>{familyDraft.guest_policy=$('family-guest-policy').value;renderFamilyMembers()};
function appendFamilyGuestControls(item,e){
 const rule=familyGuestDraft.session[e.id]||{guest:null,policy:null},listing=familyGuestDraft.title[e.listing_key]||{},guest=rule.guest??listing.guest??false;
 const bar=node('div','','bar'),label=node('label'),box=document.createElement('input');box.type='checkbox';box.checked=guest;box.setAttribute('aria-label','Convention Guest For Session '+e.id);label.append(box,document.createTextNode(' Convention Guest'));
 const policyLabel=node('label','Guest Session Preference '),select=document.createElement('select');select.setAttribute('aria-label','Guest Preference For Session '+e.id);
 select.append(new Option(listing.policy?'Use Listing Preference':'Use Family Default',''),...Object.entries(guestPolicyLabels).map(([value,name])=>new Option(name,value)));select.value=rule.policy||'';
 const effective=node('p',(guest?'Convention Guest · '+guestPolicyLabels[rule.policy||listing.policy||familyDraft.guest_policy]:'Not marked as a convention guest.')+' Changes apply with Save Family.','muted');
 function change(values){const next={...rule,...values};familyGuestDraft.session[e.id]=next;familyGuestChanges[e.id]={id:e.id,scope:'session',...next};renderFamilyMembers()}
 box.onchange=()=>change({guest:box.checked,...(!box.checked?{policy:null}:{})});select.onchange=()=>change({policy:select.value||null});
 const inherit=node('button','Use Listing Guest Settings');inherit.type='button';inherit.onclick=()=>change({guest:null,policy:null});
 policyLabel.append(select);bar.append(label,policyLabel,inherit);item.append(bar,effective);
}

function renderFamilyCandidates(){
 if(!familyDraft)return;
 const matches=FamilyMembership.searchGroups(state.groups,state.events,$('family-group-search').value).filter(g=>!(g.id in familyDraft.members));
 const shown=matches.slice(0,familyCandidateLimit);$('family-candidate-count').textContent=shown.length+' of '+matches.length+' matching activities not selected · searches all '+state.groups.length+' activity groups';
 $('family-candidates').replaceChildren();
 for(const g of shown){
  const rows=familyEvents(g.id),other=Object.entries(state.families||{}).find(([id,f])=>id!==familyDraft.id&&g.id in f.members),card=node('article','','family-member'),label=node('label'),box=document.createElement('input');
  box.type='checkbox';box.setAttribute('aria-label','Add Activity: '+g.name);box.disabled=busy||!!other;if(other)box.dataset.familyOccupied='true';
  label.append(box,document.createTextNode(' '+g.name+' · '+sessionCount(rows.length)));card.append(label);
  if(other)card.append(node('p','Already in '+other[1].name+'. Edit that family to remove it before adding it here.','notice'));
  box.onchange=()=>{if(box.checked){familyDraft.members[g.id]=/deluxe/i.test(g.name)?'Deluxe':'Standard';renderFamilyMembers();renderVariantOptions();familyBusy(busy)}};
  const details=node('details');details.append(node('summary','Inspect '+sessionCount(rows.length)));
  for(const e of rows)details.append(node('strong',e.title),node('p',format(e.start,{dateStyle:'medium'})+' · '+time(e.start)+'–'+time(e.end)+(e.registered?' · Registered — Locked':''),'muted'),node('p',e.description||'No description supplied.'));
  card.append(details);$('family-candidates').append(card);
 }
 if(!shown.length)$('family-candidates').append(node('p','No additional activities match. Selected activities remain below.','muted'));
 $('family-more').hidden=shown.length===matches.length;
}
function renderMembershipPreview(){
 if(!familyDraft)return;
 const before=state.families[familyDraft.id]?.members||{},p=FamilyMembership.preview(before,familyDraft.members,state.groups,state.events),counts={};
 for(const row of p.rows)counts[row.change]=(counts[row.change]||0)+1;
 $('family-preview-count').textContent=p.groupCount+' activities · '+p.sessionCount+' sessions · '+p.registeredCount+' recorded registrations · '+(counts.Added||0)+' added · '+(counts.Removed||0)+' removed · '+(counts['Variant Changed']||0)+' variant changes';
 const table=node('table'),head=node('thead'),header=node('tr');for(const t of ['Activity','Variant','Sessions','Change'])header.append(node('th',t));head.append(header);table.append(head);const body=node('tbody');
 for(const row of p.rows){const tr=node('tr');tr.append(node('td',row.name),node('td',row.change==='Variant Changed'?row.before+' → '+row.after:row.after||row.before),node('td',String(row.sessionCount)),node('td',row.change));body.append(tr)}
 table.append(body);$('family-preview-rows').replaceChildren(table);
 $('save-family').disabled=busy||!p.groupCount;
}
$('family-more').onclick=()=>{familyCandidateLimit+=60;renderFamilyCandidates()};
$('event-family-action').onclick=()=>{
 const e=state.events.find(e=>e.id===selected);
 if(e.family_id){$('details').close();familyRefresh();$('families-dialog').showModal();openFamily(e.family_id);return}
 familyPickerGroup=e.group_id;
 $('family-picker-source').textContent=(groupFor(e)?.name||e.title)+' · '+sessionCount(familyEvents(e.group_id).length)+' will be included.';
 $('family-picker-target').replaceChildren(new Option('Create A New Family',''),...Object.entries(state.families).sort((a,b)=>a[1].name.localeCompare(b[1].name)).map(([id,f])=>new Option(f.name,id)));
 $('family-picker').showModal();
};
$('family-picker-close').onclick=()=>$('family-picker').close();
$('family-picker-review').onclick=()=>{
 const group=state.groups.find(g=>g.id===familyPickerGroup),id=$('family-picker-target').value;
 if(!group)return;
 $('family-picker').close();$('details').close();familyRefresh();$('families-dialog').showModal();
 openFamily(id||null,id?null:{name:group.name,groups:[group.id]});
 if(id){familyDraft.members[group.id]=/deluxe/i.test(group.name)?'Deluxe':'Standard';renderFamilyMembers();renderVariantOptions()}
 $('family-group-search').value=group.name;renderFamilyCandidates();familyBusy(busy);
};

function renderDifferentGames(){
 const decisions=state.different_games||[];$('different-games-count').textContent=decisions.length+' hidden pairs';$('different-games-list').replaceChildren();
 for(const pair of decisions){const row=node('div','','match-card'),names=pair.map(id=>state.groups.find(g=>g.id===id)?.name||'Missing Activity ('+id+')'),reverse=node('button','Reverse Decision');
  row.append(node('p',names.join(' / ')));reverse.setAttribute('aria-label','Reverse Decision: '+names.join(' / '));reverse.onclick=()=>familyCommand('/api/different-games',{groups:pair,restore:true});row.append(reverse);$('different-games-list').append(row);
 }
 if(!decisions.length)$('different-games-list').append(node('p','No pairs marked as different games.','muted'));
}
