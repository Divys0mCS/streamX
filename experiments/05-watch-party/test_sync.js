const assert = require("node:assert/strict");
const {estimate,position,newer,correction} = require("./sync.js");
const samples=[];
estimate(samples,1,3,12);
assert.deepEqual(estimate(samples,5,5.5,15.25),{offset:10,rtt:.5});
const s={room_id:"test",revision:3,anchor:10,position:4,playing:true,rate:1};
assert.equal(position(s,15),9);
assert.equal(position({...s,playing:false},15),4);
assert.equal(position(s,100),60);
assert(!newer(s,{...s,revision:2}));
assert(!newer(s,{...s,anchor:9}));
assert(newer(s,{...s,revision:4}));
for(const [drift,result] of [[.099,"normal"],[.1,"slow"],[-.5,"fast"],[.501,"seek"]]){
  assert.equal(correction(drift,true,false,true,1),result);
}
assert.equal(correction(-2,true,false,false,1),"wait");
assert.equal(correction(-2,true,false,true,.1),"wait");
assert.equal(correction(.08,false,false,true,1),"seek");
assert.equal(correction(.05,true,true,true,1),"normal");
console.log("Clock, position, revision and correction assertions passed");
