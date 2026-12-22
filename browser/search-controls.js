// Shared by the browser and Node tests; blanks mean zero for each duration part.
function searchSeconds(hours,minutes,seconds){
 const values=[hours,minutes,seconds].map(value=>{
  const text=String(value).trim();if(text!==''&&!/^\d+$/.test(text))throw new Error('Use whole, nonnegative hours, minutes, and seconds.');
  return Number(text||0);
 });
 if(values[0]>24||values[1]>59||values[2]>59)throw new Error('Hours must be 0–24; minutes and seconds must be 0–59.');
 const total=values[0]*3600+values[1]*60+values[2];
 if(total<1||total>86400)throw new Error('Enter a duration from 1 second to 24 hours.');
 return total;
}
function searchTime(seconds){
 const whole=Math.max(0,Math.floor(Number(seconds)||0));
 return Math.floor(whole/3600)+':'+String(Math.floor(whole/60)%60).padStart(2,'0')+':'+String(whole%60).padStart(2,'0');
}
if(typeof module!=='undefined')module.exports={searchSeconds,searchTime};
