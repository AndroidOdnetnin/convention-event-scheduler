// Only the plan named in this page receives its writes; another tab may use another plan.
let planAction='new';
function plansBusy(value){
 const disabled=value||improvementSending||!state.plan_id;
 for(const id of ['current-plan','plan-new','plan-duplicate','plan-rename','plan-name','plan-save','plan-cancel'])$(id).disabled=disabled;
}
function plansRefresh(){
 $('current-plan').replaceChildren(...(state.plans||[]).map(p=>new Option(p.name,p.id)));
 $('current-plan').value=state.plan_id||'';
 document.title=(state.plan_name?state.plan_name+' · ':'')+'Convention Planner · Prototype';
 $('plan-description').textContent='Editing '+(state.plan_name||'your plan')+'. Choices, registrations, Undo and search results belong to this plan. Switching stops its running search and keeps the best result.';
 plansBusy(busy);
}
function openPlanDialog(action){
 if(busy||improvementSending)return;
 planAction=action;
 $('plan-dialog-title').textContent={new:'New Plan',duplicate:'Duplicate Plan',rename:'Rename Plan'}[action];
 $('plan-source').textContent='Current plan: '+state.plan_name;
 $('plan-help').textContent=action==='new'?'Keep this catalog, activity and family mappings, BGG links, guest/tournament labels, availability rules, and participation/deadline setup. Start neutral: clear preferences, priorities, registrations, meal/attendance rules, session limits, and guest/variant preferences. Use default visit lengths, a 15-minute session buffer and Avoid Repeats. Avoid Tournaments starts off.':action==='duplicate'?'Copy this plan’s convention setup, personal choices, registrations and saved schedule. The copy has its own Undo and search history; neither history is copied.':'Change only this plan’s name. Its choices, schedule and Undo history stay the same.';
 $('plan-name').value=action==='rename'?state.plan_name:action==='duplicate'?state.plan_name+' Copy':'';
 $('plan-save').textContent=action==='rename'?'Save Name':'Create Plan';$('plan-error').hidden=true;$('plan-dialog').showModal();$('plan-name').focus();
}
function clearPlanDrafts(){
 clearTimeout(settingsTimer);clearTimeout(improvementTimer);improvementStatus=null;
 for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close();
 selected=null;selectedVisit=null;familyDraft=null;familyGuestDraft=null;familyGuestChanges={};familyTournamentChanges={};familyPickerGroup=null;tournamentChoices={};
 $('session-limit-day').value='';$('family-editor').hidden=true;$('family-select').value='';
 for(const id of ['search','type','age-filter','day','preference-search','match-search','family-group-search'])$(id).value='';
 $('registered').checked=false;$('hide-avoided').checked=false;
 $('change-summary').textContent='';error('');
}
async function planCommand(action,payload){
 if(busy||improvementSending)return;
 clearTimeout(settingsTimer);setBusy(true);$('plan-error').hidden=true;
 try{
  const previous=state.plan_id,data=await request('/api/'+action,{...payload,revision:state.revision});
  if(data.plan_id!==previous)clearPlanDrafts();else $('plan-dialog').close();
  update(data);$('change-summary').textContent=action==='plan-rename'?'Plan renamed.':'Now editing '+data.plan_name+'. Other plans are unchanged.';
 }catch(e){
  $('plan-error').textContent=e.message;$('plan-error').hidden=false;error(e.message);plansRefresh();
 }finally{setBusy(false);render();plansBusy(false)}
}
$('plan-new').onclick=()=>openPlanDialog('new');$('plan-duplicate').onclick=()=>openPlanDialog('duplicate');$('plan-rename').onclick=()=>openPlanDialog('rename');
$('plan-cancel').onclick=()=>$('plan-dialog').close();
$('plan-dialog').addEventListener('cancel',event=>{if(busy)event.preventDefault()});
$('plan-save').onclick=()=>{
 if(!$('plan-name').reportValidity())return;
 planCommand(planAction==='rename'?'plan-rename':'plan-create',{name:$('plan-name').value,mode:planAction});
};
$('plan-name').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();$('plan-save').click()}});
$('current-plan').onchange=()=>{if($('current-plan').value!==state.plan_id)planCommand('plan-switch',{target:$('current-plan').value})};
if(state.plan_id)plansRefresh();
