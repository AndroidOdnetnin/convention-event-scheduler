const assert=require('node:assert/strict');
const {filterPreferenceChanges,preferenceChangeCounts}=require('./preference-changes.js');
const rows=[{category:'Activities',name:'Bonkers!',setting:'Activity Preference',current:'Prefer',reset_to:'Strongly Prefer - Board/Card Game'},{category:'Families',name:'The Gang',setting:'Preferred Variant',current:'Deluxe',reset_to:'None'}];
assert.equal(filterPreferenceChanges(rows,'board/card','All').length,1);
assert.equal(filterPreferenceChanges(rows,'','Families')[0].name,'The Gang');
assert.equal(filterPreferenceChanges(rows,'missing','All').length,0);
assert.deepEqual(preferenceChangeCounts(rows),{Activities:1,Families:1});
console.log('Preference review filters and counts passed.');
