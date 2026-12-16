"use strict";
// All clocks and positions in seconds. Keep the lowest RTT of the last eight samples.
function estimate(samples, sent, arrived, server) {
  samples.push({rtt: arrived - sent, offset: server - (sent + arrived) / 2});
  if (samples.length > 8) samples.shift();
  return samples.reduce((best, item) => item.rtt < best.rtt ? item : best);
}

function position(state, now) {
  const elapsed = state.playing ? Math.max(0, now - state.anchor) : 0;
  return Math.min(60, state.position + elapsed * state.rate);
}

function newer(current, next) {
  return !current || (current.room_id === next.room_id &&
    (next.revision > current.revision ||
    (next.revision === current.revision && next.anchor >= current.anchor)));
}

const thresholds = {soft: .1, hard: .5, settled: .06, paused: .04, cooldown: .8};
function correction(drift, active, adjusting, ready, sinceSeek, policy = thresholds) {
  const size = Math.abs(drift);
  if (!ready) return "wait";
  if (!active) return size > policy.paused && sinceSeek >= policy.cooldown ? "seek" : "hold";
  if (size > policy.hard) return sinceSeek >= policy.cooldown ? "seek" : "wait";
  if (size < (adjusting ? policy.settled : policy.soft)) return "normal";
  return drift > 0 ? "slow" : "fast";
}
if (typeof module !== "undefined") module.exports = {estimate, position, newer, correction};
