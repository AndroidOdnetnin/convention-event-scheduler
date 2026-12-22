function filterPreferenceChanges(rows,query,category){
 const q=query.trim().toLowerCase();
 return rows.filter(r=>(category==='All'||r.category===category)&&[r.name,r.setting,r.current,r.reset_to].join(' ').toLowerCase().includes(q));
}
function preferenceChangeCounts(rows){return rows.reduce((counts,r)=>{counts[r.category]=(counts[r.category]||0)+1;return counts},{})}
if(typeof module!=='undefined')module.exports={filterPreferenceChanges,preferenceChangeCounts};
function preferenceChangesRefresh(){
 const rows=state.preference_changes||[],counts=preferenceChangeCounts(rows),category=$('changes-category').value||'All';
 $('changes-category').replaceChildren(...['All','Activities','Families','Sessions','Event Types','Age Ranges'].map(c=>new Option(c+' ('+(c==='All'?rows.length:counts[c]||0)+')',c)));
 $('changes-category').value=category;
 $('changes-heading').textContent='My Preference Changes ('+rows.length+')';
 const visible=filterPreferenceChanges(rows,$('changes-search').value,category),root=$('changes-list');root.replaceChildren();
 $('changes-count').textContent=visible.length+' of '+rows.length+' custom settings';
 for(const r of visible){
  const card=node('article','','preference-change'),info=node('div');
  info.append(node('strong',r.name),node('p',r.category+' · '+r.setting,'muted'),node('p','Current: '+r.current),node('p','Reset To: '+r.reset_to,'change-reset-preview'));
  const controls=node('div','','change-controls');
  if(r.editor==='slider'){
   const slider=node('div');preferenceSlider(slider,r.value,{label:r.name+' — '+r.setting,focusKey:'change-'+r.key,onCommit:level=>mutate('/api/preference',{...r.payload,level})});controls.append(slider);
  }else if(r.editor==='family'||r.event_id){
   const edit=node('button','Edit');edit.className='pref-control';edit.disabled=busy;edit.setAttribute('aria-label','Edit '+r.name+' — '+r.setting);
   edit.onclick=()=>{if(r.editor==='family'){familyRefresh();$('families-dialog').showModal();openFamily(r.target)}else show(r.event_id)};controls.append(edit);
  }
  const reset=node('button',r.editor==='slider'&&r.payload.scope==='activities'?'Use Type And Age Preferences':r.action==='session-rule'?'Use Inherited Setting':'Reset This Setting');reset.className='pref-control';reset.disabled=busy;
  reset.setAttribute('aria-label','Reset '+r.name+' — '+r.setting+' to '+r.reset_to);
  reset.onclick=()=>{if(!busy)mutate('/api/'+r.action,r.payload)};controls.append(reset);
  card.append(info,controls);root.append(card);
 }
 if(!visible.length)root.append(node('p',rows.length?'No custom settings match these filters.':'No preference overrides. Your settings use their defaults.','muted'));
}
if(typeof document!=='undefined'){
 rememberSectionState($('preference-changes-panel'));
 $('changes-search').addEventListener('input',preferenceChangesRefresh);
 $('changes-category').addEventListener('change',preferenceChangesRefresh);
 $('changes-clear').onclick=()=>{$('changes-search').value='';$('changes-category').value='All';preferenceChangesRefresh()};
 if(state.preference_changes)preferenceChangesRefresh();
}
