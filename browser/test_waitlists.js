const assert=require('node:assert/strict');
const {snapshotLabel}=require('./waitlists.js');
assert.equal(snapshotLabel({id:'896',seats_available:1,wait_count:2}),'Event ID: 896 · Available Seats: 1 · Waitlisted People: 2');
assert.match(snapshotLabel({id:'x'}),/Available Seats: Unknown · Waitlisted People: Unknown/);
assert.match(snapshotLabel({id:'896',seats_available:1,availability_source:'CSV Estimate'}), /1 \(CSV Estimate\)/);
console.log('Waitlist snapshot labels passed.');
