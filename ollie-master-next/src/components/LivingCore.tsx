import type { CSSProperties } from 'react';
import './livingCore.css';

export type CoreState = 'idle' | 'listening' | 'thinking' | 'proactive' | 'absent' | 'failure';

export function coreState(phase: string, thinking: boolean, failure: boolean, proactive = false, focus = false): CoreState {
  if (focus) return 'absent';
  if (failure || phase === 'error') return 'failure';
  if (phase === 'listening') return 'listening';
  if (thinking || phase === 'thinking') return 'thinking';
  return proactive ? 'proactive' : 'idle';
}

export function LivingCore({ state, level = 0, speaking = false }: {
  state: CoreState;
  level?: number;
  speaking?: boolean;
}) {
  return <span className="living-core" data-state={state} data-speaking={speaking} aria-hidden="true"
    style={{ '--core-amplitude': Math.max(0, Math.min(1, level * 8)) } as CSSProperties}>
    <span className="living-core-matter"><span className="living-core-seam" /></span>
  </span>;
}
