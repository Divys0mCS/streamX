export type PlaybackState={sequence:number;position_ms:number;playing:boolean;anchored_at_ms:number};
export type Synchronization={state:PlaybackState|null;offsetMs:number;driftMs:number;onCorrection?:(driftMs:number)=>void};

export function playbackState(value:unknown):PlaybackState|null{
  if(!value||typeof value!=='object')return null;
  const state=value as PlaybackState;
  return Number.isSafeInteger(state.sequence)&&state.sequence>=0&&
    Number.isSafeInteger(state.position_ms)&&state.position_ms>=0&&
    Number.isSafeInteger(state.anchored_at_ms)&&state.anchored_at_ms>0&&
    typeof state.playing==='boolean'?state:null;
}

export function clockMs():number{
  return performance.timeOrigin+performance.now();
}

export function positionAt(state:PlaybackState,nowMs:number):number{
  return (state.position_ms+(state.playing?Math.max(0,nowMs-state.anchored_at_ms):0))/1000;
}
