// Reviewed classification edits use the existing Live Updates/Undo command.
let tournamentChoices={};
const classificationValue=value=>value===null||value===undefined?'':String(value);
function tournamentBusy(value){
 $('avoid-tournaments').disabled=value;$('review-tournaments').disabled=value;
 document.querySelectorAll('#tournaments-dialog input,#tournaments-dialog select,#tournaments-dialog button').forEach(e=>e.disabled=value&&e.id!=='tournaments-close');
 $('tournament-undo').disabled=value||!state.undo_count;
 $('tournament-apply').disabled=value||!Object.keys(tournamentChoices).length;
}
function tournamentRefresh(){
 $('avoid-tournaments').checked=state.tournaments.avoid;
 if($('tournaments-dialog').open)renderTournamentReview();
}
function renderTournamentDetail(e){
 $('activity-tournament').value=classificationValue(state.tournaments.activities[e.group_id]);
 $('tournament-preview').textContent=e.tournament?(e.tournament_excluded?'Tournament · Excluded From Suggestions':'Tournament'):'Not A Tournament';
 const count=state.events.filter(x=>x.group_id===e.group_id&&x.present).length;
 $('tournament-detail').textContent=count+' imported session'+(count===1?'':'s')+' in this activity. '+(e.family_name?'Family: '+e.family_name+' — '+(e.tournament_family?'Tournament':'Not A Tournament')+'. ':'No family; inherited classification is Not A Tournament. ')+(e.tournament_excluded?'Avoid Tournaments excludes suggestions. ':'')+(e.registered?'This recorded registration remains locked.':'');
}
function tournamentVisibleCandidates(){
 const q=$('tournament-search').value.trim().toLowerCase();
 return state.tournament_candidates.filter(c=>($('tournament-possible').checked||c.confidence==='strong')&&($('tournament-reviewed').checked||!(c.group_id in state.tournaments.activities))&&c.titles.join(' ').toLowerCase().includes(q));
}
function renderTournamentReview(){
 const candidates=tournamentVisibleCandidates(),selected=Object.keys(tournamentChoices);
 const sessions=state.events.filter(e=>e.present&&selected.includes(e.group_id)).length;
 $('tournament-count').textContent=candidates.length+' activity groups shown · '+selected.length+' selected labels affecting '+sessions+' sessions';
 $('tournament-list').replaceChildren();
 for(const c of candidates){
  const card=node('article','','tournament-review-card'),events=state.events.filter(e=>c.event_ids.includes(e.id)),title=c.titles.join(' / ');
  card.append(node('h3',title),node('p',c.session_count+' imported sessions · '+(c.confidence==='strong'?'Strong Evidence':'Possible Match'),'muted'),node('p',c.reasons.join(' '),'muted'));
  const current=events.every(e=>e.tournament)?'Tournament':events.some(e=>e.tournament)?'Mixed':'Not A Tournament';
  card.append(node('p','Current: '+current+(c.group_id in state.tournaments.activities?' · Activity Override':' · Inherited')));
  const label=node('label','Apply Classification '),select=document.createElement('select');select.setAttribute('aria-label','Tournament Review: '+title);
  select.append(new Option('Keep Current Setting','keep'),new Option('Tournament','true'),new Option('Not A Tournament','false'),new Option('Use Family Setting','inherit'));
  select.value=c.group_id in tournamentChoices?(tournamentChoices[c.group_id]===null?'inherit':String(tournamentChoices[c.group_id])):'keep';
  select.onchange=()=>{if(select.value==='keep')delete tournamentChoices[c.group_id];else tournamentChoices[c.group_id]=select.value==='inherit'?null:select.value==='true';renderTournamentReview();tournamentBusy(busy)};
  label.append(select);card.append(label);
  const details=node('details'),summary=node('summary','Inspect Sessions And Descriptions');details.append(summary);
  for(const e of events){const row=node('article');row.append(node('strong','#'+e.id+' · '+e.title),node('p',format(e.start,{dateStyle:'medium'})+' · '+time(e.start)+'–'+time(e.end)+(e.registered?' · Registered — Locked':''),'muted'),node('p',e.description||'No description supplied.'));details.append(row)}
  card.append(details);$('tournament-list').append(card);
 }
 if(!candidates.length)$('tournament-list').append(node('p','No review candidates match. You can still classify any activity in its event details.','muted'));
 tournamentBusy(busy);
}
function appendFamilyTournamentControl(card,g){
 const value=g.id in familyTournamentChanges?familyTournamentChanges[g.id]:state.tournaments.activities[g.id];
 const label=node('label','Activity Classification '),select=document.createElement('select');select.setAttribute('aria-label','Tournament Classification For '+g.name);
 select.append(new Option('Use Family Setting',''),new Option('Tournament','true'),new Option('Not A Tournament','false'));select.value=classificationValue(value);
 select.onchange=()=>{familyTournamentChanges[g.id]=select.value===''?null:select.value==='true';renderFamilyMembers()};
 label.append(select);card.append(label,node('p','Effective: '+((value??familyDraft.tournament)?'Tournament':'Not A Tournament')+'. Changes apply with Save Family.','muted'));
}
$('family-tournament').onchange=()=>{familyDraft.tournament=$('family-tournament').checked;renderFamilyMembers()};
$('activity-tournament').onchange=()=>{const e=state.events.find(e=>e.id===selected),value=$('activity-tournament').value;mutate('/api/tournaments',{changes:[{group_id:e.group_id,value:value===''?null:value==='true'}]},()=>show(selected))};
$('avoid-tournaments').onchange=()=>mutate('/api/tournaments',{avoid:$('avoid-tournaments').checked});
$('review-tournaments').onclick=()=>{tournamentChoices={};$('tournament-review-error').hidden=true;renderTournamentReview();$('tournaments-dialog').showModal()};
$('tournaments-close').onclick=()=>$('tournaments-dialog').close();
for(const id of ['tournament-search','tournament-possible','tournament-reviewed'])$(id).oninput=renderTournamentReview;
$('tournament-select').onclick=()=>{for(const c of tournamentVisibleCandidates())if(c.confidence==='strong'&&c.suggested!==null)tournamentChoices[c.group_id]=c.suggested;renderTournamentReview()};
$('tournament-clear').onclick=()=>{tournamentChoices={};renderTournamentReview()};
$('tournament-apply').onclick=async()=>{
 const changes=Object.entries(tournamentChoices).map(([group_id,value])=>({group_id,value}));
 await mutate('/api/tournaments',{changes},()=>{tournamentChoices={};renderTournamentReview()});
 $('tournament-review-error').textContent=$('error').textContent;$('tournament-review-error').hidden=!$('error').textContent;
};
$('tournament-undo').onclick=()=>mutate('/api/undo',{},()=>{tournamentChoices={};renderTournamentReview()});
