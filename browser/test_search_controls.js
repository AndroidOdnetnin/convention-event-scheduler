const assert=require('node:assert/strict');
const {searchSeconds,searchTime}=require('./search-controls.js');
assert.equal(searchSeconds('0','30','0'),1800);
assert.equal(searchSeconds('8','',''),28800);
assert.equal(searchSeconds('24','0','0'),86400);
for(const fields of [['','',''],['-1','0','0'],['0','60','0'],['0','0','60'],['1.5','0','0'],['24','0','1'],['abc','0','0']])assert.throws(()=>searchSeconds(...fields));
assert.equal(searchTime(28800),'8:00:00');assert.equal(searchTime(65),'0:01:05');assert.equal(searchTime(0),'0:00:00');assert.equal(searchTime(60.02),'0:01:00');
console.log('Custom duration validation and progress formatting passed.');
