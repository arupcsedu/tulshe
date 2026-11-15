import type {Capabilities, Capability, Quote} from '../../../sdk/typescript';

export type CreationType = 'text' | 'music' | 'video' | 'research';
export type Difficulty = 'simple' | 'standard' | 'advanced';

export function creationType(mode: string): CreationType {
  if (['song', 'speech', 'effects'].includes(mode)) return 'music';
  if (['research_brief', 'deep_research'].includes(mode)) return 'research';
  return mode === 'video' ? 'video' : 'text';
}

export function composerModel(feed: Capabilities | null, type: CreationType, difficulty: Difficulty, choice: string) {
  const task = type === 'music' ? 'song' : type;
  const route = feed?.routing?.auto_routes.find(item => item.mode_group === type && item.task_type === task && item.difficulty === difficulty);
  const id = choice === 'auto' ? route?.capability_id : choice;
  const capability = feed?.capabilities.find(item => item.id === id && creationType(item.mode) === type);
  return {capability, route: choice === 'auto' ? route : undefined};
}

export function sameDisplayedTerms(quote: Quote, capability: Capability, priceVersion?: string): boolean {
  return quote.capability_id === capability.id && quote.model_id === capability.model_id &&
    quote.route === capability.route && quote.release_id === capability.release_id &&
    quote.max_credits === capability.price_credits && (!priceVersion || quote.price_version === priceVersion) &&
    (!capability.cancel_terms || quote.cancel_terms === capability.cancel_terms) &&
    (!capability.partial_terms || quote.partial_terms === capability.partial_terms);
}

export interface PreparedCreation {
  quote: Quote;
  key: string;
  phase: 'ready' | 'submitting' | 'uncertain';
}

export function restoreCreation(value: string | null, workspace: string): PreparedCreation | null {
  try {
    const stored = JSON.parse(value ?? 'null');
    if (!stored || stored.quote?.workspace_id !== workspace || typeof stored.quote?.id !== 'string' ||
        typeof stored.key !== 'string' || !['ready', 'submitting', 'uncertain'].includes(stored.phase)) return null;
    // A reload after dispatch does not establish whether the server admitted it.
    return {...stored, phase: stored.phase === 'submitting' ? 'uncertain' : stored.phase};
  } catch { return null; }
}
