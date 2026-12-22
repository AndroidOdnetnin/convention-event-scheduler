// Pure catalog search and membership comparison, shared by the UI and Node checks.
const FamilyMembership=(()=>{
 function normalize(text){return String(text||'').normalize('NFKD').toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim()}
 function searchGroups(groups,events,query){
  const terms=normalize(query).split(' ').filter(Boolean),titles=new Map();
  for(const e of events){if(!titles.has(e.group_id))titles.set(e.group_id,[]);titles.get(e.group_id).push(e.title)}
  return groups.filter(g=>{const text=normalize([g.name,...(titles.get(g.id)||[])].join(' '));return terms.every(term=>text.includes(term))});
 }
 function preview(before,after,groups,events){
  const names=new Map(groups.map(g=>[g.id,g.name])),counts=new Map(),registered=new Map();
  for(const e of events){if(e.present||e.registered)counts.set(e.group_id,(counts.get(e.group_id)||0)+1);if(e.registered)registered.set(e.group_id,(registered.get(e.group_id)||0)+1)}
  const rows=[...new Set([...Object.keys(before),...Object.keys(after)])].map(group_id=>({group_id,name:names.get(group_id)||'Missing Activity Group',before:before[group_id]??null,after:after[group_id]??null,sessionCount:counts.get(group_id)||0,change:!(group_id in before)?'Added':!(group_id in after)?'Removed':before[group_id]!==after[group_id]?'Variant Changed':'Unchanged'}));
  return {rows,groupCount:Object.keys(after).length,sessionCount:Object.keys(after).reduce((n,g)=>n+(counts.get(g)||0),0),registeredCount:Object.keys(after).reduce((n,g)=>n+(registered.get(g)||0),0)};
 }
 return {searchGroups,preview};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=FamilyMembership;
